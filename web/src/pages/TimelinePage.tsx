import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import * as api from "../api/client";
import { Lightbox } from "../components/Lightbox";

const DEFAULT_VISIBLE_PEOPLE = 8;

function formatTagLabel(tag: string): string {
  const spaced = tag.replace(/[_-]+/g, " ").trim();
  if (!spaced) return tag;
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function queryMentionsName(query: string, name: string): boolean {
  if (!query.trim() || !name.trim()) return false;
  return new RegExp(`(?<!\\w)${escapeRegExp(name)}(?!\\w)`, "i").test(query);
}

const TAG_KEYWORD_PATTERNS: Record<string, RegExp> = {
  favorites: /\bfavou?rites\b/i,
  screenshots: /\bscreenshots?\b/i,
  selfies: /\bselfies?\b/i,
  panoramas: /\bpanoramas?\b/i,
};

function queryMentionsTag(query: string, tag: string): boolean {
  if (!query.trim() || !tag.trim()) return false;
  if (new RegExp(`\\btag:${escapeRegExp(tag)}\\b`, "i").test(query)) return true;
  const kwPattern = TAG_KEYWORD_PATTERNS[tag.toLowerCase()];
  return Boolean(kwPattern && kwPattern.test(query));
}

const MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

const WEEKDAY_NAMES = [
  "Sunday",
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
];

function ordinalSuffix(day: number): string {
  if (day >= 11 && day <= 13) return `${day}th`;
  switch (day % 10) {
    case 1:
      return `${day}st`;
    case 2:
      return `${day}nd`;
    case 3:
      return `${day}rd`;
    default:
      return `${day}th`;
  }
}

function formatWeekdayChip(days: number[]): string {
  const sorted = [...days].sort((a, b) => a - b);
  if (sorted.length === 2 && sorted[0] === 0 && sorted[1] === 6) return "Weekends";
  if (sorted.length === 5 && sorted[0] === 1 && sorted[4] === 5) return "Weekdays";
  return sorted.map((d) => WEEKDAY_NAMES[d] ?? String(d)).join(", ");
}

export function TimelinePage() {
  const [query, setQuery] = useState("");
  const [people, setPeople] = useState<api.Person[]>([]);
  const [selectedPersonIds, setSelectedPersonIds] = useState<number[]>([]);
  const [peopleExpanded, setPeopleExpanded] = useState(false);
  const [peopleFilter, setPeopleFilter] = useState("");
  const [tags, setTags] = useState<api.SearchTagCount[]>([]);
  const [selectedTags, setSelectedTags] = useState<string[]>([]);
  const [hasTextOnly, setHasTextOnly] = useState(false);
  const [mediaType, setMediaType] = useState<string>("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [results, setResults] = useState<api.MediaItem[]>([]);
  const [total, setTotal] = useState(0);
  const [parsed, setParsed] = useState<api.ParsedQuery | null>(null);
  const [activeUid, setActiveUid] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [smartFormOpen, setSmartFormOpen] = useState(false);
  const [smartName, setSmartName] = useState("");
  const [savingSmart, setSavingSmart] = useState(false);
  const [smartNotice, setSmartNotice] = useState<string | null>(null);
  const searchRequestIdRef = useRef(0);

  useEffect(() => {
    if (!smartNotice) return;
    const timer = window.setTimeout(() => setSmartNotice(null), 5000);
    return () => window.clearTimeout(timer);
  }, [smartNotice]);

  const loadPeople = useCallback(async () => {
    try {
      const data = await api.listPeople();
      setPeople(data.people);
    } catch {
      // Keep UI usable if people list fails transiently.
    }
  }, []);

  const loadTags = useCallback(async () => {
    try {
      const data = await api.listSearchTags();
      setTags(data?.tags ?? []);
    } catch {
      // Keep UI usable if tag counts fail transiently.
    }
  }, []);

  const runSearch = useCallback(
    async (override?: {
      q?: string;
      personIds?: number[];
      tags?: string[];
      hasText?: boolean;
      mediaType?: string;
      dateFrom?: string;
      dateTo?: string;
      offset?: number;
      append?: boolean;
    }) => {
      const isAppend = Boolean(override?.append);
      const requestId = ++searchRequestIdRef.current;
      if (isAppend) {
        setLoadingMore(true);
      } else {
        setLoading(true);
        setLoadingMore(false);
      }
      setError(null);
      try {
        const res = await api.searchMedia({
          q: override?.q ?? query,
          person_ids: override?.personIds ?? selectedPersonIds,
          tags: override?.tags ?? selectedTags,
          has_text: override?.hasText ?? hasTextOnly,
          media_type: (override?.mediaType ?? mediaType) || undefined,
          date_from: (override?.dateFrom ?? dateFrom) || undefined,
          date_to: (override?.dateTo ?? dateTo) || undefined,
          limit: 60,
          offset: override?.offset ?? 0,
        });
        if (requestId !== searchRequestIdRef.current) return;
        setResults((prev) => (isAppend ? [...prev, ...res.results] : res.results));
        setTotal(res.total);
        setParsed(res.parsed);
      } catch (err) {
        if (requestId !== searchRequestIdRef.current) return;
        setError(err instanceof Error ? err.message : "Search failed");
      } finally {
        if (requestId === searchRequestIdRef.current) {
          setLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [query, selectedPersonIds, selectedTags, hasTextOnly, mediaType, dateFrom, dateTo]
  );

  useEffect(() => {
    void loadPeople();
    void loadTags();
    void runSearch({ q: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    void runSearch();
  }

  function togglePersonChip(personId: number) {
    const next = selectedPersonIds.includes(personId)
      ? selectedPersonIds.filter((id) => id !== personId)
      : [...selectedPersonIds, personId];
    setSelectedPersonIds(next);
    void runSearch({ personIds: next });
  }

  function toggleTagChip(tag: string) {
    const next = selectedTags.includes(tag)
      ? selectedTags.filter((item) => item !== tag)
      : [...selectedTags, tag];
    setSelectedTags(next);
    void runSearch({ tags: next });
  }

  function clearSelectedTags() {
    setSelectedTags([]);
    void runSearch({ tags: [] });
  }

  const hasActiveFilters = Boolean(
    query.trim() ||
      selectedPersonIds.length > 0 ||
      selectedTags.length > 0 ||
      hasTextOnly ||
      mediaType ||
      dateFrom ||
      dateTo
  );

  useEffect(() => {
    if (!hasActiveFilters && smartFormOpen) {
      setSmartFormOpen(false);
    }
  }, [hasActiveFilters, smartFormOpen]);

  function buildSmartQuery(): string {
    let baseQuery = query.trim();
    if (mediaType && baseQuery) {
      baseQuery = baseQuery.replace(/\btype:(?:photo|video)\b/gi, "").replace(/\s+/g, " ").trim();
    }
    const parts: string[] = [];
    if (baseQuery) parts.push(baseQuery);
    for (const personId of selectedPersonIds) {
      const person = people.find((item) => item.id === personId);
      if (!person) continue;
      const mentioned =
        baseQuery &&
        (queryMentionsName(baseQuery, person.name) ||
          (person.aliases ?? []).some((alias) => queryMentionsName(baseQuery, alias.alias)));
      if (mentioned) continue;
      parts.push(person.name);
    }
    for (const tag of selectedTags) {
      if (baseQuery && queryMentionsTag(baseQuery, tag)) continue;
      parts.push(`tag:${tag}`);
    }
    if (hasTextOnly && !/\b(?:has:text|documents|docs)\b/i.test(baseQuery)) {
      parts.push("has:text");
    }
    if (mediaType) parts.push(`type:${mediaType}`);
    if (dateFrom && !new RegExp(`\\bfrom:${escapeRegExp(dateFrom)}\\b`, "i").test(baseQuery)) {
      parts.push(`from:${dateFrom}`);
    }
    if (dateTo && !new RegExp(`\\bto:${escapeRegExp(dateTo)}\\b`, "i").test(baseQuery)) {
      parts.push(`to:${dateTo}`);
    }
    return parts.join(" ");
  }

  function suggestSmartCollectionName(): string {
    const trimmedQuery = query.trim();
    const parts: string[] = [];
    if (trimmedQuery) parts.push(trimmedQuery);
    for (const personId of selectedPersonIds) {
      const person = people.find((item) => item.id === personId);
      if (!person) continue;
      if (trimmedQuery && queryMentionsName(trimmedQuery, person.name)) continue;
      parts.push(person.name);
    }
    for (const tag of selectedTags) parts.push(formatTagLabel(tag));
    if (hasTextOnly) parts.push("Documents");
    if (mediaType === "photo") parts.push("Photos");
    else if (mediaType === "video") parts.push("Videos");
    if (dateFrom || dateTo) parts.push(`${dateFrom || "..."} – ${dateTo || "..."}`);
    return (parts.join(" · ") || "Smart Collection").slice(0, 160);
  }

  function openSmartCollectionForm() {
    setSmartName(suggestSmartCollectionName());
    setSmartFormOpen(true);
  }

  async function handleSaveSmartCollection(event: FormEvent) {
    event.preventDefault();
    const name = smartName.trim();
    const smartQuery = buildSmartQuery();
    if (!name || !smartQuery || savingSmart) return;
    setSavingSmart(true);
    setError(null);
    try {
      const created = await api.createCollection({
        name,
        kind: "smart",
        smart_query: smartQuery,
      });
      setSmartFormOpen(false);
      setSmartNotice(`Saved Smart Collection "${created.name}"`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save Smart Collection");
    } finally {
      setSavingSmart(false);
    }
  }

  const smartQueryPreview = buildSmartQuery();

  const hasExtraPeople = people.length > DEFAULT_VISIBLE_PEOPLE;
  const trimmedPeopleFilter = peopleFilter.trim().toLowerCase();
  const visiblePeople = peopleExpanded
    ? trimmedPeopleFilter
      ? people.filter(
          (person) =>
            person.name.toLowerCase().includes(trimmedPeopleFilter) ||
            (person.aliases ?? []).some((alias) =>
              alias.alias.toLowerCase().includes(trimmedPeopleFilter)
            )
        )
      : people
    : people.filter(
        (person, index) => index < DEFAULT_VISIBLE_PEOPLE || selectedPersonIds.includes(person.id)
      );
  const hiddenPeopleCount = Math.max(0, people.length - visiblePeople.length);

  const parsedYear =
    parsed?.date_from &&
    parsed.date_to &&
    parsed.date_from.slice(0, 4) === parsed.date_to.slice(0, 4) &&
    parsed.date_from.endsWith("-01-01T00:00:00+00:00") &&
    parsed.date_to.endsWith("-12-31T23:59:59+00:00")
      ? parsed.date_from.slice(0, 4)
      : null;

  const hasParsedChips = Boolean(
    parsed &&
      (parsed.person_names.length > 0 ||
        parsedYear ||
        parsed.date_from ||
        parsed.date_to ||
        parsed.day_of_month ||
        parsed.month_of_year ||
        (parsed.weekdays?.length ?? 0) > 0 ||
        parsed.media_type ||
        parsed.filename_contains ||
        (parsed.tags?.length ?? 0) > 0 ||
        parsed.camera_contains ||
        parsed.ocr_query ||
        parsed.has_text ||
        parsed.semantic_text)
  );

  return (
    <section className="page">
      <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
        <form className="search-bar" onSubmit={handleSubmit}>
          <input
            type="search"
            placeholder="Try: Sarah beach 2024, on 16th of every month, or weekends"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <select
            aria-label="Media type"
            value={mediaType}
            onChange={(e) => {
              setMediaType(e.target.value);
              void runSearch({ mediaType: e.target.value });
            }}
          >
            <option value="">All media</option>
            <option value="photo">Photos</option>
            <option value="video">Videos</option>
          </select>
          <input
            type="date"
            aria-label="From date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
          <input
            type="date"
            aria-label="To date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
          <button type="submit">Search</button>
        </form>

        <div className="row">
          <button
            type="button"
            className={`chip ${hasTextOnly ? "selected" : ""}`}
            aria-pressed={hasTextOnly}
            onClick={() => {
              const next = !hasTextOnly;
              setHasTextOnly(next);
              void runSearch({ hasText: next });
            }}
          >
            Documents (OCR)
          </button>
          {people.length > 0 && (
            <>
              <span className="muted">People:</span>
              {hasExtraPeople && peopleExpanded && (
                <input
                  type="text"
                  className="people-filter-input"
                  aria-label="Filter people"
                  placeholder="Filter people by name or alias..."
                  value={peopleFilter}
                  onChange={(e) => setPeopleFilter(e.target.value)}
                />
              )}
              {visiblePeople.map((person) => (
                <button
                  key={person.id}
                  type="button"
                  className={`chip ${selectedPersonIds.includes(person.id) ? "selected" : ""}`}
                  onClick={() => togglePersonChip(person.id)}
                >
                  {person.name} ({person.media_count})
                </button>
              ))}
              {peopleExpanded && visiblePeople.length === 0 && (
                <span className="muted">No matching people</span>
              )}
              {selectedPersonIds.length > 0 && (
                <button
                  type="button"
                  className="chip"
                  onClick={() => {
                    setSelectedPersonIds([]);
                    void runSearch({ personIds: [] });
                  }}
                >
                  Clear people
                </button>
              )}
              {hasExtraPeople && (
                <button
                  type="button"
                  className="chip chip-toggle"
                  aria-expanded={peopleExpanded}
                  onClick={() => {
                    if (peopleExpanded) {
                      setPeopleFilter("");
                      setPeopleExpanded(false);
                    } else {
                      setPeopleExpanded(true);
                    }
                  }}
                >
                  {peopleExpanded
                    ? "Show less"
                    : hiddenPeopleCount > 0
                      ? `+${hiddenPeopleCount} more`
                      : "Filter people"}
                </button>
              )}
            </>
          )}
        </div>

        {(tags.length > 0 || selectedTags.length > 0) && (
          <div className="row tag-row">
            <span className="muted">Tags:</span>
            {tags.map((tag) => (
              <button
                key={tag.tag}
                type="button"
                className={`chip ${selectedTags.includes(tag.tag) ? "selected" : ""}`}
                aria-pressed={selectedTags.includes(tag.tag)}
                onClick={() => toggleTagChip(tag.tag)}
              >
                {formatTagLabel(tag.tag)} ({tag.count})
              </button>
            ))}
            {selectedTags.length > 0 && (
              <button type="button" className="chip" onClick={clearSelectedTags}>
                Clear tags
              </button>
            )}
          </div>
        )}

        {parsed && hasParsedChips && (
          <div className="row">
            <span className="muted">Parsed:</span>
            {parsed.person_names.map((name) => (
              <span key={name} className="hint-chip">
                Person: {name}
              </span>
            ))}
            {parsed.day_of_month && parsed.month_of_year && (
              <span className="hint-chip">
                Every {MONTH_NAMES[parsed.month_of_year - 1]} {parsed.day_of_month}
              </span>
            )}
            {parsed.day_of_month && !parsed.month_of_year && (
              <span className="hint-chip">
                Day: {ordinalSuffix(parsed.day_of_month)} of every month
              </span>
            )}
            {!parsed.day_of_month && parsed.month_of_year && (
              <span className="hint-chip">Month: {MONTH_NAMES[parsed.month_of_year - 1]}</span>
            )}
            {(parsed.weekdays?.length ?? 0) > 0 && (
              <span className="hint-chip">{formatWeekdayChip(parsed.weekdays ?? [])}</span>
            )}
            {parsedYear && <span className="hint-chip">Year: {parsedYear}</span>}
            {!parsedYear && (parsed.date_from || parsed.date_to) && (
              <span className="hint-chip">
                {parsed.date_from && parsed.date_to
                  ? `Dates: ${parsed.date_from.slice(0, 10)} → ${parsed.date_to.slice(0, 10)}`
                  : parsed.date_from
                    ? `From: ${parsed.date_from.slice(0, 10)}`
                    : `Until: ${parsed.date_to!.slice(0, 10)}`}
              </span>
            )}
            {parsed.media_type && <span className="hint-chip">Type: {parsed.media_type}</span>}
            {parsed.filename_contains && (
              <span className="hint-chip">Filename: {parsed.filename_contains}</span>
            )}
            {(parsed.tags ?? []).map((tag) => (
              <span key={tag} className="hint-chip">
                Tag: {tag}
              </span>
            ))}
            {parsed.camera_contains && (
              <span className="hint-chip">Camera: {parsed.camera_contains}</span>
            )}
            {parsed.ocr_query && <span className="hint-chip">OCR: {parsed.ocr_query}</span>}
            {parsed.has_text && <span className="hint-chip">Documents</span>}
            {parsed.semantic_text && (
              <span className="hint-chip">Scene: {parsed.semantic_text}</span>
            )}
          </div>
        )}
      </div>

      {error && <p className="error">{error}</p>}
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="muted">{loading ? "Searching..." : `${total} items`}</span>
        {hasActiveFilters && !smartFormOpen && (
          <button type="button" className="secondary" onClick={openSmartCollectionForm}>
            Save as Smart Collection
          </button>
        )}
      </div>

      {hasActiveFilters && smartFormOpen && (
        <div className="panel smart-collection-form">
          <form
            className="row"
            style={{ alignItems: "flex-end" }}
            onSubmit={(event) => void handleSaveSmartCollection(event)}
          >
            <label className="smart-collection-field">
              <span className="muted">Collection name</span>
              <input
                type="text"
                aria-label="Smart collection name"
                maxLength={160}
                value={smartName}
                disabled={savingSmart}
                onChange={(event) => setSmartName(event.target.value)}
              />
            </label>
            <div className="smart-collection-field" style={{ flex: 1 }}>
              <span className="muted">Smart query preview</span>
              <code className="smart-query-preview">{smartQueryPreview}</code>
            </div>
            <button type="submit" disabled={!smartName.trim() || !smartQueryPreview || savingSmart}>
              {savingSmart ? "Saving..." : "Save"}
            </button>
            <button
              type="button"
              className="secondary"
              disabled={savingSmart}
              onClick={() => setSmartFormOpen(false)}
            >
              Cancel
            </button>
          </form>
        </div>
      )}

      {smartNotice && (
        <div className="toast toast-ok" role="status">
          <span>{smartNotice}</span>
          <button
            type="button"
            className="secondary"
            aria-label="Dismiss notification"
            onClick={() => setSmartNotice(null)}
          >
            ×
          </button>
        </div>
      )}

      <div className="media-grid">
        {results.map((item) => (
          <button
            key={item.uid}
            type="button"
            className="media-card"
            aria-label={item.filename}
            onClick={() => setActiveUid(item.uid)}
          >
            <img src={item.thumbnail_url} alt={item.filename} loading="lazy" />
            {item.media_type === "video" && <span className="badge-video">VIDEO</span>}
            <div className="media-card-meta">
              {item.filename} · {item.captured_at.slice(0, 10)}
            </div>
          </button>
        ))}
      </div>

      {results.length < total && (
        <div className="row" style={{ justifyContent: "center" }}>
          <button
            type="button"
            className="secondary"
            disabled={loading || loadingMore}
            onClick={() => void runSearch({ offset: results.length, append: true })}
          >
            {loadingMore ? "Loading..." : `Load more (${results.length} / ${total})`}
          </button>
        </div>
      )}

      {activeUid && (
        <Lightbox
          mediaUid={activeUid}
          items={results}
          onNavigate={(uid) => setActiveUid(uid)}
          people={people}
          onClose={() => setActiveUid(null)}
          onTagged={() => {
            void loadPeople();
          }}
        />
      )}
    </section>
  );
}
