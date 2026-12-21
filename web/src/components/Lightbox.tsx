import { useCallback, useEffect, useRef, useState, type TouchEvent as ReactTouchEvent } from "react";
import * as api from "../api/client";

interface LightboxProps {
  mediaUid: string;
  items?: { uid: string }[];
  onNavigate?: (uid: string) => void;
  people: api.Person[];
  onClose: () => void;
  onTagged?: () => void;
  onSplit?: () => void;
}

function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

function formatBytes(bytes: number | null | undefined): string | null {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) return null;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${Math.round(bytes)} B`;
}

export function Lightbox({
  mediaUid,
  items,
  onNavigate,
  people,
  onClose,
  onTagged,
  onSplit,
}: LightboxProps) {
  const [detail, setDetail] = useState<api.MediaDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copiedOcr, setCopiedOcr] = useState(false);
  const [originalState, setOriginalState] = useState<"loading" | "buffering" | "ready" | "error">(
    "loading"
  );
  const [retryNonce, setRetryNonce] = useState(0);
  const [activeFaceId, setActiveFaceId] = useState<number | null>(null);
  const [tagName, setTagName] = useState("");
  const [selectedPersonId, setSelectedPersonId] = useState<string>("");
  const touchStartRef = useRef<{ x: number; y: number } | null>(null);

  const itemList = items ?? [];
  const currentIndex = itemList.findIndex((item) => item.uid === mediaUid);
  const hasNavigation = itemList.length > 1 && currentIndex !== -1 && Boolean(onNavigate);

  const navigate = useCallback(
    (delta: number) => {
      if (!onNavigate || currentIndex === -1 || itemList.length < 2) return;
      const nextIndex = currentIndex + delta;
      if (nextIndex < 0 || nextIndex >= itemList.length) return;
      onNavigate(itemList[nextIndex]!.uid);
    },
    [currentIndex, itemList, onNavigate]
  );

  useEffect(() => {
    let active = true;
    setError(null);
    setDetail(null);
    setOriginalState("loading");
    setRetryNonce(0);
    setActiveFaceId(null);
    setTagName("");
    setSelectedPersonId("");
    setCopiedOcr(false);
    api
      .getMediaDetail(mediaUid)
      .then((data) => {
        if (active) setDetail(data);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load media");
      });
    return () => {
      active = false;
    };
  }, [mediaUid]);

  useEffect(() => {
    function isEditableTarget(target: EventTarget | null): boolean {
      if (!(target instanceof HTMLElement)) return false;
      const tag = target.tagName;
      return (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        target.isContentEditable
      );
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      if (isEditableTarget(event.target)) return;
      if (!hasNavigation) return;
      event.preventDefault();
      navigate(event.key === "ArrowRight" ? 1 : -1);
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [hasNavigation, navigate, onClose]);

  function handleTouchStart(event: ReactTouchEvent<HTMLDivElement>) {
    const touch = event.touches[0];
    touchStartRef.current = touch ? { x: touch.clientX, y: touch.clientY } : null;
  }

  function handleTouchEnd(event: ReactTouchEvent<HTMLDivElement>) {
    const start = touchStartRef.current;
    touchStartRef.current = null;
    const touch = event.changedTouches[0];
    if (!start || !touch) return;
    const dx = touch.clientX - start.x;
    const dy = touch.clientY - start.y;
    if (Math.abs(dx) >= 50 && Math.abs(dx) > Math.abs(dy)) {
      navigate(dx < 0 ? 1 : -1);
    }
  }

  function handleRetry() {
    setOriginalState("loading");
    setRetryNonce((prev) => prev + 1);
  }

  const sizeLabel = formatBytes(detail?.size_bytes);
  const sizeSuffix = sizeLabel ? ` (${sizeLabel})` : "";
  const originalSrc = detail
    ? retryNonce === 0
      ? detail.original_url
      : `${detail.original_url}${detail.original_url.includes("?") ? "&" : "?"}_r=${retryNonce}`
    : "";

  async function handleSaveTag() {
    if (activeFaceId === null) return;
    setError(null);
    try {
      const payload = selectedPersonId
        ? { person_id: Number(selectedPersonId) }
        : { person_name: tagName.trim() };
      const person = await api.tagFace(activeFaceId, payload);
      setDetail((prev) =>
        prev
          ? {
              ...prev,
              faces: prev.faces.map((face) =>
                face.id === activeFaceId
                  ? { ...face, person_id: person.id, person_name: person.name, manual_lock: true }
                  : face
              ),
            }
          : prev
      );
      setActiveFaceId(null);
      setTagName("");
      setSelectedPersonId("");
      onTagged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to tag face");
    }
  }

  async function handleSplitFace() {
    if (activeFaceId === null) return;
    setError(null);
    try {
      const result = await api.splitFaces([activeFaceId]);
      setDetail((prev) =>
        prev
          ? {
              ...prev,
              faces: prev.faces.map((face) =>
                face.id === activeFaceId
                  ? {
                      ...face,
                      person_id: null,
                      person_name: null,
                      cluster_id: result.cluster_id,
                      manual_lock: true,
                    }
                  : face
              ),
            }
          : prev
      );
      setActiveFaceId(null);
      setTagName("");
      setSelectedPersonId("");
      onTagged?.();
      onSplit?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to split face");
    }
  }

  return (
    <div className="lightbox-backdrop" role="dialog" aria-modal="true" onClick={onClose}>
      <div className="lightbox-dialog" onClick={(e) => e.stopPropagation()}>
        <div className="row lightbox-header" style={{ justifyContent: "space-between" }}>
          <div className="row lightbox-header-info">
            <strong>{detail?.filename ?? mediaUid}</strong>
            {hasNavigation && (
              <div className="row lightbox-nav">
                <button
                  type="button"
                  className="secondary"
                  disabled={currentIndex <= 0}
                  onClick={() => navigate(-1)}
                >
                  ← Prev
                </button>
                <span className="muted lightbox-counter">
                  {currentIndex + 1} / {itemList.length}
                </span>
                <button
                  type="button"
                  className="secondary"
                  disabled={currentIndex >= itemList.length - 1}
                  onClick={() => navigate(1)}
                >
                  Next →
                </button>
              </div>
            )}
          </div>
          <button type="button" className="secondary" onClick={onClose}>
            Close
          </button>
        </div>

        {error && <p className="error">{error}</p>}
        {!detail && !error && (
          <div className="lightbox-status" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>Loading media details...</span>
          </div>
        )}

        {detail && (
          <>
            {detail.media_type === "photo" ? (
              originalState === "loading" || originalState === "buffering" ? (
                <div className="lightbox-status" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>
                    {detail.original_cached
                      ? `Loading full resolution from local cache${sizeSuffix}...`
                      : `Downloading & decrypting original from Proton Drive${sizeSuffix}...`}
                  </span>
                </div>
              ) : originalState === "ready" ? (
                <div className="lightbox-status lightbox-status-ok" role="status">
                  <span>
                    {`Full resolution loaded${sizeSuffix}${detail.original_cached ? " · cached locally" : ""}`}
                  </span>
                </div>
              ) : (
                <div className="lightbox-status lightbox-status-error" role="alert">
                  <span>
                    Could not download full resolution from Proton Drive — showing local thumbnail.
                  </span>
                  <button type="button" className="secondary" onClick={handleRetry}>
                    Retry
                  </button>
                </div>
              )
            ) : originalState === "loading" ? (
              <div className="lightbox-status" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>
                  {detail.original_cached
                    ? `Loading cached video${sizeSuffix}...`
                    : `Streaming & decrypting video from Proton Drive${sizeSuffix}...`}
                </span>
              </div>
            ) : originalState === "buffering" ? (
              <div className="lightbox-status" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>Buffering video from Proton Drive...</span>
              </div>
            ) : originalState === "ready" ? (
              <div className="lightbox-status lightbox-status-ok" role="status">
                <span>{`Video ready${sizeSuffix}`}</span>
              </div>
            ) : (
              <div className="lightbox-status lightbox-status-error" role="alert">
                <span>Could not stream video from Proton Drive.</span>
                <button type="button" className="secondary" onClick={handleRetry}>
                  Retry
                </button>
              </div>
            )}

            <div
              className="lightbox-stage"
              onTouchStart={handleTouchStart}
              onTouchEnd={handleTouchEnd}
              onTouchCancel={() => {
                touchStartRef.current = null;
              }}
            >
              {detail.media_type === "video" ? (
                <video
                  key={retryNonce}
                  src={originalSrc}
                  poster={detail.thumbnail_url}
                  controls
                  onLoadStart={() => setOriginalState("loading")}
                  onWaiting={() => setOriginalState("buffering")}
                  onCanPlay={() => setOriginalState("ready")}
                  onLoadedData={() => setOriginalState("ready")}
                  onError={() => setOriginalState("error")}
                />
              ) : (
                <>
                  {originalState !== "ready" && (
                    <img
                      src={detail.thumbnail_url}
                      alt={`${detail.filename} preview`}
                      className={originalState === "loading" ? "lightbox-preview" : undefined}
                    />
                  )}
                  {originalState !== "error" && (
                    <img
                      key={retryNonce}
                      src={originalSrc}
                      alt={detail.filename}
                      style={originalState === "ready" ? undefined : { display: "none" }}
                      onLoad={() => setOriginalState("ready")}
                      onError={() => setOriginalState("error")}
                    />
                  )}
                </>
              )}
              {detail.media_type === "photo" &&
                detail.faces.map((face) => (
                  <button
                    key={face.id}
                    type="button"
                    className="face-box"
                    aria-label={face.person_name ? `Tag face ${face.person_name}` : "Tag face"}
                    style={{
                      left: `${face.bbox.x * 100}%`,
                      top: `${face.bbox.y * 100}%`,
                      width: `${face.bbox.w * 100}%`,
                      height: `${face.bbox.h * 100}%`,
                    }}
                    onClick={() => {
                      setActiveFaceId(face.id);
                      setTagName(face.person_name ?? "");
                      setSelectedPersonId("");
                    }}
                  >
                    <span className="face-box-label">{face.person_name ?? "Unnamed face"}</span>
                  </button>
                ))}
            </div>

            {activeFaceId !== null && (
              <div className="panel row">
                <input
                  type="text"
                  placeholder="Person name"
                  value={tagName}
                  onChange={(e) => {
                    setTagName(e.target.value);
                    setSelectedPersonId("");
                  }}
                />
                {people.length > 0 && (
                  <select
                    aria-label="Existing person"
                    value={selectedPersonId}
                    onChange={(e) => {
                      setSelectedPersonId(e.target.value);
                      if (e.target.value) setTagName("");
                    }}
                  >
                    <option value="">Or pick existing...</option>
                    {people.map((person) => (
                      <option key={person.id} value={person.id}>
                        {person.name}
                      </option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  disabled={!selectedPersonId && !tagName.trim()}
                  onClick={() => void handleSaveTag()}
                >
                  Save tag
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => void handleSplitFace()}
                >
                  Split face
                </button>
                <button type="button" className="secondary" onClick={() => setActiveFaceId(null)}>
                  Cancel
                </button>
              </div>
            )}

            <div className="row muted">
              <span>Captured: {new Date(detail.captured_at).toLocaleString()}</span>
              <span>Type: {detail.media_type}</span>
              {detail.width && detail.height && (
                <span>
                  {detail.width} × {detail.height}
                </span>
              )}
              {typeof detail.duration_seconds === "number" && (
                <span>Duration: {formatDuration(detail.duration_seconds)}</span>
              )}
              {detail.camera_model && <span>Camera: {detail.camera_model}</span>}
              <span>Faces: {detail.faces.length}</span>
              {(detail.proton_tags ?? []).map((tag) => (
                <span key={tag} className="hint-chip">
                  {tag}
                </span>
              ))}
            </div>

            {detail.ocr_text && (
              <details className="panel" style={{ padding: "0.75rem 1rem" }}>
                <summary style={{ cursor: "pointer", fontWeight: 600 }}>
                  Extracted text (OCR)
                </summary>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem", marginTop: "0.6rem" }}>
                  <pre className="qr-payload" style={{ margin: 0, whiteSpace: "pre-wrap" }}>
                    {detail.ocr_text}
                  </pre>
                  <div>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => {
                        void navigator.clipboard?.writeText(detail.ocr_text ?? "").then(() => {
                          setCopiedOcr(true);
                          window.setTimeout(() => setCopiedOcr(false), 1500);
                        });
                      }}
                    >
                      {copiedOcr ? "Copied" : "Copy text"}
                    </button>
                  </div>
                </div>
              </details>
            )}
          </>
        )}
      </div>
    </div>
  );
}
