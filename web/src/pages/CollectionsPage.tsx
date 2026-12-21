import { useCallback, useEffect, useState, type FormEvent } from "react";
import * as api from "../api/client";
import { Lightbox } from "../components/Lightbox";

export function CollectionsPage() {
  const [collections, setCollections] = useState<api.Collection[]>([]);
  const [people, setPeople] = useState<api.Person[]>([]);
  const [allMedia, setAllMedia] = useState<api.MediaItem[]>([]);
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"manual" | "smart">("manual");
  const [smartQuery, setSmartQuery] = useState("");
  const [activeCollection, setActiveCollection] = useState<api.Collection | null>(null);
  const [items, setItems] = useState<api.MediaItem[]>([]);
  const [addMediaId, setAddMediaId] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editName, setEditName] = useState("");
  const [editQuery, setEditQuery] = useState("");
  const [activeUid, setActiveUid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [colsRes, peopleRes, mediaRes] = await Promise.all([
        api.listCollections(),
        api.listPeople(),
        api.listMedia({ limit: 100 }),
      ]);
      setCollections(colsRes.collections);
      setPeople(peopleRes.people);
      setAllMedia(mediaRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load collections");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleCreate(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) return;
    setError(null);
    try {
      const created = await api.createCollection({
        name: name.trim(),
        kind,
        smart_query: kind === "smart" ? smartQuery.trim() : null,
      });
      setName("");
      setSmartQuery("");
      await load();
      setActiveCollection(created);
      const res = await api.listCollectionItems(created.id);
      setItems(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create collection");
    }
  }

  async function openCollection(col: api.Collection) {
    setActiveCollection(col);
    setAddMediaId("");
    const res = await api.listCollectionItems(col.id);
    setItems(res.items);
  }

  async function handleSaveEdit(col: api.Collection) {
    if (!editName.trim()) return;
    const updated = await api.updateCollection(col.id, {
      name: editName.trim(),
      smart_query: col.kind === "smart" ? editQuery.trim() : undefined,
    });
    setEditingId(null);
    await load();
    if (activeCollection?.id === col.id) {
      setActiveCollection(updated);
      const res = await api.listCollectionItems(updated.id);
      setItems(res.items);
    }
  }

  async function handleAddItem() {
    if (!activeCollection || !addMediaId) return;
    await api.addCollectionItem(activeCollection.id, Number(addMediaId));
    setAddMediaId("");
    const res = await api.listCollectionItems(activeCollection.id);
    setItems(res.items);
  }

  async function handleRemoveItem(mediaId: number) {
    if (!activeCollection) return;
    await api.removeCollectionItem(activeCollection.id, mediaId);
    const res = await api.listCollectionItems(activeCollection.id);
    setItems(res.items);
  }

  const existingIds = new Set(items.map((item) => item.id));
  const addableMedia = allMedia.filter((item) => !existingIds.has(item.id));

  return (
    <section className="page">
      <h2>Collections</h2>
      {error && <p className="error">{error}</p>}

      <form className="panel row" onSubmit={(e) => void handleCreate(e)}>
        <input
          type="text"
          placeholder="Collection name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <select
          aria-label="Collection type"
          value={kind}
          onChange={(e) => setKind(e.target.value as "manual" | "smart")}
        >
          <option value="manual">Manual</option>
          <option value="smart">Smart (saved query)</option>
        </select>
        {kind === "smart" && (
          <input
            type="text"
            placeholder="Saved search query"
            value={smartQuery}
            onChange={(e) => setSmartQuery(e.target.value)}
          />
        )}
        <button type="submit">Create collection</button>
      </form>

      <div className="card-grid">
        {collections.map((col) => (
          <div key={col.id} className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            {editingId === col.id ? (
              <>
                <input
                  type="text"
                  aria-label="Edit collection name"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                />
                {col.kind === "smart" && (
                  <input
                    type="text"
                    aria-label="Edit smart query"
                    value={editQuery}
                    onChange={(e) => setEditQuery(e.target.value)}
                  />
                )}
                <div className="row">
                  <button type="button" onClick={() => void handleSaveEdit(col)}>
                    Save
                  </button>
                  <button type="button" className="secondary" onClick={() => setEditingId(null)}>
                    Cancel
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <strong>{col.name}</strong>
                  <span className="hint-chip">{col.kind}</span>
                </div>
                {col.smart_query && <span className="muted">Query: {col.smart_query}</span>}
                <div className="row">
                  <button type="button" onClick={() => void openCollection(col)}>
                    Open
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      setEditingId(col.id);
                      setEditName(col.name);
                      setEditQuery(col.smart_query ?? "");
                    }}
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    className="danger"
                    onClick={async () => {
                      await api.deleteCollection(col.id);
                      if (activeCollection?.id === col.id) {
                        setActiveCollection(null);
                        setItems([]);
                      }
                      await load();
                    }}
                  >
                    Delete
                  </button>
                </div>
              </>
            )}
          </div>
        ))}
      </div>

      {activeCollection && (
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h3>
              {activeCollection.name} ({items.length})
            </h3>
            {activeCollection.kind === "manual" && (
              <div className="row">
                <select
                  aria-label="Add photo to collection"
                  value={addMediaId}
                  onChange={(e) => setAddMediaId(e.target.value)}
                >
                  <option value="">Select photo...</option>
                  {addableMedia.map((media) => (
                    <option key={media.id} value={media.id}>
                      {media.filename}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={!addMediaId}
                  onClick={() => void handleAddItem()}
                >
                  Add to collection
                </button>
              </div>
            )}
          </div>
          <div className="media-grid">
            {items.map((item) => (
              <div key={item.uid} style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <button
                  type="button"
                  className="media-card"
                  onClick={() => setActiveUid(item.uid)}
                >
                  <img src={item.thumbnail_url} alt={item.filename} />
                  <div className="media-card-meta">{item.filename}</div>
                </button>
                {activeCollection.kind === "manual" && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => void handleRemoveItem(item.id)}
                  >
                    Remove
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {activeUid && (
        <Lightbox
          mediaUid={activeUid}
          items={items}
          onNavigate={(uid) => setActiveUid(uid)}
          people={people}
          onClose={() => setActiveUid(null)}
          onTagged={() => void load()}
        />
      )}
    </section>
  );
}
