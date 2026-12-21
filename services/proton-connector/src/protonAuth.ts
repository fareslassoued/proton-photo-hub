import { createDecipheriv, randomBytes } from "node:crypto";
import type { SessionStore, StoredSession } from "./keyring.js";
import { ConnectorHttpError, buildProtonHeaders } from "./protonAdapter.js";
import { isProtonSessionPayload, type ProtonSessionPayload } from "./sdkLoader.js";
import type { AuthLoginResult, AuthStatus } from "./types.js";

const DEFAULT_ACCOUNT_API_BASE = "https://drive-api.proton.me";
const DEFAULT_ACCOUNT_WEB_BASE = "https://account.proton.me";
const FORK_AUTH_CLIENT_ID = "external-drive";
const FORK_AAD = Buffer.from("fork", "utf8");
const GCM_NONCE_LENGTH = 12;
const GCM_TAG_LENGTH = 16;

export interface ProtonAuthClient {
  startBrowserLogin(): Promise<AuthLoginResult>;
  completeSession(payload: Record<string, unknown>): Promise<AuthStatus>;
  getLastError?(): string | null;
  dispose(): void;
}

export interface ProtonBrowserAuthClientOptions {
  sessionStore: SessionStore;
  apiBaseUrl?: string;
  webBaseUrl?: string;
  pollIntervalMs?: number;
  maxPollAttempts?: number;
  fetchImpl?: typeof fetch;
  onAuthenticated?: (session: StoredSession) => Promise<void> | void;
}

export function generateSignInUrl(
  userCode: string,
  webBaseUrl: string = DEFAULT_ACCOUNT_WEB_BASE,
  authClientId: string = FORK_AUTH_CLIENT_ID
): {
  encryptionKey: Buffer;
  signInUrl: string;
} {
  const base = webBaseUrl.replace(/\/$/, "");
  const encryptionKey = randomBytes(32);
  const base64EncodedKey = encryptionKey.toString("base64");
  const payload = `0:${userCode}:${base64EncodedKey}:${authClientId}`;
  const signInUrl = `${base}/desktop/login?app=drive&pv=3#payload=${encodeURIComponent(payload)}`;
  return { encryptionKey, signInUrl };
}

export function decryptForkKeyPassword(encodedPayload: string, encryptionKey: Buffer): string {
  const blob = Buffer.from(encodedPayload, "base64");
  if (blob.length < GCM_NONCE_LENGTH + GCM_TAG_LENGTH) {
    throw new Error("Invalid fork payload blob length");
  }
  const nonce = blob.subarray(0, GCM_NONCE_LENGTH);
  const tag = blob.subarray(blob.length - GCM_TAG_LENGTH);
  const ciphertext = blob.subarray(GCM_NONCE_LENGTH, blob.length - GCM_TAG_LENGTH);
  const decipher = createDecipheriv("aes-256-gcm", encryptionKey, nonce);
  decipher.setAuthTag(tag);
  decipher.setAAD(FORK_AAD);
  const decrypted = Buffer.concat([decipher.update(ciphertext), decipher.final()]).toString("utf8");
  const parsed = JSON.parse(decrypted) as { keyPassword?: unknown };
  if (typeof parsed.keyPassword !== "string") {
    throw new Error("Failed to deserialize keyPassword from fork payload");
  }
  return parsed.keyPassword;
}

export class ProtonBrowserAuthClient implements ProtonAuthClient {
  private readonly sessionStore: SessionStore;
  private readonly apiBaseUrl: string;
  private readonly webBaseUrl: string;
  private readonly pollIntervalMs: number;
  private readonly maxPollAttempts: number;
  private readonly fetchImpl: typeof fetch;
  private readonly onAuthenticated?: (session: StoredSession) => Promise<void> | void;
  private pollTimer: NodeJS.Timeout | null = null;
  private disposed = false;
  private lastError: string | null = null;

  constructor(opts: ProtonBrowserAuthClientOptions) {
    this.sessionStore = opts.sessionStore;
    this.apiBaseUrl = (opts.apiBaseUrl ?? DEFAULT_ACCOUNT_API_BASE).replace(/\/$/, "");
    this.webBaseUrl = (opts.webBaseUrl ?? DEFAULT_ACCOUNT_WEB_BASE).replace(/\/$/, "");
    this.pollIntervalMs = opts.pollIntervalMs ?? 3000;
    this.maxPollAttempts = opts.maxPollAttempts ?? 120;
    this.fetchImpl = opts.fetchImpl ?? globalThis.fetch;
    this.onAuthenticated = opts.onAuthenticated;
  }

  getLastError(): string | null {
    return this.lastError;
  }

  private recordError(message: string): void {
    this.lastError = message;
    console.error(`[proton-connector] auth error: ${message}`);
  }

  private clearPollTimer(): void {
    if (this.pollTimer !== null) {
      clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  }

  dispose(): void {
    this.disposed = true;
    this.clearPollTimer();
  }

  private async fetchAccountEmail(uid: string, accessToken: string): Promise<string | null> {
    try {
      const res = await this.fetchImpl(`${this.apiBaseUrl}/core/v4/users`, {
        method: "GET",
        headers: buildProtonHeaders({
          "x-pm-uid": uid,
          Authorization: `Bearer ${accessToken}`,
        }),
      });
      if (!res.ok) return null;
      const data = (await res.json()) as { User?: { Email?: string; Name?: string } };
      return data.User?.Email ?? data.User?.Name ?? null;
    } catch {
      return null;
    }
  }

  private async persistSession(payload: ProtonSessionPayload): Promise<AuthStatus> {
    const stored: StoredSession = {
      email: payload.email,
      sessionBlob: JSON.stringify(payload),
    };
    await this.sessionStore.saveSession(stored);
    this.lastError = null;
    await this.onAuthenticated?.(stored);
    return {
      authenticated: true,
      account_email: stored.email,
      mode: this.sessionStore.getMode?.() ?? "keyring",
      last_login_error: null,
    };
  }

  private schedulePoll(selector: string, encryptionKey: Buffer, attempt: number): void {
    if (this.disposed || attempt >= this.maxPollAttempts) return;
    this.pollTimer = setTimeout(() => {
      void this.pollForkOnce(selector, encryptionKey, attempt + 1);
    }, this.pollIntervalMs);
    this.pollTimer.unref?.();
  }

  private async pollForkOnce(
    selector: string,
    encryptionKey: Buffer,
    attempt: number
  ): Promise<void> {
    if (this.disposed) return;
    try {
      const res = await this.fetchImpl(
        `${this.apiBaseUrl}/auth/v4/sessions/forks/${encodeURIComponent(selector)}`,
        {
          method: "GET",
          headers: buildProtonHeaders(),
        }
      );
      if (res.status === 200) {
        const data = (await res.json()) as {
          UID?: string;
          AccessToken?: string;
          RefreshToken?: string;
          Payload?: string;
          Email?: string;
        };
        if (data.UID && data.AccessToken && data.RefreshToken) {
          let keyPassword: string | undefined;
          if (typeof data.Payload === "string" && data.Payload.length > 0) {
            keyPassword = decryptForkKeyPassword(data.Payload, encryptionKey);
          }
          const email =
            data.Email ??
            (await this.fetchAccountEmail(data.UID, data.AccessToken)) ??
            "proton-user@proton.me";
          await this.persistSession({
            email,
            uid: data.UID,
            accessToken: data.AccessToken,
            refreshToken: data.RefreshToken,
            keyPassword,
            apiBaseUrl: this.apiBaseUrl,
          });
          this.clearPollTimer();
          return;
        }
        this.recordError("Proton session fork completed without required session tokens.");
        this.clearPollTimer();
        return;
      }
      // Proton returns 422 while waiting for the user to finish browser/2FA sign-in.
      if (res.status === 422 || res.status === 202) {
        this.schedulePoll(selector, encryptionKey, attempt);
        return;
      }
      if (res.status === 404 || res.status === 410) {
        this.recordError("Proton sign-in session expired. Click 'Sign in with Proton' to retry.");
        this.clearPollTimer();
        return;
      }
      this.recordError(`Unexpected status HTTP ${res.status} while polling Proton sign-in.`);
      this.clearPollTimer();
      return;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.includes("secret-tool") || msg.includes("Keychain") || msg.includes("fork payload")) {
        this.recordError(msg);
        this.clearPollTimer();
        return;
      }
      // Transient network error; keep polling until maxPollAttempts.
      this.lastError = msg;
    }
    this.schedulePoll(selector, encryptionKey, attempt);
  }

  async startBrowserLogin(): Promise<AuthLoginResult> {
    this.clearPollTimer();
    this.lastError = null;
    let res: Response;
    try {
      res = await this.fetchImpl(`${this.apiBaseUrl}/auth/v4/sessions/forks`, {
        method: "GET",
        headers: buildProtonHeaders(),
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      throw new ConnectorHttpError(
        502,
        `Could not reach Proton account API (${message}).`,
        "proton_network_error"
      );
    }
    if (!res.ok) {
      const rawText = (await res.text().catch(() => "")).slice(0, 300);
      let detail = rawText.trim() || res.statusText || "upstream error";
      try {
        const parsed = JSON.parse(rawText) as {
          Error?: string;
          ErrorDescription?: string;
          Code?: number;
        };
        const parts = [
          parsed.Code !== undefined ? `code ${parsed.Code}` : "",
          parsed.Error ?? "",
          parsed.ErrorDescription ?? "",
        ].filter(Boolean);
        if (parts.length > 0) detail = parts.join(": ");
      } catch {
        // Keep truncated raw text when response isn't JSON.
      }
      detail = detail.replace(/(token|authorization|secret)\s*[:=]\s*[^\s,;"]+/gi, "$1=<REDACTED>");
      throw new ConnectorHttpError(
        502,
        `Proton browser sign-in fork failed (HTTP ${res.status}): ${detail}`,
        "proton_upstream_error"
      );
    }
    const data = (await res.json()) as { Selector?: string; UserCode?: string };
    if (!data.Selector || !data.UserCode) {
      throw new ConnectorHttpError(
        502,
        "Proton session fork response missing Selector or UserCode.",
        "proton_upstream_error"
      );
    }
    const { encryptionKey, signInUrl } = generateSignInUrl(data.UserCode, this.webBaseUrl);
    this.schedulePoll(data.Selector, encryptionKey, 0);
    return {
      status: "browser_login_required",
      login_url: signInUrl,
      user_code: data.UserCode,
      message: `Open the browser link to complete Proton sign-in and 2FA (code: ${data.UserCode}).`,
    };
  }

  async completeSession(payload: Record<string, unknown>): Promise<AuthStatus> {
    if ("password" in payload) {
      throw new Error("Plaintext passwords are never accepted. Provide session tokens only.");
    }
    if (!isProtonSessionPayload(payload)) {
      throw new Error(
        "Session payload requires non-empty email, uid, accessToken, and refreshToken."
      );
    }
    this.clearPollTimer();
    return this.persistSession(payload);
  }
}
