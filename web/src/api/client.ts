export interface HealthResponse {
  status: string;
}

export interface AuthStatus {
  authenticated: boolean;
  account_email: string | null;
  mode: string;
  keyring_available?: boolean;
  keyring_hint?: string | null;
  last_login_error?: string | null;
}

export interface LoginResponse {
  status: string;
  login_url: string | null;
  user_code?: string | null;
  message: string;
}

export interface SyncStatus {
  source_key: string;
  cursor: string | null;
  last_sync_at: string | null;
  last_full_sync_at: string | null;
  last_error: string | null;
  is_running: boolean;
  interval_minutes: number;
  reconcile_interval_hours: number;
}

export interface CacheStats {
  total_bytes: number;
  max_bytes: number;
  item_count: number;
}

export interface OcrStatus {
  enabled: boolean;
  pending: number;
  done: number;
  skipped: number;
  failed: number;
  with_text: number;
  total_photos: number;
}

export interface OcrRunResponse {
  ocr: {
    processed: number;
    with_text: number;
    embedded: number;
    failed: number;
  };
  status: Omit<OcrStatus, "enabled">;
}

export interface SyncRunResponse {
  sync: {
    status: string;
    synced_count: number;
    deleted_count: number;
    error: string | null;
    mode: "incremental" | "full";
  };
  index: {
    indexed: number;
    skipped: number;
    failed: number;
    clustered: number;
  } | null;
  ocr?: {
    processed: number;
    with_text: number;
    embedded: number;
    failed: number;
  } | null;
  events_count: number | null;
}

export interface MediaItem {
  id: number;
  uid: string;
  media_type: "photo" | "video";
  filename: string;
  mime_type: string | null;
  size_bytes: number | null;
  width: number | null;
  height: number | null;
  duration_seconds?: number | null;
  camera_model?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  proton_tags?: string[];
  ocr_text?: string | null;
  ocr_status?: string;
  place_city?: string | null;
  place_region?: string | null;
  place_country?: string | null;
  place_label?: string | null;
  captured_at: string;
  thumbnail_url: string;
  original_url: string;
  thumbnail_variant: string | null;
  indexed_status: string;
  score?: number | null;
}

export interface FaceOverlay {
  id: number;
  bbox: { x: number; y: number; w: number; h: number };
  confidence: number;
  person_id: number | null;
  person_name: string | null;
  cluster_id: number | null;
  manual_lock: boolean;
  ignored: boolean;
  crop_url: string;
}

export interface MediaDetail extends MediaItem {
  faces: FaceOverlay[];
  original_cached?: boolean;
}

export interface SearchTagCount {
  tag: string;
  count: number;
}

export interface SearchPlaceCount {
  label: string;
  city?: string | null;
  country?: string | null;
  count: number;
}

export interface PlacesStatus {
  geotagged_total: number;
  resolved: number;
  pending: number;
  distinct_places: number;
}

export interface PlacesBackfillResponse {
  processed: number;
  updated: number;
  events_refreshed: boolean;
  status: PlacesStatus;
}

export interface YearCount {
  year: number;
  count: number;
}

export interface MemoriesResponse {
  month: number;
  day: number;
  items: MediaItem[];
  years: number[];
}

export interface SimilarMediaItem extends MediaItem {
  score: number;
}

export interface SimilarMediaResponse {
  source_uid: string;
  items: SimilarMediaItem[];
}

export interface ClusterFace {
  id: number;
  media_id: number;
  media_uid: string;
  filename: string;
  captured_at: string;
  bbox: { x: number; y: number; w: number; h: number };
  confidence: number;
  crop_url: string;
  thumbnail_url: string;
}

export interface ClusterFacesResponse {
  cluster_id: number;
  total: number;
  limit: number;
  offset: number;
  faces: ClusterFace[];
}

export interface RematchPeopleResponse {
  people_updated: number;
  matched_faces: number;
  new_clusters: number;
  remaining_unassigned: number;
}

export interface IndexCounts {
  photo: Record<string, number>;
  video: Record<string, number>;
  videos_with_thumbnails_skipped: number;
  videos_pending_face_scan?: number;
}

export interface IndexStatusResponse {
  model_version: string;
  index_video_thumbnails: boolean;
  counts: IndexCounts;
  detect_video_faces?: boolean;
  index_batch_size?: number;
}

export interface IndexRunResponse {
  index: {
    indexed: number;
    skipped: number;
    failed: number;
    clustered: number;
  };
  counts: IndexCounts;
}

export interface ParsedQuery {
  raw_query: string;
  person_names: string[];
  date_from: string | null;
  date_to: string | null;
  semantic_text: string;
  day_of_month?: number | null;
  month_of_year?: number | null;
  weekdays?: number[];
  media_type?: string | null;
  filename_contains?: string | null;
  tags?: string[];
  camera_contains?: string | null;
  ocr_query?: string | null;
  has_text?: boolean;
  place_contains?: string | null;
}

export interface SearchResponse {
  results: MediaItem[];
  total: number;
  limit: number;
  offset: number;
  parsed: ParsedQuery;
}

export interface PersonAlias {
  id: number;
  alias: string;
}

export interface Person {
  id: number;
  name: string;
  media_count: number;
  representative_detection_id: number | null;
  crop_url: string | null;
  aliases?: PersonAlias[];
  prototype_count?: number;
}

export interface UnnamedCluster {
  id: number;
  detection_count: number;
  representative_detection_id: number | null;
  sample_detection_ids: number[];
  sample_crop_urls: string[];
  ignored: boolean;
}

export interface PeopleResponse {
  people: Person[];
  unnamed_clusters: UnnamedCluster[];
}

export interface Collection {
  id: number;
  name: string;
  kind: "manual" | "smart";
  smart_query: string | null;
  created_at: string;
  updated_at: string;
}

export interface HubEvent {
  id: number;
  event_key: string;
  title: string;
  generated_title: string;
  custom_title: string | null;
  start_at: string;
  end_at: string;
  item_count: number;
  cover_media_id: number | null;
  cover_thumbnail_url: string | null;
}

export interface EventsPageResponse {
  events: HubEvent[];
  total: number;
  limit: number;
  offset: number;
  years: number[];
}

export interface PairingSession {
  authenticated: boolean;
  mode: "loopback" | "paired" | "unauthenticated";
  device: PairedDevice | null;
}

export interface PairingPinResponse {
  pin: string;
  expires_at: string;
  pair_url?: string;
  qr_payload: {
    hub_url: string;
    pin: string;
    expires_at: string;
  };
}

export interface PairedDevice {
  id: number;
  name: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  active: boolean;
}

const API_BASE = "/api/v1";

type AuthRequiredListener = () => void;
const authRequiredListeners = new Set<AuthRequiredListener>();

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function onAuthRequired(listener: AuthRequiredListener): () => void {
  authRequiredListeners.add(listener);
  return () => {
    authRequiredListeners.delete(listener);
  };
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  options?: { skipAuthEvent?: boolean }
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    const text = await response.text();
    let message = `${response.status} ${response.statusText}: ${text}`;
    try {
      const parsed = JSON.parse(text) as { detail?: unknown; error?: unknown };
      if (typeof parsed.detail === "string") {
        message = parsed.detail;
      } else if (typeof parsed.error === "string") {
        message = parsed.error;
      }
    } catch {
      // Non-JSON body keeps fallback status + text message.
    }
    if (response.status === 401 && !options?.skipAuthEvent) {
      for (const listener of authRequiredListeners) {
        listener();
      }
    }
    throw new ApiError(message, response.status);
  }
  return response.json() as Promise<T>;
}

export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health");
}

export function getAuthStatus(): Promise<AuthStatus> {
  return requestJson<AuthStatus>("/auth/status");
}

export function startLogin(): Promise<LoginResponse> {
  return requestJson<LoginResponse>("/auth/login", { method: "POST" });
}

export function getSyncStatus(): Promise<SyncStatus> {
  return requestJson<SyncStatus>("/sync/status");
}

export function runSync(params?: { full?: boolean }): Promise<SyncRunResponse> {
  const suffix = params?.full ? "?full=true" : "";
  return requestJson<SyncRunResponse>(`/sync/run${suffix}`, { method: "POST" });
}

export function getCacheStats(): Promise<CacheStats> {
  return requestJson<CacheStats>("/cache/stats");
}

export function getOcrStatus(): Promise<OcrStatus> {
  return requestJson<OcrStatus>("/ocr/status");
}

export function runOcr(limit = 100): Promise<OcrRunResponse> {
  return requestJson<OcrRunResponse>(`/ocr/run?limit=${encodeURIComponent(String(limit))}`, {
    method: "POST",
  });
}

export async function listMedia(params?: {
  media_type?: string;
  limit?: number;
  offset?: number;
}): Promise<{ items: MediaItem[]; total: number; limit: number; offset: number }> {
  const qs = new URLSearchParams();
  if (params?.media_type) qs.set("media_type", params.media_type);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<{
    items: MediaItem[];
    total: number;
    limit: number;
    offset: number;
  }>(`/media${suffix}`);
}

export function getMediaDetail(uid: string): Promise<MediaDetail> {
  return requestJson<MediaDetail>(`/media/${encodeURIComponent(uid)}`);
}

export function getOriginalDownloadUrl(originalUrl: string): string {
  if (!originalUrl) return originalUrl;
  const hashIndex = originalUrl.indexOf("#");
  const hash = hashIndex >= 0 ? originalUrl.slice(hashIndex) : "";
  const withoutHash = hashIndex >= 0 ? originalUrl.slice(0, hashIndex) : originalUrl;
  const queryIndex = withoutHash.indexOf("?");
  const path = queryIndex >= 0 ? withoutHash.slice(0, queryIndex) : withoutHash;
  const query = queryIndex >= 0 ? withoutHash.slice(queryIndex + 1) : "";
  const params = new URLSearchParams(query);
  params.set("download", "1");
  return `${path}?${params.toString()}${hash}`;
}

export function getCompatibleVideoUrl(originalUrl: string): string {
  if (!originalUrl) return originalUrl;
  const hashIndex = originalUrl.indexOf("#");
  const hash = hashIndex >= 0 ? originalUrl.slice(hashIndex) : "";
  const withoutHash = hashIndex >= 0 ? originalUrl.slice(0, hashIndex) : originalUrl;
  const queryIndex = withoutHash.indexOf("?");
  const path = queryIndex >= 0 ? withoutHash.slice(0, queryIndex) : withoutHash;
  const query = queryIndex >= 0 ? withoutHash.slice(queryIndex + 1) : "";
  const params = new URLSearchParams(query);
  params.set("transcode", "h264");
  return `${path}?${params.toString()}${hash}`;
}

export function listMediaYears(mediaType?: string): Promise<{ years: YearCount[] }> {
  const qs = new URLSearchParams();
  if (mediaType) qs.set("media_type", mediaType);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<{ years: YearCount[] }>(`/media/years${suffix}`);
}

export function listMemories(params?: {
  month?: number;
  day?: number;
  window_days?: number;
  limit?: number;
}): Promise<MemoriesResponse> {
  const qs = new URLSearchParams();
  if (params?.month !== undefined) qs.set("month", String(params.month));
  if (params?.day !== undefined) qs.set("day", String(params.day));
  if (params?.window_days !== undefined) qs.set("window_days", String(params.window_days));
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<MemoriesResponse>(`/media/memories${suffix}`);
}

export function findSimilarMedia(
  uid: string,
  params?: { limit?: number; min_score?: number }
): Promise<SimilarMediaResponse> {
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.min_score !== undefined) qs.set("min_score", String(params.min_score));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<SimilarMediaResponse>(
    `/media/${encodeURIComponent(uid)}/similar${suffix}`
  );
}

export async function searchMedia(params: {
  q?: string;
  person_ids?: number[];
  tags?: string[];
  place?: string;
  date_from?: string;
  date_to?: string;
  media_type?: string;
  camera?: string;
  has_text?: boolean;
  ocr_query?: string;
  collection_id?: number;
  event_id?: number;
  limit?: number;
  offset?: number;
}): Promise<SearchResponse> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  for (const pid of params.person_ids ?? []) {
    qs.append("person_id", String(pid));
  }
  for (const tag of params.tags ?? []) {
    qs.append("tag", tag);
  }
  if (params.place) qs.set("place", params.place);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (params.media_type) qs.set("media_type", params.media_type);
  if (params.camera) qs.set("camera", params.camera);
  if (params.has_text) qs.set("has_text", "true");
  if (params.ocr_query) qs.set("ocr_query", params.ocr_query);
  if (params.collection_id !== undefined) qs.set("collection_id", String(params.collection_id));
  if (params.event_id !== undefined) qs.set("event_id", String(params.event_id));
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<SearchResponse>(`/search${suffix}`);
}

export function listPeople(includeIgnored = false): Promise<PeopleResponse> {
  const qs = includeIgnored ? "?include_ignored=true" : "";
  return requestJson<PeopleResponse>(`/people${qs}`);
}

export function rematchPeople(): Promise<RematchPeopleResponse> {
  return requestJson<RematchPeopleResponse>(`/people/rematch`, { method: "POST" });
}

export function listSearchTags(): Promise<{ tags: SearchTagCount[] }> {
  return requestJson<{ tags: SearchTagCount[] }>(`/search/tags`);
}

export function listSearchPlaces(): Promise<{ places: SearchPlaceCount[] }> {
  return requestJson<{ places: SearchPlaceCount[] }>(`/search/places`);
}

export function getPlacesStatus(): Promise<PlacesStatus> {
  return requestJson<PlacesStatus>(`/places/status`);
}

export function backfillPlaces(limit = 2000): Promise<PlacesBackfillResponse> {
  return requestJson<PlacesBackfillResponse>(
    `/places/backfill?limit=${encodeURIComponent(String(limit))}`,
    { method: "POST" }
  );
}

export function getIndexStatus(): Promise<IndexStatusResponse> {
  return requestJson<IndexStatusResponse>(`/index/status`);
}

export function runIndex(limit = 500): Promise<IndexRunResponse> {
  return requestJson<IndexRunResponse>(`/index/run?limit=${encodeURIComponent(String(limit))}`, {
    method: "POST",
  });
}

export function nameCluster(clusterId: number, name: string): Promise<Person> {
  return requestJson<Person>(`/clusters/${clusterId}/name`, {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export function mergeClusterIntoPerson(clusterId: number, personId: number): Promise<Person> {
  return requestJson<Person>(`/clusters/${clusterId}/merge-into-person`, {
    method: "POST",
    body: JSON.stringify({ person_id: personId }),
  });
}

export function ignoreCluster(clusterId: number): Promise<{ cluster_id: number; ignored: boolean }> {
  return requestJson(`/clusters/${clusterId}/ignore`, { method: "POST" });
}

export function mergePeople(sourcePersonId: number, targetPersonId: number): Promise<Person> {
  return requestJson<Person>(`/people/${sourcePersonId}/merge`, {
    method: "POST",
    body: JSON.stringify({ target_person_id: targetPersonId }),
  });
}

export function addPersonAlias(personId: number, alias: string): Promise<Person> {
  return requestJson<Person>(`/people/${personId}/aliases`, {
    method: "POST",
    body: JSON.stringify({ alias }),
  });
}

export function removePersonAlias(personId: number, aliasId: number): Promise<Person> {
  return requestJson<Person>(`/people/${personId}/aliases/${aliasId}`, {
    method: "DELETE",
  });
}

export function splitFaces(
  detectionIds: number[]
): Promise<{ cluster_id: number; detection_count: number }> {
  return requestJson(`/faces/split`, {
    method: "POST",
    body: JSON.stringify({ detection_ids: detectionIds }),
  });
}

export function listClusterFaces(
  clusterId: number,
  params?: { limit?: number; offset?: number }
): Promise<ClusterFacesResponse> {
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<ClusterFacesResponse>(
    `/clusters/${encodeURIComponent(String(clusterId))}/faces${suffix}`
  );
}

export function assignFaces(payload: {
  detection_ids: number[];
  person_id?: number;
  person_name?: string;
}): Promise<Person> {
  return requestJson<Person>(`/faces/assign`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function ignoreFaces(detectionIds: number[]): Promise<{ ignored_count: number }> {
  return requestJson<{ ignored_count: number }>(`/faces/ignore`, {
    method: "POST",
    body: JSON.stringify({ detection_ids: detectionIds }),
  });
}

export function tagFace(
  detectionId: number,
  payload: { person_id?: number; person_name?: string }
): Promise<Person> {
  return requestJson<Person>(`/faces/${detectionId}/tag`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listCollections(): Promise<{ collections: Collection[] }> {
  return requestJson(`/collections`);
}

export function createCollection(payload: {
  name: string;
  kind: "manual" | "smart";
  smart_query?: string | null;
}): Promise<Collection> {
  return requestJson<Collection>(`/collections`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateCollection(
  id: number,
  payload: { name?: string; smart_query?: string | null }
): Promise<Collection> {
  return requestJson<Collection>(`/collections/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteCollection(id: number): Promise<{ deleted: boolean; id: number }> {
  return requestJson(`/collections/${id}`, { method: "DELETE" });
}

export function listCollectionItems(id: number): Promise<{ items: MediaItem[] }> {
  return requestJson<{ items: MediaItem[] }>(`/collections/${id}/items`);
}

export function addCollectionItem(collectionId: number, mediaId: number): Promise<void> {
  return requestJson(`/collections/${collectionId}/items`, {
    method: "POST",
    body: JSON.stringify({ media_id: mediaId }),
  }).then(() => undefined);
}

export function removeCollectionItem(collectionId: number, mediaId: number): Promise<void> {
  return requestJson(`/collections/${collectionId}/items/${mediaId}`, {
    method: "DELETE",
  }).then(() => undefined);
}

export function listEvents(params?: {
  limit?: number;
  offset?: number;
  year?: number;
  q?: string;
}): Promise<EventsPageResponse> {
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  if (params?.year !== undefined) qs.set("year", String(params.year));
  if (params?.q) qs.set("q", params.q);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return requestJson<EventsPageResponse>(`/events${suffix}`);
}

export function refreshEvents(): Promise<{ events: HubEvent[] }> {
  return requestJson(`/events/refresh`, { method: "POST" });
}

export function renameEvent(eventId: number, title: string): Promise<HubEvent> {
  return requestJson<HubEvent>(`/events/${eventId}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function listEventItems(eventId: number): Promise<{ items: MediaItem[] }> {
  return requestJson<{ items: MediaItem[] }>(`/events/${eventId}/items`);
}

export function createPairingPin(hubUrl?: string): Promise<PairingPinResponse> {
  return requestJson<PairingPinResponse>(`/pairing/pins`, {
    method: "POST",
    body: JSON.stringify(hubUrl ? { hub_url: hubUrl } : {}),
  });
}

export function exchangePairingPin(
  pin: string,
  deviceName: string
): Promise<{ token: string; device: PairedDevice }> {
  return requestJson<{ token: string; device: PairedDevice }>(
    `/pairing/exchange`,
    {
      method: "POST",
      body: JSON.stringify({ pin, device_name: deviceName }),
    },
    { skipAuthEvent: true }
  );
}

export function getPairingSession(): Promise<PairingSession> {
  return requestJson<PairingSession>(`/pairing/session`, undefined, {
    skipAuthEvent: true,
  });
}

export function logoutPairing(): Promise<{ logged_out: boolean; revoked_device_id: number | null }> {
  return requestJson<{ logged_out: boolean; revoked_device_id: number | null }>(
    `/pairing/logout`,
    { method: "POST" },
    { skipAuthEvent: true }
  );
}

export function listPairedDevices(): Promise<{
  devices: PairedDevice[];
  public_url?: string | null;
}> {
  return requestJson(`/pairing/devices`);
}

export function revokePairedDevice(deviceId: number): Promise<{ revoked: boolean; id: number }> {
  return requestJson(`/pairing/devices/${deviceId}/revoke`, { method: "POST" });
}
