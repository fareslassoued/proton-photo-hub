import { execFile, spawnSync } from "node:child_process";
import { createCipheriv, createDecipheriv, randomBytes, scryptSync } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);
const KEYRING_SERVICE = "proton-photo-hub";
const KEYRING_ACCOUNT = "proton-drive-session";
const SESSION_FILE_AAD = Buffer.from("proton-photo-hub-session-v1", "utf8");
const GCM_NONCE_LENGTH = 12;
const GCM_TAG_LENGTH = 16;

export type SessionStorageMode = "keyring" | "encrypted_file";

export interface KeyringAvailability {
  available: boolean;
  hint: string | null;
}

export function checkKeyringAvailability(): KeyringAvailability {
  const binary = process.platform === "darwin" ? "security" : "secret-tool";
  const result = spawnSync("which", [binary], { stdio: "ignore" });
  if (result.status === 0) {
    return { available: true, hint: null };
  }
  if (process.platform === "darwin") {
    return {
      available: false,
      hint: "macOS Keychain CLI 'security' is not available on PATH.",
    };
  }
  return {
    available: false,
    hint:
      "OS keyring tool 'secret-tool' is not installed. On Linux/WSL2 install libsecret-tools and gnome-keyring (e.g. sudo apt install libsecret-tools gnome-keyring).",
  };
}

export interface StoredSession {
  email: string;
  sessionBlob: string;
}

export interface SessionStore {
  loadSession(): Promise<StoredSession | null>;
  saveSession(session: StoredSession): Promise<void>;
  clearSession(): Promise<void>;
  checkAvailability?(): KeyringAvailability;
  getMode?(): SessionStorageMode;
}

function isStoredSession(value: unknown): value is StoredSession {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as StoredSession).email === "string" &&
    typeof (value as StoredSession).sessionBlob === "string"
  );
}

/**
 * Base64-encode a session for safe single-token piping to macOS ``security -i`` stdin
 * without quotes, newlines, or exposing secret material in process argv.
 */
export function encodeSessionForKeychain(session: StoredSession): string {
  return Buffer.from(JSON.stringify(session), "utf8").toString("base64");
}

export function decodeStoredSession(raw: string): StoredSession | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (isStoredSession(parsed)) return parsed;
  } catch {
    // Fall through to base64 decoding.
  }
  try {
    const decoded = Buffer.from(trimmed, "base64").toString("utf8");
    const parsed: unknown = JSON.parse(decoded);
    if (isStoredSession(parsed)) return parsed;
  } catch {
    return null;
  }
  return null;
}

export class MemorySessionStore implements SessionStore {
  private session: StoredSession | null = null;

  async loadSession(): Promise<StoredSession | null> {
    return this.session;
  }

  async saveSession(session: StoredSession): Promise<void> {
    this.session = session;
  }

  async clearSession(): Promise<void> {
    this.session = null;
  }

  checkAvailability(): KeyringAvailability {
    return { available: true, hint: null };
  }

  getMode(): SessionStorageMode {
    return "keyring";
  }
}

/**
 * OS keyring-backed session store using ``libsecret`` (secret-tool) on Linux
 * and Keychain (security -i via stdin) on macOS. Never writes plaintext passwords
 * or passes session blobs on the command line.
 */
export class OsKeyringSessionStore implements SessionStore {
  async loadSession(): Promise<StoredSession | null> {
    try {
      let stdout = "";
      if (process.platform === "darwin") {
        ({ stdout } = await execFileAsync("security", [
          "find-generic-password",
          "-s",
          KEYRING_SERVICE,
          "-a",
          KEYRING_ACCOUNT,
          "-w",
        ]));
      } else {
        ({ stdout } = await execFileAsync("secret-tool", [
          "lookup",
          "service",
          KEYRING_SERVICE,
          "account",
          KEYRING_ACCOUNT,
        ]));
      }
      return decodeStoredSession(stdout);
    } catch {
      return null;
    }
  }

  async saveSession(session: StoredSession): Promise<void> {
    if (process.platform === "darwin") {
      const encoded = encodeSessionForKeychain(session);
      const command = `add-generic-password -U -s ${KEYRING_SERVICE} -a ${KEYRING_ACCOUNT} -w ${encoded}\n`;
      await new Promise<void>((resolve, reject) => {
        const child = execFile("security", ["-i"], (err) => {
          if (!err) {
            resolve();
            return;
          }
          if ((err as NodeJS.ErrnoException).code === "ENOENT") {
            reject(new Error("macOS Keychain CLI 'security' is not installed or not on PATH."));
            return;
          }
          reject(err);
        });
        child.stdin?.end(command, "utf8");
      });
      return;
    }
    const serialized = JSON.stringify(session);
    await new Promise<void>((resolve, reject) => {
      const child = execFile(
        "secret-tool",
        ["store", "--label=Proton Photo Hub", "service", KEYRING_SERVICE, "account", KEYRING_ACCOUNT],
        (err) => {
          if (!err) {
            resolve();
            return;
          }
          if ((err as NodeJS.ErrnoException).code === "ENOENT") {
            reject(
              new Error(
                "OS keyring tool 'secret-tool' is not installed. Install libsecret-tools and gnome-keyring (e.g. sudo apt install libsecret-tools gnome-keyring)."
              )
            );
            return;
          }
          reject(err);
        }
      );
      child.stdin?.end(serialized, "utf8");
    });
  }

  async clearSession(): Promise<void> {
    try {
      if (process.platform === "darwin") {
        await execFileAsync("security", [
          "delete-generic-password",
          "-s",
          KEYRING_SERVICE,
          "-a",
          KEYRING_ACCOUNT,
        ]);
      } else {
        await execFileAsync("secret-tool", [
          "clear",
          "service",
          KEYRING_SERVICE,
          "account",
          KEYRING_ACCOUNT,
        ]);
      }
    } catch {
      // Already absent
    }
  }

  checkAvailability(): KeyringAvailability {
    return checkKeyringAvailability();
  }

  getMode(): SessionStorageMode {
    return "keyring";
  }
}

function readMachineSalt(): string {
  const override = process.env.CONNECTOR_SESSION_KEY;
  if (override) return override;
  let machineId = "proton-photo-hub-local";
  try {
    machineId = fs.readFileSync("/etc/machine-id", "utf8").trim() || machineId;
  } catch {
    // Non-Linux or unavailable machine-id.
  }
  let username = "local";
  try {
    username = os.userInfo().username;
  } catch {
    // Keep fallback username.
  }
  return `${machineId}:${username}`;
}

/**
 * AES-256-GCM encrypted file fallback for headless Linux / WSL2 environments
 * where no unlocked Secret Service keyring collection is available.
 */
export class EncryptedFileSessionStore implements SessionStore {
  readonly dataDir: string;
  readonly sessionPath: string;
  readonly keyPath: string;

  constructor(dataDir?: string) {
    this.dataDir =
      dataDir ??
      process.env.CONNECTOR_DATA_DIR ??
      path.join(os.homedir(), ".local", "share", "proton-photo-hub");
    this.sessionPath = path.join(this.dataDir, "proton-session.enc");
    this.keyPath = path.join(this.dataDir, ".session.key");
  }

  private ensureDir(): void {
    fs.mkdirSync(this.dataDir, { recursive: true, mode: 0o700 });
  }

  private getOrCreateKey(): Buffer {
    this.ensureDir();
    let rawKey: Buffer;
    if (fs.existsSync(this.keyPath)) {
      rawKey = fs.readFileSync(this.keyPath);
    } else {
      rawKey = randomBytes(32);
      const tmpKey = `${this.keyPath}.tmp-${process.pid}`;
      fs.writeFileSync(tmpKey, rawKey, { mode: 0o600 });
      fs.chmodSync(tmpKey, 0o600);
      fs.renameSync(tmpKey, this.keyPath);
    }
    return scryptSync(rawKey, readMachineSalt(), 32);
  }

  async loadSession(): Promise<StoredSession | null> {
    if (!fs.existsSync(this.sessionPath) || !fs.existsSync(this.keyPath)) {
      return null;
    }
    try {
      const encoded = fs.readFileSync(this.sessionPath, "utf8").trim();
      const blob = Buffer.from(encoded, "base64");
      if (blob.length < GCM_NONCE_LENGTH + GCM_TAG_LENGTH) return null;
      const iv = blob.subarray(0, GCM_NONCE_LENGTH);
      const tag = blob.subarray(blob.length - GCM_TAG_LENGTH);
      const ciphertext = blob.subarray(GCM_NONCE_LENGTH, blob.length - GCM_TAG_LENGTH);
      const key = this.getOrCreateKey();
      const decipher = createDecipheriv("aes-256-gcm", key, iv);
      decipher.setAuthTag(tag);
      decipher.setAAD(SESSION_FILE_AAD);
      const plaintext = Buffer.concat([decipher.update(ciphertext), decipher.final()]).toString(
        "utf8"
      );
      return decodeStoredSession(plaintext);
    } catch {
      return null;
    }
  }

  async saveSession(session: StoredSession): Promise<void> {
    const key = this.getOrCreateKey();
    const iv = randomBytes(GCM_NONCE_LENGTH);
    const cipher = createCipheriv("aes-256-gcm", key, iv);
    cipher.setAAD(SESSION_FILE_AAD);
    const plaintext = Buffer.from(JSON.stringify(session), "utf8");
    const ciphertext = Buffer.concat([cipher.update(plaintext), cipher.final()]);
    const tag = cipher.getAuthTag();
    const encoded = Buffer.concat([iv, ciphertext, tag]).toString("base64");
    const tmpPath = `${this.sessionPath}.tmp-${process.pid}-${Date.now()}`;
    fs.writeFileSync(tmpPath, encoded, { encoding: "utf8", mode: 0o600 });
    fs.chmodSync(tmpPath, 0o600);
    fs.renameSync(tmpPath, this.sessionPath);
  }

  async clearSession(): Promise<void> {
    try {
      fs.unlinkSync(this.sessionPath);
    } catch {
      // Already absent.
    }
  }

  checkAvailability(): KeyringAvailability {
    return { available: true, hint: null };
  }

  getMode(): SessionStorageMode {
    return "encrypted_file";
  }
}

/**
 * Prefers OS keyring storage and transparently falls back to an AES-256-GCM
 * encrypted file store when the OS keyring is unavailable (e.g. headless WSL2).
 */
export class FallbackSessionStore implements SessionStore {
  private readonly primary: SessionStore;
  private readonly fallback: SessionStore;
  private activeMode: SessionStorageMode = "keyring";
  private warnedFallback = false;

  constructor(primary: SessionStore, fallback: SessionStore) {
    this.primary = primary;
    this.fallback = fallback;
  }

  async loadSession(): Promise<StoredSession | null> {
    const fromPrimary = await this.primary.loadSession();
    if (fromPrimary !== null) {
      this.activeMode = "keyring";
      return fromPrimary;
    }
    const fromFallback = await this.fallback.loadSession();
    if (fromFallback !== null) {
      this.activeMode = "encrypted_file";
      return fromFallback;
    }
    return null;
  }

  async saveSession(session: StoredSession): Promise<void> {
    try {
      await this.primary.saveSession(session);
      this.activeMode = "keyring";
      await this.fallback.clearSession();
      return;
    } catch (err) {
      if (!this.warnedFallback) {
        const msg = err instanceof Error ? err.message : String(err);
        console.warn(
          `[proton-connector] OS keyring unavailable (${msg}); storing Proton session in AES-256-GCM encrypted local file fallback.`
        );
        this.warnedFallback = true;
      }
      await this.fallback.saveSession(session);
      this.activeMode = "encrypted_file";
    }
  }

  async clearSession(): Promise<void> {
    await this.primary.clearSession();
    await this.fallback.clearSession();
    this.activeMode = "keyring";
  }

  checkAvailability(): KeyringAvailability {
    return { available: true, hint: null };
  }

  getMode(): SessionStorageMode {
    return this.activeMode;
  }
}
