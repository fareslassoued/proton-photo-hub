import { randomUUID } from "node:crypto";
import type { SessionStore, StoredSession } from "./keyring.js";
import type { ProtonAuthClient } from "./protonAuth.js";
import {
  APP_VERSION_HEADER,
  type AuthLoginResult,
  type AuthStatus,
  type ConnectorAdapter,
  type OriginalStreamPayload,
  type ThumbnailPayload,
  type TimelineMediaRecord,
  type TimelinePage,
} from "./types.js";

/** Matches ``PhotoTag`` enum values in ``@protontech/drive-sdk@0.25.0``. */
const PHOTO_TAG_VIDEOS = 2;
const PHOTO_TAG_NAMES: Record<number, string> = {
  0: "favorites",
  1: "screenshots",
  2: "videos",
  3: "live_photos",
  4: "motion_photos",
  5: "selfies",
  6: "portraits",
  7: "bursts",
  8: "panoramas",
  9: "raw",
};
/** Matches ``ThumbnailType.Type1`` and ``ThumbnailType.Type2`` in ``@protontech/drive-sdk@0.25.0``. */
const THUMBNAIL_TYPE_1 = 1;
const THUMBNAIL_TYPE_2 = 2;

export class ConnectorHttpError extends Error {
  readonly statusCode: number;
  readonly code: string;

  constructor(statusCode: number, message: string, code: string) {
    super(message);
    this.name = "ConnectorHttpError";
    this.statusCode = statusCode;
    this.code = code;
  }
}

const MAX_TIMELINE_SNAPSHOTS = 4;
const SNAPSHOT_TTL_MS = 30 * 60 * 1000;

export type NodeRef = string | { uid: string };

export interface SdkTimelineItem {
  nodeUid: string;
  captureTime: Date;
  tags: number[];
}

export type SdkNodeName = string | { ok: true; value: string } | { ok: false; error: unknown };

export interface SdkNodeSummary {
  uid: string;
  name: SdkNodeName;
  mediaType?: string;
  totalStorageSize?: number;
  photo?: {
    tags?: number[];
  };
  activeRevision?: {
    claimedSize?: number;
    claimedAdditionalMetadata?: Record<string, unknown>;
  };
}

export interface SdkThumbnailResult {
  nodeUid: string;
  ok: boolean;
  thumbnail?: Uint8Array;
  error?: string;
}

export interface SdkDownloadController {
  pause(): void;
  resume(): void;
  completion(): Promise<void>;
  isDownloadCompleteWithSignatureIssues(): boolean;
}

export interface SdkFileDownloader {
  getClaimedSizeInBytes(): number | undefined;
  downloadToStream(writable: WritableStream<Uint8Array>): SdkDownloadController;
}

/**
 * Narrow read-only subset of ``ProtonDrivePhotosClient`` from
 * ``@protontech/drive-sdk@0.25.0``. Excludes all mutating operations.
 */
export interface ReadOnlyPhotosSdk {
  iterateTimeline(signal?: AbortSignal): AsyncGenerator<SdkTimelineItem>;
  iterateNodes(nodeUids: NodeRef[], signal?: AbortSignal): AsyncGenerator<SdkNodeSummary>;
  iterateThumbnails(
    nodeUids: NodeRef[],
    thumbnailType?: number,
    signal?: AbortSignal
  ): AsyncGenerator<SdkThumbnailResult>;
  getFileDownloader(nodeUid: NodeRef, signal?: AbortSignal): Promise<SdkFileDownloader>;
}

export function buildProtonHeaders(extra: Record<string, string> = {}): Record<string, string> {
  return {
    ...extra,
    "x-pm-appversion": APP_VERSION_HEADER,
  };
}

export function detectThumbnailContentType(bytes: Uint8Array): string {
  if (
    bytes.byteLength >= 12 &&
    bytes[0] === 0x52 && // R
    bytes[1] === 0x49 && // I
    bytes[2] === 0x46 && // F
    bytes[3] === 0x46 && // F
    bytes[8] === 0x57 && // W
    bytes[9] === 0x45 && // E
    bytes[10] === 0x42 && // B
    bytes[11] === 0x50 // P
  ) {
    return "image/webp";
  }
  if (bytes.byteLength >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
    return "image/jpeg";
  }
  if (
    bytes.byteLength >= 8 &&
    bytes[0] === 0x89 &&
    bytes[1] === 0x50 &&
    bytes[2] === 0x4e &&
    bytes[3] === 0x47
  ) {
    return "image/png";
  }
  return "image/webp";
}

function unwrapNodeName(name: SdkNodeName | undefined, fallback: string): string {
  if (typeof name === "string") return name;
  if (name && typeof name === "object" && "ok" in name && name.ok && typeof name.value === "string") {
    return name.value;
  }
  return fallback;
}

function asRecord(value: unknown): Record<string, unknown> | undefined {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

function positiveFinite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

function finiteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function trimmedString(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const cleaned = value.trim();
  return cleaned.length > 0 ? cleaned : null;
}

export function extractAdditionalMetadata(meta: Record<string, unknown> | undefined): {
  width: number | null;
  height: number | null;
  duration_seconds: number | null;
  camera_model: string | null;
  latitude: number | null;
  longitude: number | null;
} {
  const media = asRecord(meta?.Media);
  const camera = asRecord(meta?.Camera);
  const location = asRecord(meta?.Location);
  return {
    width: positiveFinite(media?.Width),
    height: positiveFinite(media?.Height),
    duration_seconds: positiveFinite(media?.Duration),
    camera_model: trimmedString(camera?.Device) ?? trimmedString(camera?.Model),
    latitude: finiteNumber(location?.Latitude),
    longitude: finiteNumber(location?.Longitude),
  };
}

function mapPhotoTags(rawTags: number[]): string[] {
  const names = new Set<string>();
  for (const tag of rawTags) {
    const mapped = PHOTO_TAG_NAMES[tag];
    if (mapped) names.add(mapped);
  }
  return [...names].sort();
}

interface TimelineSnapshot {
  items: SdkTimelineItem[];
  createdAt: number;
}

interface ParsedCursor {
  snapshotId: string;
  captureMs: number;
  nodeUid: string;
}

function compareTimelineDesc(a: SdkTimelineItem, b: SdkTimelineItem): number {
  const timeDiff = b.captureTime.getTime() - a.captureTime.getTime();
  if (timeDiff !== 0) return timeDiff;
  return a.nodeUid.localeCompare(b.nodeUid);
}

function formatCursor(snapshotId: string, item: SdkTimelineItem): string {
  return `v1|${snapshotId}|${item.captureTime.toISOString()}|${item.nodeUid}`;
}

function parseCursor(cursor: string | null): ParsedCursor | null {
  if (!cursor) return null;
  const parts = cursor.split("|");
  if (parts.length < 4 || parts[0] !== "v1") return null;
  const snapshotId = parts[1]!;
  const iso = parts[2]!;
  const nodeUid = parts.slice(3).join("|");
  const captureMs = Date.parse(iso);
  if (!snapshotId || !Number.isFinite(captureMs) || !nodeUid) return null;
  return { snapshotId, captureMs, nodeUid };
}

function isAfterCursor(item: SdkTimelineItem, cursor: ParsedCursor): boolean {
  const itemMs = item.captureTime.getTime();
  if (itemMs < cursor.captureMs) return true;
  if (itemMs > cursor.captureMs) return false;
  return item.nodeUid.localeCompare(cursor.nodeUid) > 0;
}

export interface ProtonAdapterOptions {
  sdk?: ReadOnlyPhotosSdk | null;
  sdkFactory?: (session: StoredSession) => Promise<ReadOnlyPhotosSdk>;
  sessionStore: SessionStore;
  authClient?: ProtonAuthClient;
  loginUrlProvider?: () => Promise<string>;
}

export class ProtonAdapter implements ConnectorAdapter {
  private sdk: ReadOnlyPhotosSdk | null;
  private readonly sdkFactory?: (session: StoredSession) => Promise<ReadOnlyPhotosSdk>;
  private readonly sessionStore: SessionStore;
  private readonly authClient?: ProtonAuthClient;
  private readonly loginUrlProvider: () => Promise<string>;
  private readonly snapshots = new Map<string, TimelineSnapshot>();

  constructor({
    sdk = null,
    sdkFactory,
    sessionStore,
    authClient,
    loginUrlProvider,
  }: ProtonAdapterOptions) {
    this.sdk = sdk;
    this.sdkFactory = sdkFactory;
    this.sessionStore = sessionStore;
    this.authClient = authClient;
    this.loginUrlProvider =
      loginUrlProvider ?? (async () => "https://account.proton.me/login");
  }

  private pruneSnapshots(): void {
    const now = Date.now();
    for (const [key, snap] of this.snapshots.entries()) {
      if (now - snap.createdAt > SNAPSHOT_TTL_MS) {
        this.snapshots.delete(key);
      }
    }
    while (this.snapshots.size >= MAX_TIMELINE_SNAPSHOTS) {
      const oldestKey = this.snapshots.keys().next().value;
      if (!oldestKey) break;
      this.snapshots.delete(oldestKey);
    }
  }

  async getAuthStatus(): Promise<AuthStatus> {
    const session = await this.sessionStore.loadSession();
    const availability = this.sessionStore.checkAvailability?.();
    return {
      authenticated: session !== null,
      account_email: session?.email ?? null,
      mode: this.sessionStore.getMode?.() ?? "keyring",
      last_login_error: this.authClient?.getLastError?.() ?? null,
      ...(availability
        ? {
            keyring_available: availability.available,
            keyring_hint: availability.hint,
          }
        : {}),
    };
  }

  async startLogin(): Promise<AuthLoginResult> {
    const session = await this.sessionStore.loadSession();
    if (session !== null) {
      if (this.sdk === null && this.sdkFactory) {
        this.sdk = await this.sdkFactory(session);
      }
      return {
        status: "authenticated",
        login_url: null,
        message: "Authenticated session loaded from OS keyring.",
      };
    }
    if (this.authClient) {
      return this.authClient.startBrowserLogin();
    }
    const loginUrl = await this.loginUrlProvider();
    return {
      status: "browser_login_required",
      login_url: loginUrl,
      message: "Complete browser/2FA sign-in to store session credentials in OS keyring.",
    };
  }

  async completeLogin(payload: Record<string, unknown>): Promise<AuthStatus> {
    if (!this.authClient) {
      throw new Error("Interactive Proton login client is not configured.");
    }
    const status = await this.authClient.completeSession(payload);
    const session = await this.sessionStore.loadSession();
    if (session && this.sdkFactory) {
      this.sdk = await this.sdkFactory(session);
    }
    return status;
  }

  resetSdk(): void {
    this.sdk = null;
    this.snapshots.clear();
  }

  dispose(): void {
    this.authClient?.dispose();
    this.snapshots.clear();
  }

  private async requireSdk(): Promise<ReadOnlyPhotosSdk> {
    if (this.sdk !== null) return this.sdk;
    const session = await this.sessionStore.loadSession();
    if (session !== null && this.sdkFactory) {
      this.sdk = await this.sdkFactory(session);
      return this.sdk;
    }
    throw new ConnectorHttpError(
      401,
      "Proton Drive session is not signed in. Click 'Sign in with Proton' in Settings first.",
      "proton_auth_required"
    );
  }

  private async fetchSortedTimeline(sdk: ReadOnlyPhotosSdk): Promise<SdkTimelineItem[]> {
    const allItems: SdkTimelineItem[] = [];
    for await (const item of sdk.iterateTimeline()) {
      allItems.push(item);
    }
    allItems.sort(compareTimelineDesc);
    return allItems;
  }

  async syncTimeline(cursor: string | null, limit: number): Promise<TimelinePage> {
    const sdk = await this.requireSdk();
    const parsed = parseCursor(cursor);

    let snapshotId: string;
    let allItems: SdkTimelineItem[];

    if (parsed !== null && this.snapshots.has(parsed.snapshotId)) {
      snapshotId = parsed.snapshotId;
      allItems = this.snapshots.get(snapshotId)!.items;
    } else {
      snapshotId = parsed?.snapshotId ?? randomUUID();
      allItems = await this.fetchSortedTimeline(sdk);
      this.pruneSnapshots();
      this.snapshots.set(snapshotId, { items: allItems, createdAt: Date.now() });
    }

    const remaining =
      parsed === null ? allItems : allItems.filter((item) => isAfterCursor(item, parsed));
    const slice = remaining.slice(0, limit);
    const hasMore = remaining.length > slice.length;

    const nodeMeta = new Map<string, SdkNodeSummary>();
    if (slice.length > 0) {
      for await (const node of sdk.iterateNodes(slice.map((item) => item.nodeUid))) {
        if (!("uid" in node) || !node.uid) continue;
        nodeMeta.set(node.uid, node);
      }
    }

    const items: TimelineMediaRecord[] = slice.map((entry) => {
      const node = nodeMeta.get(entry.nodeUid);
      const rawTags = [...entry.tags, ...(node?.photo?.tags ?? [])];
      const isVideo =
        rawTags.includes(PHOTO_TAG_VIDEOS) ||
        (node?.mediaType?.startsWith("video/") ?? false);
      const extra = extractAdditionalMetadata(node?.activeRevision?.claimedAdditionalMetadata);
      return {
        uid: entry.nodeUid,
        media_type: isVideo ? "video" : "photo",
        filename: unwrapNodeName(node?.name, entry.nodeUid),
        mime_type: node?.mediaType ?? null,
        size_bytes: node?.activeRevision?.claimedSize ?? null,
        width: extra.width,
        height: extra.height,
        duration_seconds: extra.duration_seconds,
        camera_model: extra.camera_model,
        latitude: extra.latitude,
        longitude: extra.longitude,
        tags: mapPhotoTags(rawTags),
        captured_at: entry.captureTime.toISOString(),
      };
    });

    let nextCursor: string | null = null;
    if (hasMore && slice.length > 0) {
      nextCursor = formatCursor(snapshotId, slice[slice.length - 1]!);
    } else {
      this.snapshots.delete(snapshotId);
    }

    return {
      items,
      next_cursor: nextCursor,
      has_more: hasMore,
      all_known_uids: hasMore ? null : allItems.map((entry) => entry.nodeUid),
    };
  }

  async getThumbnail(uid: string): Promise<ThumbnailPayload | null> {
    const sdk = await this.requireSdk();
    for (const [thumbnailType, variant] of [
      [THUMBNAIL_TYPE_2, "type2"],
      [THUMBNAIL_TYPE_1, "type1"],
    ] as const) {
      for await (const result of sdk.iterateThumbnails([uid], thumbnailType)) {
        if (result.ok && result.thumbnail && result.thumbnail.byteLength > 0) {
          return {
            bytes: result.thumbnail,
            content_type: detectThumbnailContentType(result.thumbnail),
            variant,
          };
        }
      }
    }
    return null;
  }

  async streamOriginal(uid: string): Promise<OriginalStreamPayload | null> {
    const sdk = await this.requireSdk();
    let filename = uid;
    let contentType = "application/octet-stream";
    let claimedRevisionSize: number | null = null;
    for await (const node of sdk.iterateNodes([uid])) {
      if (!("uid" in node) || !node.uid) continue;
      filename = unwrapNodeName(node.name, uid);
      if (node.mediaType) contentType = node.mediaType;
      if (typeof node.activeRevision?.claimedSize === "number") {
        claimedRevisionSize = node.activeRevision.claimedSize;
      }
    }

    const downloader = await sdk.getFileDownloader(uid);
    const downloaderClaimed = downloader.getClaimedSizeInBytes();
    // Never fall back to encrypted node.totalStorageSize; omit Content-Length if clear-text size is unknown.
    const sizeBytes =
      typeof downloaderClaimed === "number" ? downloaderClaimed : claimedRevisionSize;

    let controller: SdkDownloadController;
    let writableClosed = false;
    let completionSettled = false;
    let finished = false;
    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null;

    const failStream = (err: unknown) => {
      if (finished) return;
      finished = true;
      const error = err instanceof Error ? err : new Error(String(err));
      try {
        streamController?.error(error);
      } catch {
        // Already closed or errored.
      }
    };

    const maybeFinish = () => {
      if (finished || !writableClosed || !completionSettled) return;
      if (controller.isDownloadCompleteWithSignatureIssues()) {
        failStream(new Error(`Signature verification failed for media ${uid}`));
        return;
      }
      finished = true;
      try {
        streamController?.close();
      } catch {
        // Already closed or errored.
      }
    };

    const readable = new ReadableStream<Uint8Array>({
      start(ctrl) {
        streamController = ctrl;
        const writable = new WritableStream<Uint8Array>({
          write(chunk) {
            if (finished) return;
            ctrl.enqueue(chunk);
          },
          close() {
            writableClosed = true;
            maybeFinish();
          },
          abort(reason) {
            failStream(reason ?? new Error("Download stream aborted"));
          },
        });
        controller = downloader.downloadToStream(writable);
        controller.completion().then(
          () => {
            completionSettled = true;
            maybeFinish();
          },
          (err) => failStream(err)
        );
      },
      cancel() {
        finished = true;
        controller?.pause();
      },
    });

    return {
      stream: readable,
      content_type: contentType,
      filename,
      size_bytes: sizeBytes,
    };
  }
}
