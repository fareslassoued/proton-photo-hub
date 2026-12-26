"""SQL-prefiltered hybrid search engine combining structured filters and semantic vectors."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from proton_photo_hub.db import Database
from proton_photo_hub.db.models import MediaItemRecord
from proton_photo_hub.db.repositories import (
    GroupingRepository,
    MediaRepository,
    PeopleRepository,
    VectorRepository,
)
from proton_photo_hub.ml.embeddings import SemanticEmbedder, l2_normalize
from proton_photo_hub.search.parser import ParsedQuery, parse_query

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_OCR_FTS_BONUS = 0.25


def _normalize_date_to(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if _DATE_ONLY_RE.match(cleaned):
        return f"{cleaned}T23:59:59+00:00"
    return cleaned


def _build_fts5_match_query(raw: str) -> str | None:
    tokens = [tok for tok in re.findall(r"\w+", raw) if len(tok) >= 2 or tok.isdigit()]
    if not tokens:
        return None
    quoted = [f'"{tok}"*' for tok in tokens]
    joiner = " AND " if len(quoted) <= 4 else " OR "
    return joiner.join(quoted)


@dataclass(frozen=True)
class SearchFilters:
    person_ids: list[int] = field(default_factory=list)
    date_from: str | None = None
    date_to: str | None = None
    media_type: str | None = None
    collection_id: int | None = None
    event_id: int | None = None
    day_of_month: int | None = None
    month_of_year: int | None = None
    weekdays: list[int] = field(default_factory=list)
    filename_contains: str | None = None
    tags: list[str] = field(default_factory=list)
    camera_contains: str | None = None
    has_text: bool = False
    ocr_query: str | None = None
    place_contains: str | None = None


@dataclass(frozen=True)
class SearchHit:
    item: MediaItemRecord
    score: float | None = None


@dataclass(frozen=True)
class SearchResponse:
    results: list[SearchHit]
    total: int
    limit: int
    offset: int
    parsed: ParsedQuery


class HybridSearchEngine:
    """Executes deterministic hybrid search combining visual, OCR, and SQL filters."""

    def __init__(self, *, db: Database, embedder: SemanticEmbedder) -> None:
        self._db = db
        self._embedder = embedder
        self._media_repo = MediaRepository(db)
        self._people_repo = PeopleRepository(db)
        self._vec_repo = VectorRepository(db)
        self._group_repo = GroupingRepository(db)

    def _search_ocr_fts(self, raw: str) -> set[int]:
        fts_query = _build_fts5_match_query(raw)
        if fts_query is None:
            return set()
        try:
            with self._db.read() as conn:
                rows = conn.execute(
                    """
                    SELECT v.media_id
                    FROM media_ocr_fts v
                    JOIN media_items m ON m.id = v.media_id
                    WHERE media_ocr_fts MATCH ? AND m.deleted_at IS NULL
                    """,
                    (fts_query,),
                ).fetchall()
                return {int(row["media_id"]) for row in rows}
        except sqlite3.OperationalError:
            return set()

    def _resolve_candidate_ids(
        self,
        *,
        person_ids: list[int],
        date_from: str | None,
        date_to: str | None,
        media_type: str | None,
        collection_id: int | None,
        event_id: int | None,
        day_of_month: int | None = None,
        month_of_year: int | None = None,
        weekdays: list[int] | None = None,
        filename_contains: str | None = None,
        tags: list[str] | None = None,
        camera_contains: str | None = None,
        has_text: bool = False,
        ocr_query: str | None = None,
        place_contains: str | None = None,
    ) -> list[int]:
        clauses = ["m.deleted_at IS NULL"]
        params: list[object] = []

        if date_from is not None:
            clauses.append("m.captured_at >= ?")
            params.append(date_from)
        if date_to is not None:
            clauses.append("m.captured_at <= ?")
            params.append(date_to)
        if day_of_month is not None:
            clauses.append("CAST(strftime('%d', m.captured_at) AS INTEGER) = ?")
            params.append(day_of_month)
        if month_of_year is not None:
            clauses.append("CAST(strftime('%m', m.captured_at) AS INTEGER) = ?")
            params.append(month_of_year)
        if weekdays:
            placeholders = ",".join("?" for _ in weekdays)
            clauses.append(f"CAST(strftime('%w', m.captured_at) AS INTEGER) IN ({placeholders})")
            params.extend(weekdays)
        if filename_contains is not None and filename_contains.strip():
            clauses.append("LOWER(m.filename) LIKE ?")
            params.append(f"%{filename_contains.strip().lower()}%")
        if camera_contains is not None and camera_contains.strip():
            clauses.append("LOWER(COALESCE(m.camera_model, '')) LIKE ?")
            params.append(f"%{camera_contains.strip().lower()}%")
        if place_contains is not None and place_contains.strip():
            # Match every comma-separated component (so a full "City, Country" label or
            # explicit place:"Paris, France" works) against any stored place field.
            place_parts = [
                part.strip().lower()
                for part in place_contains.split(",")
                if part.strip()
            ]
            for part in place_parts:
                escaped_place = (
                    part.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                )
                place_pattern = f"%{escaped_place}%"
                clauses.append(
                    "(LOWER(COALESCE(m.place_city, '')) LIKE ? ESCAPE '\\' "
                    "OR LOWER(COALESCE(m.place_region, '')) LIKE ? ESCAPE '\\' "
                    "OR LOWER(COALESCE(m.place_country, '')) LIKE ? ESCAPE '\\')"
                )
                params.extend([place_pattern, place_pattern, place_pattern])
        for tag in sorted({t.strip().lower() for t in (tags or ()) if t.strip()}):
            clauses.append("m.proton_tags_json LIKE ?")
            params.append(f'%"{tag}"%')
        if has_text:
            clauses.append("m.ocr_text IS NOT NULL AND m.ocr_text != ''")
        if ocr_query is not None and ocr_query.strip():
            fts_ids = self._search_ocr_fts(ocr_query)
            if not fts_ids:
                return []
            placeholders = ",".join("?" for _ in fts_ids)
            clauses.append(f"m.id IN ({placeholders})")
            params.extend(sorted(fts_ids))
        if media_type is not None:
            clauses.append("m.media_type = ?")
            params.append(media_type)
        if collection_id is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM collection_items ci "
                "WHERE ci.collection_id = ? AND ci.media_id = m.id)"
            )
            params.append(collection_id)
        if event_id is not None:
            clauses.append(
                "EXISTS (SELECT 1 FROM event_items ei "
                "WHERE ei.event_id = ? AND ei.media_id = m.id)"
            )
            params.append(event_id)

        # Multi-Person AND intersection: every requested Person must appear in the Media Item.
        unique_person_ids = sorted(set(person_ids))
        for pid in unique_person_ids:
            clauses.append(
                "EXISTS (SELECT 1 FROM face_detections fd "
                "WHERE fd.media_id = m.id AND fd.person_id = ? AND fd.ignored = 0)"
            )
            params.append(pid)

        sql = (
            f"SELECT m.id FROM media_items m WHERE {' AND '.join(clauses)} "
            "ORDER BY m.captured_at DESC, m.uid ASC"
        )
        with self._db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [int(row["id"]) for row in rows]

    def _combine_semantic_vectors(self, texts: list[str]) -> np.ndarray | None:
        cleaned = [t.strip() for t in texts if t and t.strip()]
        if not cleaned:
            return None
        vectors = [l2_normalize(self._embedder.embed_query(text)) for text in cleaned]
        if len(vectors) == 1:
            return vectors[0]
        return l2_normalize(np.sum(vectors, axis=0))

    def _fts_only_hits(
        self,
        media_ids: set[int],
        *,
        limit: int,
        offset: int,
        parsed: ParsedQuery,
    ) -> SearchResponse:
        if not media_ids:
            return SearchResponse(results=[], total=0, limit=limit, offset=offset, parsed=parsed)
        placeholders = ",".join("?" for _ in media_ids)
        with self._db.read() as conn:
            rows = conn.execute(
                f"""
                SELECT id FROM media_items
                WHERE id IN ({placeholders}) AND deleted_at IS NULL
                ORDER BY captured_at DESC, uid ASC
                """,
                sorted(media_ids),
            ).fetchall()
        ordered_ids = [int(row["id"]) for row in rows]
        total = len(ordered_ids)
        results: list[SearchHit] = []
        for mid in ordered_ids[offset : offset + limit]:
            item = self._media_repo.get_by_id(mid)
            if item is not None:
                results.append(SearchHit(item=item, score=_OCR_FTS_BONUS))
        return SearchResponse(results=results, total=total, limit=limit, offset=offset, parsed=parsed)

    def search(
        self,
        query: str,
        *,
        filters: SearchFilters | None = None,
        limit: int = 50,
        offset: int = 0,
        reference_date: date | None = None,
    ) -> SearchResponse:
        active_filters = filters or SearchFilters()
        people = self._people_repo.list_people()
        known_names: list[str] = []
        name_to_id: dict[str, int] = {}
        for person in people:
            known_names.append(person.name)
            name_to_id[person.name.lower()] = person.id
            for alias in person.aliases:
                known_names.append(alias.alias)
                name_to_id[alias.alias.lower()] = person.id

        known_places = self._media_repo.list_known_place_names()
        parsed = parse_query(
            query,
            known_people=known_names,
            known_places=known_places,
            reference_date=reference_date,
        )

        manual_collection_id = active_filters.collection_id
        merged_person_ids = list(active_filters.person_ids)
        normalized_filter_date_to = _normalize_date_to(active_filters.date_to)
        date_from_candidates = [d for d in (active_filters.date_from, parsed.date_from) if d]
        date_to_candidates = [d for d in (normalized_filter_date_to, parsed.date_to) if d]
        semantic_texts = [parsed.semantic_text] if parsed.semantic_text else []
        day_of_month = active_filters.day_of_month or parsed.day_of_month
        month_of_year = active_filters.month_of_year or parsed.month_of_year
        weekdays = list(active_filters.weekdays) or list(parsed.weekdays)
        media_type = active_filters.media_type or parsed.media_type
        filename_contains = active_filters.filename_contains or parsed.filename_contains
        merged_tags = sorted(set(active_filters.tags) | set(parsed.tags))
        camera_contains = active_filters.camera_contains or parsed.camera_contains
        has_text = bool(active_filters.has_text or parsed.has_text)
        ocr_query = active_filters.ocr_query or parsed.ocr_query
        place_contains = active_filters.place_contains or parsed.place_contains

        # Intersect Smart Collection criteria with explicit filters and user query.
        if active_filters.collection_id is not None:
            col = self._group_repo.get_collection(active_filters.collection_id)
            if col is not None and col.kind == "smart":
                manual_collection_id = None
                if col.smart_query:
                    smart_parsed = parse_query(
                        col.smart_query,
                        known_people=known_names,
                        known_places=known_places,
                        reference_date=reference_date,
                    )
                    for name in smart_parsed.person_names:
                        pid = name_to_id.get(name.lower())
                        if pid is not None and pid not in merged_person_ids:
                            merged_person_ids.append(pid)
                    if smart_parsed.date_from:
                        date_from_candidates.append(smart_parsed.date_from)
                    if smart_parsed.date_to:
                        date_to_candidates.append(smart_parsed.date_to)
                    if day_of_month is None and smart_parsed.day_of_month is not None:
                        day_of_month = smart_parsed.day_of_month
                    if month_of_year is None and smart_parsed.month_of_year is not None:
                        month_of_year = smart_parsed.month_of_year
                    if not weekdays and smart_parsed.weekdays:
                        weekdays = list(smart_parsed.weekdays)
                    if media_type is None and smart_parsed.media_type is not None:
                        media_type = smart_parsed.media_type
                    if filename_contains is None and smart_parsed.filename_contains is not None:
                        filename_contains = smart_parsed.filename_contains
                    if smart_parsed.tags:
                        merged_tags = sorted(set(merged_tags) | set(smart_parsed.tags))
                    if camera_contains is None and smart_parsed.camera_contains is not None:
                        camera_contains = smart_parsed.camera_contains
                    if smart_parsed.has_text:
                        has_text = True
                    if ocr_query is None and smart_parsed.ocr_query is not None:
                        ocr_query = smart_parsed.ocr_query
                    if place_contains is None and smart_parsed.place_contains is not None:
                        place_contains = smart_parsed.place_contains
                    if smart_parsed.semantic_text:
                        semantic_texts.append(smart_parsed.semantic_text)

        for name in parsed.person_names:
            pid = name_to_id.get(name.lower())
            if pid is not None and pid not in merged_person_ids:
                merged_person_ids.append(pid)

        date_from = max(date_from_candidates) if date_from_candidates else None
        date_to = min(date_to_candidates) if date_to_candidates else None
        if date_from is not None and date_to is not None and date_from > date_to:
            return SearchResponse(
                results=[],
                total=0,
                limit=limit,
                offset=offset,
                parsed=parsed,
            )

        has_structured_filter = any(
            [
                merged_person_ids,
                date_from is not None,
                date_to is not None,
                day_of_month is not None,
                month_of_year is not None,
                weekdays,
                filename_contains is not None,
                merged_tags,
                camera_contains is not None,
                has_text,
                ocr_query is not None,
                media_type is not None,
                manual_collection_id is not None,
                active_filters.event_id is not None,
                place_contains is not None,
            ]
        )

        # Case 1: Pure semantic query -> search visual embeddings only (OCR is isolated
        # to explicit document / text: / ocr: queries so noisy thumbnail OCR cannot skew photos).
        if semantic_texts and not has_structured_filter:
            with self._db.read() as conn:
                vis_total = int(
                    conn.execute(
                        """
                        SELECT COUNT(*) FROM vec_media_semantic v
                        JOIN media_items m ON m.id = v.media_id
                        WHERE m.deleted_at IS NULL
                        """
                    ).fetchone()[0]
                )
            if vis_total == 0:
                return SearchResponse(
                    results=[],
                    total=0,
                    limit=limit,
                    offset=offset,
                    parsed=parsed,
                )

            query_vec = self._combine_semantic_vectors(semantic_texts)
            assert query_vec is not None
            fetch_k = max(limit + offset + 100, 200)
            scored_hits = self._vec_repo.search_media_semantic(query_vec, limit=fetch_k)
            scored_hits.sort(key=lambda hit: (-hit.score, hit.media_uid))
            results: list[SearchHit] = []
            for hit in scored_hits[offset : offset + limit]:
                item = self._media_repo.get_by_id(hit.media_id)
                if item is None or item.deleted_at is not None:
                    continue
                results.append(SearchHit(item=item, score=hit.score))
            return SearchResponse(
                results=results,
                total=vis_total,
                limit=limit,
                offset=offset,
                parsed=parsed,
            )

        # Case 2: Resolve SQL candidates first (eliminates post-filter KNN starvation).
        candidate_ids = self._resolve_candidate_ids(
            person_ids=merged_person_ids,
            date_from=date_from,
            date_to=date_to,
            media_type=media_type,
            collection_id=manual_collection_id,
            event_id=active_filters.event_id,
            day_of_month=day_of_month,
            month_of_year=month_of_year,
            weekdays=weekdays,
            filename_contains=filename_contains,
            tags=merged_tags,
            camera_contains=camera_contains,
            has_text=has_text,
            ocr_query=ocr_query,
            place_contains=place_contains,
        )
        if not candidate_ids:
            return SearchResponse(
                results=[],
                total=0,
                limit=limit,
                offset=offset,
                parsed=parsed,
            )

        # Filter-only -> deterministic capture_at DESC, uid ASC order from SQL.
        if not semantic_texts:
            total = len(candidate_ids)
            page_ids = candidate_ids[offset : offset + limit]
            results = []
            for media_id in page_ids:
                item = self._media_repo.get_by_id(media_id)
                if item is not None:
                    results.append(SearchHit(item=item, score=None))
            return SearchResponse(
                results=results,
                total=total,
                limit=limit,
                offset=offset,
                parsed=parsed,
            )

        # Hybrid: fuse visual cosine (plus OCR cosine + FTS5 boost only for explicit document/ocr queries).
        include_ocr_in_ranking = bool(has_text or (ocr_query is not None and ocr_query.strip()))
        fts_hits = (
            self._search_ocr_fts(" ".join(semantic_texts)) & set(candidate_ids)
            if include_ocr_in_ranking
            else set()
        )
        embeddings = self._vec_repo.get_media_embeddings(candidate_ids)
        ocr_embeddings = (
            self._vec_repo.get_ocr_embeddings(candidate_ids) if include_ocr_in_ranking else {}
        )
        if not embeddings and not ocr_embeddings:
            return (
                self._fts_only_hits(fts_hits, limit=limit, offset=offset, parsed=parsed)
                if include_ocr_in_ranking
                else SearchResponse(
                    results=[],
                    total=0,
                    limit=limit,
                    offset=offset,
                    parsed=parsed,
                )
            )

        query_vec = self._combine_semantic_vectors(semantic_texts)
        assert query_vec is not None
        scored: list[tuple[float, str, int]] = []
        items_by_id = {}
        for media_id in candidate_ids:
            item = self._media_repo.get_by_id(media_id)
            if item is None:
                continue
            items_by_id[media_id] = item
            best_vec_score: float | None = None
            emb = embeddings.get(media_id)
            if emb is not None:
                best_vec_score = float(np.dot(query_vec, l2_normalize(emb)))
            ocr_emb = ocr_embeddings.get(media_id)
            if ocr_emb is not None:
                ocr_score = float(np.dot(query_vec, l2_normalize(ocr_emb)))
                best_vec_score = (
                    ocr_score if best_vec_score is None else max(best_vec_score, ocr_score)
                )
            if best_vec_score is None and media_id not in fts_hits:
                continue
            final_score = best_vec_score if best_vec_score is not None else 0.0
            if media_id in fts_hits:
                final_score += _OCR_FTS_BONUS
            scored.append((final_score, item.uid, media_id))

        # Order by similarity descending, deterministic UID ascending tie-breaker.
        scored.sort(key=lambda entry: (-entry[0], entry[1]))
        total = len(scored)
        page_scored = scored[offset : offset + limit]
        results = [
            SearchHit(item=items_by_id[media_id], score=score)
            for score, _, media_id in page_scored
        ]
        return SearchResponse(
            results=results,
            total=total,
            limit=limit,
            offset=offset,
            parsed=parsed,
        )
