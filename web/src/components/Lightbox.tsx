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

function buildDownloadUrl(originalUrl: string): string {
  try {
    if (typeof api.getOriginalDownloadUrl === "function") {
      const url = api.getOriginalDownloadUrl(originalUrl);
      if (typeof url === "string" && url) return url;
    }
  } catch {
    // Fall back to local query serialization.
  }
  const separator = originalUrl.includes("?") ? "&" : "?";
  return `${originalUrl}${separator}download=1`;
}

function buildCompatibleVideoUrl(originalUrl: string): string {
  try {
    if (typeof api.getCompatibleVideoUrl === "function") {
      const url = api.getCompatibleVideoUrl(originalUrl);
      if (typeof url === "string" && url) return url;
    }
  } catch {
    // Fall back to local query serialization.
  }
  const separator = originalUrl.includes("?") ? "&" : "?";
  return `${originalUrl}${separator}transcode=h264`;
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
  const [videoTranscodeFallback, setVideoTranscodeFallback] = useState(false);
  const [activeFaceId, setActiveFaceId] = useState<number | null>(null);
  const [tagName, setTagName] = useState("");
  const [selectedPersonId, setSelectedPersonId] = useState<string>("");
  const [facesVisible, setFacesVisible] = useState(false);
  const [similarOpen, setSimilarOpen] = useState(false);
  const [similarItems, setSimilarItems] = useState<api.SimilarMediaItem[]>([]);
  const [similarLoading, setSimilarLoading] = useState(false);
  const [similarError, setSimilarError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const touchStartRef = useRef<{ x: number; y: number; scrollTop: number } | null>(null);
  const prefetchCacheRef = useRef<Map<string, Promise<api.MediaDetail>>>(new Map());
  const similarRequestIdRef = useRef(0);

  useEffect(() => {
    const cache = prefetchCacheRef.current;
    return () => {
      cache.clear();
    };
  }, []);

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
    similarRequestIdRef.current += 1;
    setError(null);
    setDetail(null);
    setOriginalState("loading");
    setRetryNonce(0);
    setVideoTranscodeFallback(false);
    setActiveFaceId(null);
    setTagName("");
    setSelectedPersonId("");
    setCopiedOcr(false);
    setFacesVisible(false);
    setSimilarOpen(false);
    setSimilarItems([]);
    setSimilarLoading(false);
    setSimilarError(null);
    let request: Promise<api.MediaDetail>;
    const cached = prefetchCacheRef.current.get(mediaUid);
    if (cached) {
      prefetchCacheRef.current.delete(mediaUid);
      request = cached;
    } else {
      request = Promise.resolve().then(() => api.getMediaDetail(mediaUid));
    }
    request
      .then((data) => {
        if (active) setDetail(data);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load media");
      });
    return () => {
      active = false;
      similarRequestIdRef.current += 1;
    };
  }, [mediaUid]);

  useEffect(() => {
    if (!detail || detail.uid !== mediaUid || !hasNavigation) return;
    const neighborUids = [currentIndex - 1, currentIndex + 1]
      .filter((index) => index >= 0 && index < itemList.length)
      .map((index) => itemList[index]!.uid)
      .filter((uid) => uid && uid !== mediaUid);
    const keepSet = new Set(neighborUids);
    for (const cachedUid of Array.from(prefetchCacheRef.current.keys())) {
      if (!keepSet.has(cachedUid)) {
        prefetchCacheRef.current.delete(cachedUid);
      }
    }
    if (neighborUids.length === 0) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      for (const uid of neighborUids) {
        if (prefetchCacheRef.current.has(uid)) continue;
        try {
          const promise = Promise.resolve()
            .then(() => api.getMediaDetail(uid))
            .then((item) => {
              if (!cancelled && item?.thumbnail_url && typeof Image !== "undefined") {
                try {
                  const preload = new Image();
                  preload.src = item.thumbnail_url;
                } catch {
                  // Thumbnail preloading is best-effort only.
                }
              }
              return item;
            });
          promise.catch(() => {
            prefetchCacheRef.current.delete(uid);
          });
          prefetchCacheRef.current.set(uid, promise);
        } catch {
          // Prefetch failures never block navigation.
        }
      }
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [detail, hasNavigation, currentIndex, itemList, mediaUid]);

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
    if (event.touches.length !== 1) {
      touchStartRef.current = null;
      return;
    }
    const touch = event.touches[0];
    touchStartRef.current = touch
      ? { x: touch.clientX, y: touch.clientY, scrollTop: dialogRef.current?.scrollTop ?? 0 }
      : null;
  }

  function handleTouchEnd(event: ReactTouchEvent<HTMLDivElement>) {
    if (event.touches.length > 0) {
      touchStartRef.current = null;
      return;
    }
    const start = touchStartRef.current;
    touchStartRef.current = null;
    const touch = event.changedTouches[0];
    if (!start || !touch) return;
    const dx = touch.clientX - start.x;
    const dy = touch.clientY - start.y;
    const currentScrollTop = dialogRef.current?.scrollTop ?? 0;
    if (
      dy >= 90 &&
      Math.abs(dy) > Math.abs(dx) * 1.5 &&
      start.scrollTop <= 0 &&
      currentScrollTop <= 0
    ) {
      onClose();
    } else if (Math.abs(dx) >= 50 && Math.abs(dx) > Math.abs(dy)) {
      navigate(dx < 0 ? 1 : -1);
    }
  }

  function handleRetry() {
    setOriginalState("loading");
    setVideoTranscodeFallback(false);
    setRetryNonce((prev) => prev + 1);
  }

  const sizeLabel = formatBytes(detail?.size_bytes);
  const sizeSuffix = sizeLabel ? ` (${sizeLabel})` : "";
  const mediaBaseUrl = detail
    ? detail.media_type === "video" && videoTranscodeFallback
      ? buildCompatibleVideoUrl(detail.original_url)
      : detail.original_url
    : "";
  const originalSrc = mediaBaseUrl
    ? retryNonce === 0
      ? mediaBaseUrl
      : `${mediaBaseUrl}${mediaBaseUrl.includes("?") ? "&" : "?"}_r=${retryNonce}`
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

  async function handleFindSimilar() {
    if (!detail || similarLoading) return;
    const requestId = ++similarRequestIdRef.current;
    setSimilarOpen(true);
    setSimilarError(null);
    setSimilarLoading(true);
    try {
      if (typeof api.findSimilarMedia !== "function") {
        throw new Error("Find similar is unavailable");
      }
      const res = await api.findSimilarMedia(detail.uid);
      if (requestId !== similarRequestIdRef.current) return;
      setSimilarItems(Array.isArray(res?.items) ? res.items : []);
    } catch (err) {
      if (requestId !== similarRequestIdRef.current) return;
      setSimilarItems([]);
      setSimilarError(err instanceof Error ? err.message : "Failed to load similar photos");
    } finally {
      if (requestId === similarRequestIdRef.current) {
        setSimilarLoading(false);
      }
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
      <div ref={dialogRef} className="lightbox-dialog" onClick={(e) => e.stopPropagation()}>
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
          <div className="row lightbox-actions">
            {detail && detail.faces.length > 0 && (
              <button
                type="button"
                className="secondary"
                onClick={() =>
                  setFacesVisible((prev) => {
                    if (prev) setActiveFaceId(null);
                    return !prev;
                  })
                }
              >
                {facesVisible ? "Hide faces" : "Show faces"}
              </button>
            )}
            {detail && (
              <button
                type="button"
                className="secondary"
                disabled={similarLoading}
                onClick={() => void handleFindSimilar()}
              >
                {similarLoading ? "Finding similar..." : "Find similar"}
              </button>
            )}
            {detail && (
              <a
                className="button-link secondary"
                href={buildDownloadUrl(detail.original_url)}
                download={detail.filename}
              >
                Download
              </a>
            )}
            <button type="button" className="secondary" onClick={onClose}>
              Close
            </button>
          </div>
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
                  {videoTranscodeFallback
                    ? "Transcoding video for browser playback..."
                    : detail.original_cached
                      ? `Loading cached video${sizeSuffix}...`
                      : `Streaming & decrypting video from Proton Drive${sizeSuffix}...`}
                </span>
              </div>
            ) : originalState === "buffering" ? (
              <div className="lightbox-status" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>
                  {videoTranscodeFallback
                    ? "Buffering transcoded video..."
                    : "Buffering video from Proton Drive..."}
                </span>
              </div>
            ) : originalState === "ready" ? (
              <div className="lightbox-status lightbox-status-ok" role="status">
                <span>
                  {videoTranscodeFallback
                    ? "Video ready · H.264 compatible stream"
                    : `Video ready${sizeSuffix}`}
                </span>
              </div>
            ) : (
              <div className="lightbox-status lightbox-status-error" role="alert">
                <span>
                  {videoTranscodeFallback
                    ? "Could not play video in this browser — try Download."
                    : "Could not stream video from Proton Drive."}
                </span>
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
                  key={`${retryNonce}-${videoTranscodeFallback ? "h264" : "orig"}`}
                  src={originalSrc}
                  poster={detail.thumbnail_url}
                  controls
                  playsInline
                  onLoadStart={() => setOriginalState("loading")}
                  onWaiting={() => setOriginalState("buffering")}
                  onCanPlay={() => setOriginalState("ready")}
                  onLoadedData={() => setOriginalState("ready")}
                  onError={(event) => {
                    const errCode = event.currentTarget.error?.code;
                    if (
                      !videoTranscodeFallback &&
                      (errCode === undefined || errCode === 3 || errCode === 4)
                    ) {
                      setVideoTranscodeFallback(true);
                      setOriginalState("loading");
                      return;
                    }
                    setOriginalState("error");
                  }}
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
                facesVisible &&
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

            {detail.media_type === "video" && detail.faces.length > 0 && facesVisible && (
              <div className="row video-face-chips" role="group" aria-label="Detected faces">
                {detail.faces.map((face) => (
                  <button
                    key={face.id}
                    type="button"
                    className="chip face-chip"
                    aria-label={face.person_name ? `Tag face ${face.person_name}` : "Tag face"}
                    onClick={() => {
                      setActiveFaceId(face.id);
                      setTagName(face.person_name ?? "");
                      setSelectedPersonId("");
                    }}
                  >
                    {face.person_name ?? "Unnamed face"}
                  </button>
                ))}
              </div>
            )}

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
              {detail.place_label && (
                <span className="hint-chip place-badge">Place: {detail.place_label}</span>
              )}
              <span>Faces: {detail.faces.length}</span>
              {(detail.proton_tags ?? []).map((tag) => (
                <span key={tag} className="hint-chip">
                  {tag}
                </span>
              ))}
            </div>

            {similarOpen && (
              <div className="panel similar-strip" role="region" aria-label="Similar media">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <strong>Find similar</strong>
                  <button
                    type="button"
                    className="secondary"
                    aria-label="Close similar results"
                    onClick={() => setSimilarOpen(false)}
                  >
                    ×
                  </button>
                </div>
                {similarLoading && (
                  <div className="status-inline" role="status">
                    Finding similar items...
                  </div>
                )}
                {similarError && <p className="error">{similarError}</p>}
                {!similarLoading && !similarError && similarItems.length === 0 && (
                  <span className="muted">No similar items found.</span>
                )}
                {similarItems.length > 0 && (
                  <div className="similar-strip-items">
                    {similarItems.map((item) => (
                      <button
                        key={item.uid}
                        type="button"
                        className="similar-card"
                        onClick={() => onNavigate?.(item.uid)}
                      >
                        <img src={item.thumbnail_url} alt={item.filename} loading="lazy" />
                        <span className="similar-score">{Math.round(item.score * 100)}%</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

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
