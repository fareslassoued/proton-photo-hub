"""Dependency container wiring DB, sources, sync, ML, search, grouping, and pairing."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from fastapi import Request

from proton_photo_hub.api.auth import PairingService
from proton_photo_hub.config import HubSettings
from proton_photo_hub.db import Database
from proton_photo_hub.db.repositories import (
    GroupingRepository,
    MediaRepository,
    PeopleRepository,
    SyncAndCacheRepository,
)
from proton_photo_hub.grouping.collections import CollectionService
from proton_photo_hub.grouping.events import EventService
from proton_photo_hub.grouping.people import PeopleService
from proton_photo_hub.ml.clustering import FaceClusteringService
from proton_photo_hub.ml.embeddings import SemanticEmbedder, create_semantic_embedder
from proton_photo_hub.ml.faces import FaceAnalyzer, create_face_analyzer
from proton_photo_hub.ml.indexer import VisualIndexer
from proton_photo_hub.ml.ocr import OcrEngine, create_ocr_engine
from proton_photo_hub.ml.places import OfflinePlaceResolver
from proton_photo_hub.search.engine import HybridSearchEngine
from proton_photo_hub.sources.base import MediaSource
from proton_photo_hub.sources.local_folder import LocalFolderSource
from proton_photo_hub.sources.proton_sidecar import ProtonSidecarSource
from proton_photo_hub.sync.cache import OriginalCacheService
from proton_photo_hub.sync.engine import SyncEngine, SyncScheduler


def get_hub_context(request: Request) -> HubContext:
    return request.app.state.context


def _build_source(
    settings: HubSettings,
    *,
    connector_url: str | None = None,
    connector_secret: str | None = None,
) -> MediaSource:
    if settings.source_mode == "local_folder":
        if settings.local_folder_path is None:
            raise ValueError("HUB_LOCAL_FOLDER_PATH must be set when source_mode='local_folder'")
        return LocalFolderSource(settings.local_folder_path)
    url = connector_url or settings.connector_url
    secret = connector_secret or settings.connector_secret
    if not url or not secret:
        raise ValueError(
            "connector_url and connector_secret are required when source_mode='proton'"
        )
    return ProtonSidecarSource(base_url=url, secret=secret)


@dataclass
class HubContext:
    settings: HubSettings
    db: Database
    source: MediaSource
    media_repo: MediaRepository
    people_repo: PeopleRepository
    group_repo: GroupingRepository
    sync_repo: SyncAndCacheRepository
    cache: OriginalCacheService
    sync_engine: SyncEngine
    scheduler: SyncScheduler
    embedder: SemanticEmbedder
    face_analyzer: FaceAnalyzer
    ocr_engine: OcrEngine
    clustering: FaceClusteringService
    indexer: VisualIndexer
    search_engine: HybridSearchEngine
    people_service: PeopleService
    collection_service: CollectionService
    event_service: EventService
    place_resolver: OfflinePlaceResolver
    pairing: PairingService

    def run_sync_pipeline(
        self, *, index_limit: int = 500, force_full: bool = False
    ) -> dict[str, object]:
        total_indexed = 0
        total_skipped = 0
        total_failed = 0
        total_clustered = 0
        total_ocr_processed = 0
        total_ocr_text = 0
        total_ocr_embedded = 0
        total_ocr_failed = 0
        page_limit = min(index_limit, 100)

        def _index_page() -> None:
            nonlocal total_indexed, total_skipped, total_failed, total_clustered
            nonlocal total_ocr_processed, total_ocr_text, total_ocr_embedded, total_ocr_failed
            batch = self.indexer.index_pending_batch(limit=page_limit)
            total_indexed += batch.indexed
            total_skipped += batch.skipped
            total_failed += batch.failed
            total_clustered += batch.clustered
            if self.settings.ocr_enabled:
                ocr_batch = self.indexer.index_pending_ocr_batch(limit=min(page_limit, 25))
                total_ocr_processed += ocr_batch.processed
                total_ocr_text += ocr_batch.with_text
                total_ocr_embedded += ocr_batch.embedded
                total_ocr_failed += ocr_batch.failed
            if batch.indexed > 0:
                self.event_service.refresh_events()

        sync_result = self.sync_engine.run_sync(
            on_page_synced=_index_page, force_full=force_full
        )
        if sync_result.status == "already_running":
            return {"sync": asdict(sync_result), "index": None, "ocr": None, "events_count": None}
        final_batch = self.indexer.index_pending_batch(limit=index_limit)
        total_indexed += final_batch.indexed
        total_skipped += final_batch.skipped
        total_failed += final_batch.failed
        total_clustered += final_batch.clustered
        if self.settings.ocr_enabled:
            final_ocr = self.indexer.index_pending_ocr_batch(limit=min(index_limit, 50))
            total_ocr_processed += final_ocr.processed
            total_ocr_text += final_ocr.with_text
            total_ocr_embedded += final_ocr.embedded
            total_ocr_failed += final_ocr.failed
        if self.media_repo.get_place_status()["pending"] > 0:
            self.place_resolver.resolve_pending_places(limit=2000, refresh_events=False)
        events = self.event_service.refresh_events()
        return {
            "sync": asdict(sync_result),
            "index": {
                "indexed": total_indexed,
                "skipped": total_skipped,
                "failed": total_failed,
                "clustered": total_clustered,
            },
            "ocr": {
                "processed": total_ocr_processed,
                "with_text": total_ocr_text,
                "embedded": total_ocr_embedded,
                "failed": total_ocr_failed,
            },
            "events_count": len(events),
        }

    @classmethod
    def from_settings(
        cls,
        settings: HubSettings,
        *,
        source: MediaSource | None = None,
        connector_url: str | None = None,
        connector_secret: str | None = None,
    ) -> HubContext:
        db = Database(
            settings.db_path,
            semantic_dim=settings.semantic_dim,
            face_dim=settings.face_dim,
        )
        db.migrate()
        active_source = source or _build_source(
            settings,
            connector_url=connector_url,
            connector_secret=connector_secret,
        )
        embedder = create_semantic_embedder(settings)
        face_analyzer = create_face_analyzer(settings)
        ocr_engine = create_ocr_engine(settings)
        clustering = FaceClusteringService(
            db=db,
            threshold=settings.face_match_threshold,
            margin=settings.face_match_margin,
            min_cluster_size=settings.face_min_cluster_size,
            max_prototypes=settings.face_max_prototypes,
        )
        indexer = VisualIndexer(
            db=db,
            embedder=embedder,
            face_analyzer=face_analyzer,
            clustering=clustering,
            face_crops_dir=settings.face_crops_dir,
            model_version=settings.index_model_version,
            ocr_engine=ocr_engine,
            ocr_enabled=settings.ocr_enabled,
            ocr_min_embed_chars=settings.ocr_min_embed_chars,
            index_video_thumbnails=settings.index_video_thumbnails,
            detect_video_faces=settings.detect_video_faces,
            index_batch_size=settings.index_batch_size,
        )
        sync_engine = SyncEngine(
            db=db,
            source=active_source,
            thumbnails_dir=settings.thumbnails_dir,
            on_media_soft_deleted=lambda pids: [
                clustering.recompute_person_centroid(pid) for pid in pids
            ],
            reconcile_interval_hours=settings.sync_reconcile_interval_hours,
        )
        cache = OriginalCacheService(
            db=db,
            source=active_source,
            cache_dir=settings.originals_cache_dir,
            max_bytes=settings.cache_max_bytes,
        )
        search_engine = HybridSearchEngine(db=db, embedder=embedder)
        event_service = EventService(
            db=db,
            gap_hours=settings.event_gap_hours,
            min_items=settings.event_min_items,
        )
        place_resolver = OfflinePlaceResolver(
            db=db,
            event_service=event_service,
            event_gap_hours=settings.event_gap_hours,
            event_min_items=settings.event_min_items,
        )
        ctx = cls(
            settings=settings,
            db=db,
            source=active_source,
            media_repo=MediaRepository(db),
            people_repo=PeopleRepository(db),
            group_repo=GroupingRepository(db),
            sync_repo=SyncAndCacheRepository(db),
            cache=cache,
            sync_engine=sync_engine,
            scheduler=SyncScheduler(
                engine=sync_engine,
                interval_seconds=float(settings.sync_interval_minutes * 60),
            ),
            embedder=embedder,
            face_analyzer=face_analyzer,
            ocr_engine=ocr_engine,
            clustering=clustering,
            indexer=indexer,
            search_engine=search_engine,
            people_service=PeopleService(
                db=db,
                clustering=clustering,
                face_crops_dir=settings.face_crops_dir,
            ),
            collection_service=CollectionService(db=db, search_engine=search_engine),
            event_service=event_service,
            place_resolver=place_resolver,
            pairing=PairingService(db=db, pin_ttl_seconds=settings.pairing_pin_ttl_seconds),
        )
        ctx.scheduler = SyncScheduler(
            engine=sync_engine,
            interval_seconds=float(settings.sync_interval_minutes * 60),
            run_fn=ctx.run_sync_pipeline,
        )
        return ctx

    def close(self) -> None:
        self.scheduler.stop()
        if isinstance(self.source, ProtonSidecarSource):
            self.source.close()
        self.db.close()
