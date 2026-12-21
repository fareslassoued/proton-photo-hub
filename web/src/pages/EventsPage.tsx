import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import * as api from "../api/client";
import { Lightbox } from "../components/Lightbox";

const PAGE_SIZE = 40;

export function EventsPage() {
  const [events, setEvents] = useState<api.HubEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [years, setYears] = useState<number[]>([]);
  const [yearFilter, setYearFilter] = useState("");
  const [queryInput, setQueryInput] = useState("");
  const [queryFilter, setQueryFilter] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [activeEvent, setActiveEvent] = useState<api.HubEvent | null>(null);
  const [items, setItems] = useState<api.MediaItem[]>([]);
  const [activeUid, setActiveUid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loadRequestIdRef = useRef(0);
  const eventItemsRequestIdRef = useRef(0);

  const load = useCallback(
    async (opts?: { append?: boolean; offset?: number; year?: string; q?: string }) => {
      const requestId = ++loadRequestIdRef.current;
      const append = Boolean(opts?.append);
      const year = opts?.year ?? "";
      const q = (opts?.q ?? "").trim();
      const offset = opts?.offset ?? 0;
      if (append) setLoadingMore(true);
      else setLoadingMore(false);
      setError(null);
      try {
        const data = await api.listEvents({
          limit: PAGE_SIZE,
          offset,
          year: year ? Number(year) : undefined,
          q: q || undefined,
        });
        if (requestId !== loadRequestIdRef.current) return;
        setEvents((prev) => (append ? [...prev, ...data.events] : data.events));
        setTotal(data.total);
        setYears(data.years);
      } catch (err) {
        if (requestId !== loadRequestIdRef.current) return;
        setError(err instanceof Error ? err.message : "Failed to load events");
      } finally {
        if (append && requestId === loadRequestIdRef.current) setLoadingMore(false);
      }
    },
    []
  );

  useEffect(() => {
    void load();
  }, [load]);

  function handleFilterSubmit(event: FormEvent) {
    event.preventDefault();
    const cleaned = queryInput.trim();
    setQueryFilter(cleaned);
    void load({ offset: 0, year: yearFilter, q: cleaned });
  }

  function handleYearChange(value: string) {
    setYearFilter(value);
    void load({ offset: 0, year: value, q: queryFilter });
  }

  async function handleRefresh() {
    setError(null);
    try {
      await api.refreshEvents();
      await load({ offset: 0, year: yearFilter, q: queryFilter });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to refresh events");
    }
  }

  async function saveTitle(eventId: number) {
    try {
      await api.renameEvent(eventId, draftTitle);
      setEditingId(null);
      await load({ offset: 0, year: yearFilter, q: queryFilter });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to rename event");
    }
  }

  async function openEvent(evt: api.HubEvent) {
    const requestId = ++eventItemsRequestIdRef.current;
    setActiveEvent(evt);
    setItems([]);
    setActiveUid(null);
    setError(null);
    try {
      const res = await api.listEventItems(evt.id);
      if (requestId !== eventItemsRequestIdRef.current) return;
      setItems(res.items);
    } catch (err) {
      if (requestId !== eventItemsRequestIdRef.current) return;
      setError(err instanceof Error ? err.message : "Failed to load event photos");
    }
  }

  return (
    <section className="page">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>Events</h2>
        <div className="row">
          <span className="muted">{total} events</span>
          <button
            type="button"
            className="secondary"
            onClick={() => void handleRefresh()}
          >
            Refresh events
          </button>
        </div>
      </div>

      <div className="panel">
        <form className="search-bar" onSubmit={handleFilterSubmit}>
          <select
            aria-label="Filter events by year"
            value={yearFilter}
            onChange={(e) => handleYearChange(e.target.value)}
          >
            <option value="">All years</option>
            {years.map((year) => (
              <option key={year} value={year}>
                {year}
              </option>
            ))}
          </select>
          <input
            type="text"
            aria-label="Search events by title"
            placeholder="Search events by title..."
            value={queryInput}
            onChange={(e) => setQueryInput(e.target.value)}
          />
          <button type="submit">Search</button>
        </form>
      </div>

      {error && <p className="error">{error}</p>}
      {events.length === 0 && <p className="muted">No events grouped yet.</p>}

      <div className="card-grid">
        {events.map((evt) => (
          <div key={evt.id} className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.55rem" }}>
            {evt.cover_thumbnail_url && (
              <img
                src={evt.cover_thumbnail_url}
                alt={evt.title}
                loading="lazy"
                className="event-cover"
              />
            )}
            {editingId === evt.id ? (
              <div className="row">
                <input
                  type="text"
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                />
                <button type="button" onClick={() => void saveTitle(evt.id)}>
                  Save title
                </button>
                <button type="button" className="secondary" onClick={() => setEditingId(null)}>
                  Cancel
                </button>
              </div>
            ) : (
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong>{evt.title}</strong>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => {
                    setEditingId(evt.id);
                    setDraftTitle(evt.title);
                  }}
                >
                  Rename
                </button>
              </div>
            )}
            <span className="muted">
              {evt.item_count} items · {evt.start_at.slice(0, 10)} → {evt.end_at.slice(0, 10)}
            </span>
            <button
              type="button"
              onClick={() => void openEvent(evt)}
            >
              View photos
            </button>
          </div>
        ))}
      </div>

      {events.length < total && (
        <div className="row" style={{ justifyContent: "center" }}>
          <button
            type="button"
            className="secondary"
            disabled={loadingMore}
            onClick={() =>
              void load({
                append: true,
                offset: events.length,
                year: yearFilter,
                q: queryFilter,
              })
            }
          >
            {loadingMore ? "Loading..." : `Load more (${events.length} / ${total})`}
          </button>
        </div>
      )}

      {activeEvent && (
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <h3>{activeEvent.title}</h3>
          <div className="media-grid">
            {items.map((item) => (
              <button
                key={item.uid}
                type="button"
                className="media-card"
                onClick={() => setActiveUid(item.uid)}
              >
                <img src={item.thumbnail_url} alt={item.filename} />
                <div className="media-card-meta">{item.filename}</div>
              </button>
            ))}
          </div>
        </div>
      )}

      {activeUid && (
        <Lightbox
          mediaUid={activeUid}
          items={items}
          onNavigate={(uid) => setActiveUid(uid)}
          people={[]}
          onClose={() => setActiveUid(null)}
        />
      )}
    </section>
  );
}
