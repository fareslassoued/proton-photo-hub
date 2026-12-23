"""Deterministic parser extracting Person names, calendar hints, and metadata filters."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

MONTHS: dict[str, int] = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

WEEKDAYS: dict[str, int] = {
    "sunday": 0,
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
}

SEASONS: dict[str, tuple[int, int]] = {
    "spring": (3, 5),
    "summer": (6, 8),
    "autumn": (9, 11),
    "fall": (9, 11),
    "winter": (12, 2),
}

STOP_CONNECTORS = {
    "and",
    "with",
    "in",
    "at",
    "from",
    "on",
    "of",
    "the",
    "every",
    "each",
    "during",
}


TAG_ALIASES: dict[str, str] = {
    "favorite": "favorites",
    "favorites": "favorites",
    "favourite": "favorites",
    "favourites": "favorites",
    "screenshot": "screenshots",
    "screenshots": "screenshots",
    "video": "videos",
    "videos": "videos",
    "live": "live_photos",
    "live_photo": "live_photos",
    "live_photos": "live_photos",
    "motion": "motion_photos",
    "motion_photo": "motion_photos",
    "motion_photos": "motion_photos",
    "selfie": "selfies",
    "selfies": "selfies",
    "portrait": "portraits",
    "portraits": "portraits",
    "burst": "bursts",
    "bursts": "bursts",
    "panorama": "panoramas",
    "panoramas": "panoramas",
    "raw": "raw",
}


@dataclass(frozen=True)
class ParsedQuery:
    raw_query: str
    person_names: list[str]
    date_from: str | None
    date_to: str | None
    semantic_text: str
    day_of_month: int | None = None
    month_of_year: int | None = None
    weekdays: list[int] = field(default_factory=list)
    media_type: str | None = None
    filename_contains: str | None = None
    tags: list[str] = field(default_factory=list)
    camera_contains: str | None = None
    ocr_query: str | None = None
    has_text: bool = False
    place_contains: str | None = None


def _day_bounds(year: int, month: int, day: int) -> tuple[str, str]:
    return (
        f"{year:04d}-{month:02d}-{day:02d}T00:00:00+00:00",
        f"{year:04d}-{month:02d}-{day:02d}T23:59:59+00:00",
    )


def _month_bounds(year: int, month: int) -> tuple[str, str]:
    last_day = calendar.monthrange(year, month)[1]
    return (
        f"{year:04d}-{month:02d}-01T00:00:00+00:00",
        f"{year:04d}-{month:02d}-{last_day:02d}T23:59:59+00:00",
    )


def _mask_span(text: str, start: int, end: int) -> str:
    return text[:start] + (" " * (end - start)) + text[end:]


def _extract_metadata_hints(
    text: str,
) -> tuple[str, str | None, str | None, list[str], str | None, str | None, bool]:
    working = text
    media_type: str | None = None
    filename_contains: str | None = None
    tags: list[str] = []
    camera_contains: str | None = None
    ocr_query: str | None = None
    has_text = False

    ocr_quoted = re.search(r'\b(?:ocr|text):"([^"]+)"', working, flags=re.IGNORECASE)
    if ocr_quoted:
        ocr_query = ocr_quoted.group(1).strip() or None
        working = _mask_span(working, ocr_quoted.start(), ocr_quoted.end())
    else:
        ocr_plain = re.search(r"\b(?:ocr|text):([^\s]+)", working, flags=re.IGNORECASE)
        if ocr_plain:
            ocr_query = ocr_plain.group(1).strip() or None
            working = _mask_span(working, ocr_plain.start(), ocr_plain.end())

    cam_quoted = re.search(r'\bcamera:"([^"]+)"', working, flags=re.IGNORECASE)
    if cam_quoted:
        camera_contains = cam_quoted.group(1).strip() or None
        working = _mask_span(working, cam_quoted.start(), cam_quoted.end())
    else:
        cam_plain = re.search(r"\bcamera:([^\s]+)", working, flags=re.IGNORECASE)
        if cam_plain:
            camera_contains = cam_plain.group(1).strip() or None
            working = _mask_span(working, cam_plain.start(), cam_plain.end())

    for tag_match in list(re.finditer(r"\btag:([a-zA-Z0-9_-]+)\b", working, flags=re.IGNORECASE)):
        raw_tag = tag_match.group(1).lower()
        normalized = TAG_ALIASES.get(raw_tag, raw_tag)
        if normalized not in tags:
            tags.append(normalized)
        working = _mask_span(working, tag_match.start(), tag_match.end())

    for kw_pat, canonical in (
        (r"\bfavou?rites\b", "favorites"),
        (r"\bscreenshots?\b", "screenshots"),
        (r"\bselfies?\b", "selfies"),
        (r"\bpanoramas?\b", "panoramas"),
    ):
        kw_match = re.search(kw_pat, working, flags=re.IGNORECASE)
        if kw_match:
            if canonical not in tags:
                tags.append(canonical)
            working = _mask_span(working, kw_match.start(), kw_match.end())

    for has_text_match in list(
        re.finditer(r"\bhas:text\b|\b(?:documents|docs)\b", working, flags=re.IGNORECASE)
    ):
        has_text = True
        working = _mask_span(working, has_text_match.start(), has_text_match.end())

    fn_match = re.search(r"\bfilename:([^\s]+)", working, flags=re.IGNORECASE)
    if fn_match:
        filename_contains = fn_match.group(1)
        working = _mask_span(working, fn_match.start(), fn_match.end())

    ext_match = re.search(r"\bext:\.?([a-zA-Z0-9]+)\b", working, flags=re.IGNORECASE)
    if ext_match:
        if filename_contains is None:
            filename_contains = f".{ext_match.group(1).lower()}"
        working = _mask_span(working, ext_match.start(), ext_match.end())

    for type_match in list(re.finditer(r"\btype:(photo|video)\b", working, flags=re.IGNORECASE)):
        media_type = type_match.group(1).lower()
        working = _mask_span(working, type_match.start(), type_match.end())

    if media_type is None:
        videos_match = re.search(r"\bvideos\b", working, flags=re.IGNORECASE)
        if videos_match:
            media_type = "video"
            working = _mask_span(working, videos_match.start(), videos_match.end())

    return working, media_type, filename_contains, tags, camera_contains, ocr_query, has_text


def _extract_date_hints(
    text: str, reference_date: date
) -> tuple[str, str | None, str | None, int | None, int | None, list[int]]:
    working = text
    date_from: str | None = None
    date_to: str | None = None
    day_of_month: int | None = None
    month_of_year: int | None = None
    weekdays: list[int] = []
    month_pat = "|".join(sorted(MONTHS.keys(), key=len, reverse=True))

    # 0. Explicit from:YYYY-MM-DD / to:YYYY-MM-DD range tokens (calendar-validated)
    range_token_pattern = re.compile(
        r"\b(from|to):(19\d{2}|20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b",
        flags=re.IGNORECASE,
    )
    for token_match in list(range_token_pattern.finditer(working)):
        kind = token_match.group(1).lower()
        token_year = int(token_match.group(2))
        token_month = int(token_match.group(3))
        token_day = int(token_match.group(4))
        working = _mask_span(working, token_match.start(), token_match.end())
        if token_day > calendar.monthrange(token_year, token_month)[1]:
            continue
        token_start, token_end = _day_bounds(token_year, token_month, token_day)
        if kind == "from":
            date_from = max(date_from, token_start) if date_from is not None else token_start
        else:
            date_to = min(date_to, token_end) if date_to is not None else token_end

    has_explicit_range = date_from is not None or date_to is not None

    # 1. Explicit YYYY-MM-DD
    ymd_match = re.search(r"\b(19\d{2}|20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b", working)
    if ymd_match and not has_explicit_range:
        year, month, day = int(ymd_match.group(1)), int(ymd_match.group(2)), int(ymd_match.group(3))
        if day <= calendar.monthrange(year, month)[1]:
            date_from, date_to = _day_bounds(year, month, day)
            working = _mask_span(working, ymd_match.start(), ymd_match.end())

    # 2. Explicit YYYY-MM
    if date_from is None and date_to is None:
        ym_match = re.search(r"\b(19\d{2}|20\d{2})-(0[1-9]|1[0-2])\b", working)
        if ym_match:
            year, month = int(ym_match.group(1)), int(ym_match.group(2))
            date_from, date_to = _month_bounds(year, month)
            working = _mask_span(working, ym_match.start(), ym_match.end())

    # 3. Exact Month DD[,] YYYY or DD[st|nd|rd|th] [of] Month YYYY
    if date_from is None and date_to is None:
        mdy_match = re.search(
            rf"\b({month_pat})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(19\d{{2}}|20\d{{2}})\b",
            working,
            flags=re.IGNORECASE,
        )
        if mdy_match:
            month = MONTHS[mdy_match.group(1).lower()]
            day = int(mdy_match.group(2))
            year = int(mdy_match.group(3))
            if 1 <= day <= calendar.monthrange(year, month)[1]:
                date_from, date_to = _day_bounds(year, month, day)
                working = _mask_span(working, mdy_match.start(), mdy_match.end())

    if date_from is None and date_to is None:
        dmy_match = re.search(
            rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_pat})\s+(19\d{{2}}|20\d{{2}})\b",
            working,
            flags=re.IGNORECASE,
        )
        if dmy_match:
            day = int(dmy_match.group(1))
            month = MONTHS[dmy_match.group(2).lower()]
            year = int(dmy_match.group(3))
            if 1 <= day <= calendar.monthrange(year, month)[1]:
                date_from, date_to = _day_bounds(year, month, day)
                working = _mask_span(working, dmy_match.start(), dmy_match.end())

    # 4. Month name + YYYY
    if date_from is None and date_to is None:
        my_match = re.search(
            rf"\b({month_pat})\s+(19\d{{2}}|20\d{{2}})\b", working, flags=re.IGNORECASE
        )
        if my_match:
            month = MONTHS[my_match.group(1).lower()]
            year = int(my_match.group(2))
            date_from, date_to = _month_bounds(year, month)
            working = _mask_span(working, my_match.start(), my_match.end())

    # 5. Relative season ("last summer")
    if date_from is None and date_to is None:
        season_pat = "|".join(SEASONS.keys())
        rel_season = re.search(rf"\blast\s+({season_pat})\b", working, flags=re.IGNORECASE)
        if rel_season:
            season = rel_season.group(1).lower()
            start_m, end_m = SEASONS[season]
            year = reference_date.year - 1
            if season == "winter":
                date_from = f"{year:04d}-12-01T00:00:00+00:00"
                last_day = calendar.monthrange(year + 1, 2)[1]
                date_to = f"{year + 1:04d}-02-{last_day:02d}T23:59:59+00:00"
            else:
                date_from = f"{year:04d}-{start_m:02d}-01T00:00:00+00:00"
                last_day = calendar.monthrange(year, end_m)[1]
                date_to = f"{year:04d}-{end_m:02d}-{last_day:02d}T23:59:59+00:00"
            working = _mask_span(working, rel_season.start(), rel_season.end())

    # 6. Relative date ranges (today, yesterday, last week, this/last month, this/last year)
    if date_from is None and date_to is None:
        rel_patterns: list[tuple[str, tuple[str, str]]] = [
            (r"\btoday\b", _day_bounds(reference_date.year, reference_date.month, reference_date.day)),
            (
                r"\byesterday\b",
                _day_bounds(
                    (reference_date - timedelta(days=1)).year,
                    (reference_date - timedelta(days=1)).month,
                    (reference_date - timedelta(days=1)).day,
                ),
            ),
            (
                r"\blast\s+week\b",
                (
                    f"{(reference_date - timedelta(days=7)).isoformat()}T00:00:00+00:00",
                    f"{reference_date.isoformat()}T23:59:59+00:00",
                ),
            ),
            (r"\bthis\s+month\b", _month_bounds(reference_date.year, reference_date.month)),
            (
                r"\blast\s+month\b",
                _month_bounds(
                    reference_date.year - 1 if reference_date.month == 1 else reference_date.year,
                    12 if reference_date.month == 1 else reference_date.month - 1,
                ),
            ),
            (
                r"\bthis\s+year\b",
                (
                    f"{reference_date.year:04d}-01-01T00:00:00+00:00",
                    f"{reference_date.year:04d}-12-31T23:59:59+00:00",
                ),
            ),
            (
                r"\blast\s+year\b",
                (
                    f"{reference_date.year - 1:04d}-01-01T00:00:00+00:00",
                    f"{reference_date.year - 1:04d}-12-31T23:59:59+00:00",
                ),
            ),
        ]
        for pat, bounds in rel_patterns:
            rel_match = re.search(pat, working, flags=re.IGNORECASE)
            if rel_match:
                date_from, date_to = bounds
                working = _mask_span(working, rel_match.start(), rel_match.end())
                break

    # 7. Recurring Month + Day without year ("every August 16", "Aug 16", "16th of August")
    if month_of_year is None and day_of_month is None:
        md_match = re.search(
            rf"(?:\bevery\s+)?\b({month_pat})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b",
            working,
            flags=re.IGNORECASE,
        )
        if md_match:
            day = int(md_match.group(2))
            if 1 <= day <= 31:
                month_of_year = MONTHS[md_match.group(1).lower()]
                day_of_month = day
                working = _mask_span(working, md_match.start(), md_match.end())
    if month_of_year is None and day_of_month is None:
        dm_match = re.search(
            rf"(?:\bevery\s+)?(?:\bthe\s+)?\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({month_pat})\b",
            working,
            flags=re.IGNORECASE,
        )
        if dm_match:
            day = int(dm_match.group(1))
            if 1 <= day <= 31:
                day_of_month = day
                month_of_year = MONTHS[dm_match.group(2).lower()]
                working = _mask_span(working, dm_match.start(), dm_match.end())

    # 8. Recurring day-of-month ("on 16th of every month", "every month on the 16th", "the 16th")
    if day_of_month is None:
        dom_patterns = (
            r"(?:\bon\s+)?(?:\bthe\s+)?(\d{1,2})(?:st|nd|rd|th)\s+of\s+(?:every|each)\s+month\b",
            r"(?:\bevery|\beach)\s+(?:month\s+on\s+(?:the\s+)?)?(\d{1,2})(?:st|nd|rd|th)\b",
            r"(?:\bon\s+)?\bthe\s+(\d{1,2})(?:st|nd|rd|th)\b",
        )
        for pat in dom_patterns:
            dom_match = re.search(pat, working, flags=re.IGNORECASE)
            if dom_match:
                day = int(dom_match.group(1))
                if 1 <= day <= 31:
                    day_of_month = day
                    working = _mask_span(working, dom_match.start(), dom_match.end())
                    break

    # 9. Recurring Month only ("every August", "in August", "during August")
    if month_of_year is None:
        m_match = re.search(
            rf"(?:\bevery|\bin|\bduring)\s+({month_pat})\b",
            working,
            flags=re.IGNORECASE,
        )
        if m_match:
            month_of_year = MONTHS[m_match.group(1).lower()]
            working = _mask_span(working, m_match.start(), m_match.end())

    # 10. Recurring weekdays ("weekends", "weekdays", "on Mondays", "every Sunday")
    weekend_match = re.search(r"(?:\bon\s+|\bevery\s+)?\bweekends?\b", working, flags=re.IGNORECASE)
    if weekend_match:
        weekdays = [0, 6]
        working = _mask_span(working, weekend_match.start(), weekend_match.end())
    else:
        weekday_match = re.search(
            r"(?:\bon\s+|\bevery\s+)?\bweekdays?\b", working, flags=re.IGNORECASE
        )
        if weekday_match:
            weekdays = [1, 2, 3, 4, 5]
            working = _mask_span(working, weekday_match.start(), weekday_match.end())
        else:
            dow_pat = "|".join(WEEKDAYS.keys())
            dow_match = re.search(
                rf"(?:\bon|\bevery)\s+({dow_pat})s?\b", working, flags=re.IGNORECASE
            )
            if dow_match:
                weekdays = [WEEKDAYS[dow_match.group(1).lower()]]
                working = _mask_span(working, dow_match.start(), dow_match.end())

    # 11. Standalone YYYY (still runs when recurring calendar hints were extracted)
    if date_from is None and date_to is None:
        year_match = re.search(r"\b(19\d{2}|20\d{2})\b", working)
        if year_match:
            year = int(year_match.group(1))
            date_from = f"{year:04d}-01-01T00:00:00+00:00"
            date_to = f"{year:04d}-12-31T23:59:59+00:00"
            working = _mask_span(working, year_match.start(), year_match.end())

    return working, date_from, date_to, day_of_month, month_of_year, weekdays


def parse_query(
    query: str,
    *,
    known_people: list[str],
    known_places: list[str] | None = None,
    reference_date: date | None = None,
) -> ParsedQuery:
    """Extract known Person names/aliases, Place hints, calendar hints, and metadata filters."""
    raw = query.strip()
    if not raw:
        return ParsedQuery(
            raw_query="",
            person_names=[],
            date_from=None,
            date_to=None,
            semantic_text="",
        )

    ref = reference_date or date.today()
    working = raw
    place_contains: str | None = None
    quoted_place = re.search(r'\bplace:"([^"]+)"', working, flags=re.IGNORECASE)
    if quoted_place:
        place_contains = quoted_place.group(1).strip() or None
        working = _mask_span(working, quoted_place.start(), quoted_place.end())
    else:
        plain_place = re.search(r"\bplace:([^\s]+)", working, flags=re.IGNORECASE)
        if plain_place:
            place_contains = plain_place.group(1).strip().strip('"') or None
            working = _mask_span(working, plain_place.start(), plain_place.end())
    (
        working,
        media_type,
        filename_contains,
        tags,
        camera_contains,
        ocr_query,
        has_text,
    ) = _extract_metadata_hints(working)

    matched_people: list[tuple[int, str]] = []
    # Longest-first prevents "Bob" from shadowing "Uncle Bob".
    for name in sorted({p.strip() for p in known_people if p.strip()}, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", flags=re.IGNORECASE)
        match = pattern.search(working)
        if match:
            matched_people.append((match.start(), name))
            working = _mask_span(working, match.start(), match.end())

    matched_people.sort(key=lambda pair: pair[0])
    person_names = [name for _, name in matched_people]

    working, date_from, date_to, day_of_month, month_of_year, weekdays = _extract_date_hints(
        working, ref
    )

    if place_contains is None and known_places:
        candidates = sorted(
            {p.strip() for p in known_places if p and len(p.strip()) >= 3},
            key=lambda name: (-len(name), name.lower(), name),
        )
        for place_name in candidates:
            pattern = re.compile(
                rf"(?<!\w){re.escape(place_name)}(?!\w)", flags=re.IGNORECASE
            )
            match = pattern.search(working)
            if match:
                place_contains = place_name
                working = _mask_span(working, match.start(), match.end())
                break

    tokens = [tok for tok in working.split() if tok]
    has_any_filter = any(
        [
            person_names,
            date_from is not None,
            date_to is not None,
            day_of_month is not None,
            month_of_year is not None,
            weekdays,
            media_type is not None,
            filename_contains is not None,
            tags,
            camera_contains is not None,
            ocr_query is not None,
            has_text,
            place_contains is not None,
        ]
    )
    if has_any_filter:
        while tokens and tokens[0].lower() in STOP_CONNECTORS:
            tokens.pop(0)
        while tokens and tokens[-1].lower() in STOP_CONNECTORS:
            tokens.pop()
        if person_names:
            tokens = [tok for tok in tokens if tok.lower() not in {"and", "with"}]

    return ParsedQuery(
        raw_query=raw,
        person_names=person_names,
        date_from=date_from,
        date_to=date_to,
        semantic_text=" ".join(tokens).strip(),
        day_of_month=day_of_month,
        month_of_year=month_of_year,
        weekdays=weekdays,
        media_type=media_type,
        filename_contains=filename_contains,
        tags=tags,
        camera_contains=camera_contains,
        ocr_query=ocr_query,
        has_text=has_text,
        place_contains=place_contains,
    )
