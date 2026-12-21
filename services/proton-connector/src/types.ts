export const APP_VERSION_HEADER = "external-drive-protonphotohub@0.1.0";

export type MediaType = "photo" | "video";
export type ThumbnailVariant = "type2" | "type1";

export interface AuthStatus {
  authenticated: boolean;
  account_email: string | null;
  mode: "keyring" | "encrypted_file";
  keyring_available?: boolean;
  keyring_hint?: string | null;
  last_login_error?: string | null;
}

export interface AuthLoginResult {
  status: "authenticated" | "browser_login_required";
  login_url: string | null;
  user_code?: string | null;
  message: string;
}

export interface TimelineMediaRecord {
  uid: string;
  media_type: MediaType;
  filename: string;
  mime_type: string | null;
  size_bytes: number | null;
  width: number | null;
  height: number | null;
  duration_seconds: number | null;
  camera_model: string | null;
  latitude: number | null;
  longitude: number | null;
  tags: string[];
  captured_at: string;
}

export interface TimelinePage {
  items: TimelineMediaRecord[];
  next_cursor: string | null;
  has_more: boolean;
  all_known_uids: string[] | null;
}

export interface ThumbnailPayload {
  bytes: Uint8Array;
  content_type: string;
  variant: ThumbnailVariant;
}

export interface OriginalStreamPayload {
  stream: ReadableStream<Uint8Array>;
  content_type: string;
  filename: string;
  size_bytes: number | null;
}

export interface ConnectorAdapter {
  getAuthStatus(): Promise<AuthStatus>;
  startLogin(): Promise<AuthLoginResult>;
  completeLogin?(payload: Record<string, unknown>): Promise<AuthStatus>;
  dispose?(): void;
  syncTimeline(cursor: string | null, limit: number): Promise<TimelinePage>;
  getThumbnail(uid: string): Promise<ThumbnailPayload | null>;
  streamOriginal(uid: string): Promise<OriginalStreamPayload | null>;
}
