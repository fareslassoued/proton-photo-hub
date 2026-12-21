import fs from "node:fs";
import module from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import type { StoredSession } from "./keyring.js";
import { buildProtonHeaders, type ReadOnlyPhotosSdk } from "./protonAdapter.js";

const DEFAULT_API_BASE_URL = "https://drive-api.proton.me";
const DEFAULT_DRIVE_HOST = "drive-api.proton.me";

let hooksRegistered = false;
let cryptoInitialized = false;

export interface ProtonSessionPayload {
  email: string;
  uid: string;
  accessToken: string;
  refreshToken: string;
  keyPassword?: string;
  apiBaseUrl?: string;
}

export function isProtonSessionPayload(value: unknown): value is ProtonSessionPayload {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  if ("password" in candidate) return false;
  return (
    typeof candidate.email === "string" &&
    candidate.email.length > 0 &&
    typeof candidate.uid === "string" &&
    candidate.uid.length > 0 &&
    typeof candidate.accessToken === "string" &&
    candidate.accessToken.length > 0 &&
    typeof candidate.refreshToken === "string" &&
    candidate.refreshToken.length > 0
  );
}

export function parseProtonSession(session: StoredSession): ProtonSessionPayload {
  const parsed: unknown = JSON.parse(session.sessionBlob);
  if (!isProtonSessionPayload(parsed)) {
    throw new Error("Stored Proton session payload is missing required token fields.");
  }
  return parsed;
}

/**
 * Registers Node 24 module hooks scoped strictly to ``@protontech/*`` packages so
 * extensionless JS imports in ``@protontech/drive-sdk@0.25.0`` and TS sources in
 * ``@protontech/crypto@2.2.0`` load cleanly without mutating node_modules.
 */
export function registerProtonSdkHooks(): void {
  if (hooksRegistered) return;
  hooksRegistered = true;

  module.registerHooks({
    resolve(specifier, context, nextResolve) {
      if (
        specifier === "openpgp/lightweight" &&
        context.parentURL?.includes("/node_modules/@protontech/")
      ) {
        return nextResolve("openpgp", context);
      }
      if (
        specifier === "core-js/stable" &&
        context.parentURL?.includes("/node_modules/@protontech/")
      ) {
        return nextResolve("core-js/stable/index.js", context);
      }
      if (
        specifier === "core-js/proposals/array-buffer-base64" &&
        context.parentURL?.includes("/node_modules/@protontech/")
      ) {
        return nextResolve("core-js/proposals/array-buffer-base64.js", context);
      }
      try {
        return nextResolve(specifier, context);
      } catch (err) {
        if (
          context.parentURL &&
          context.parentURL.includes("/node_modules/@protontech/") &&
          (specifier.startsWith("./") || specifier.startsWith("../"))
        ) {
          const parentDir = path.dirname(fileURLToPath(context.parentURL));
          const base = path.resolve(parentDir, specifier);
          for (const candidate of [
            `${base}.js`,
            `${base}.ts`,
            path.join(base, "index.js"),
            path.join(base, "index.ts"),
          ]) {
            if (fs.existsSync(candidate)) {
              return nextResolve(pathToFileURL(candidate).href, context);
            }
          }
        }
        throw err;
      }
    },
    load(url, context, nextLoad) {
      if (url.startsWith("file://") && url.includes("/node_modules/@protontech/")) {
        if (url.endsWith(".ts")) {
          const source = fs.readFileSync(fileURLToPath(url), "utf8");
          const transformed = module.stripTypeScriptTypes(source, {
            mode: "transform",
            sourceUrl: url,
          });
          return { format: "module", shortCircuit: true, source: transformed };
        }
        if (url.endsWith(".json")) {
          const source = fs.readFileSync(fileURLToPath(url), "utf8");
          return { format: "module", shortCircuit: true, source: `export default ${source};` };
        }
      }
      return nextLoad(url, context);
    },
  });
}

function combineSignals(timeoutMs: number, signal?: AbortSignal): AbortSignal {
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  if (!signal) return timeoutSignal;
  return AbortSignal.any([signal, timeoutSignal]);
}

function buildUrl(apiBaseUrl: string, rawUrl: string): string {
  if (/^https?:\/\//i.test(rawUrl)) return rawUrl;
  return `${apiBaseUrl.replace(/\/$/, "")}/${rawUrl.replace(/^\//, "")}`;
}

interface RawProtonKey {
  ID: string;
  PrivateKey: string;
  Token?: string;
  Signature?: string;
  Active?: number;
}

interface RawProtonAddress {
  ID: string;
  Email: string;
  Keys: RawProtonKey[];
}

export interface LivePhotosSdkOptions {
  fetchImpl?: typeof fetch;
  onSessionUpdated?: (updated: StoredSession) => Promise<void>;
}

interface SdkHttpRequest {
  url: string;
  method: string;
  headers: Headers;
  timeoutMs: number;
  signal?: AbortSignal;
  json?: object;
  body?: unknown;
}

export async function createLivePhotosSdk(
  session: StoredSession,
  opts: LivePhotosSdkOptions = {}
): Promise<ReadOnlyPhotosSdk> {
  const fetchImpl = opts.fetchImpl ?? globalThis.fetch;
  const payload = parseProtonSession(session);
  const apiBaseUrl = (payload.apiBaseUrl ?? DEFAULT_API_BASE_URL).replace(/\/$/, "");

  registerProtonSdkHooks();

  const cryptoPolyfillUrl = "@protontech/crypto/polyfill";
  await import(cryptoPolyfillUrl);

  const sdkIndexUrl = "@protontech/drive-sdk/dist/index.js";
  const photosClientUrl = "@protontech/drive-sdk/dist/protonDrivePhotosClient.js";
  const cryptoRootUrl = "@protontech/crypto";
  const cryptoConstantsUrl = "@protontech/crypto/constants";
  const cryptoApiUrl = "@protontech/crypto/proxy/endpoint/api.ts";

  const [sdkMod, photosMod, cryptoRootMod, cryptoConstMod, cryptoApiMod] = await Promise.all([
    import(sdkIndexUrl) as Promise<{
      MemoryCache: new () => unknown;
      OpenPGPCryptoWithCryptoProxy: new (cryptoProxy: unknown) => unknown;
    }>,
    import(photosClientUrl) as Promise<{
      ProtonDrivePhotosClient: new (params: Record<string, unknown>) => ReadOnlyPhotosSdk;
    }>,
    import(cryptoRootUrl) as Promise<{
      CryptoProxy: {
        setEndpoint(endpoint: unknown, onClear: (ep: { clearKeyStore(): void }) => void): void;
      };
    }>,
    import(cryptoConstantsUrl) as Promise<{
      VERIFICATION_STATUS: { SIGNED_AND_VALID: number };
    }>,
    import(cryptoApiUrl) as Promise<{
      Api: {
        init(options: Record<string, unknown>): void;
        new (): {
          clearKeyStore(): void;
          importPrivateKey(opts: { armoredKey: string; passphrase?: string }): Promise<unknown>;
          importPublicKey(opts: { armoredKey?: string; binaryKey?: Uint8Array }): Promise<unknown>;
          exportPublicKey(opts: { key: unknown; format: "binary" }): Promise<Uint8Array>;
          decryptMessage(opts: {
            armoredMessage: string;
            armoredSignature: string;
            decryptionKeys: unknown[];
            verificationKeys: unknown[];
          }): Promise<{ data: string | Uint8Array; verificationStatus: number }>;
        };
      };
    }>,
  ]);

  const cryptoEndpoint = new cryptoApiMod.Api();
  if (!cryptoInitialized) {
    cryptoApiMod.Api.init({});
    cryptoRootMod.CryptoProxy.setEndpoint(cryptoEndpoint, (ep) => ep.clearKeyStore());
    cryptoInitialized = true;
  }

  let currentAccessToken = payload.accessToken;
  let currentRefreshToken = payload.refreshToken;
  let refreshInFlight: Promise<boolean> | null = null;

  async function refreshTokens(): Promise<boolean> {
    if (refreshInFlight) return refreshInFlight;
    refreshInFlight = (async () => {
      try {
        const res = await fetchImpl(`${apiBaseUrl}/auth/v4/refresh`, {
          method: "POST",
          headers: buildProtonHeaders({
            "Content-Type": "application/json",
            "x-pm-uid": payload.uid,
            Authorization: `Bearer ${currentAccessToken}`,
          }),
          body: JSON.stringify({
            ResponseType: "token",
            GrantType: "refresh_token",
            RefreshToken: currentRefreshToken,
          }),
        });
        if (!res.ok) return false;
        const data = (await res.json()) as {
          AccessToken?: string;
          RefreshToken?: string;
        };
        if (!data.AccessToken) return false;
        currentAccessToken = data.AccessToken;
        if (data.RefreshToken) {
          currentRefreshToken = data.RefreshToken;
        }
        const updatedPayload: ProtonSessionPayload = {
          ...payload,
          accessToken: currentAccessToken,
          refreshToken: currentRefreshToken,
        };
        await opts.onSessionUpdated?.({
          email: payload.email,
          sessionBlob: JSON.stringify(updatedPayload),
        });
        return true;
      } catch {
        return false;
      } finally {
        refreshInFlight = null;
      }
    })();
    return refreshInFlight;
  }

  async function performFetch(request: SdkHttpRequest, isBlob: boolean): Promise<Response> {
    const execute = async (): Promise<Response> => {
      const headers = new Headers(request.headers);
      const baseHeaders = buildProtonHeaders({
        "x-pm-uid": payload.uid,
        Authorization: `Bearer ${currentAccessToken}`,
      });
      for (const [k, v] of Object.entries(baseHeaders)) {
        headers.set(k, v);
      }
      let body: BodyInit | undefined;
      if (!isBlob && request.json !== undefined) {
        if (!headers.has("content-type")) headers.set("content-type", "application/json");
        body = JSON.stringify(request.json);
      } else if (request.body !== undefined) {
        body = request.body as BodyInit;
      }
      return fetchImpl(buildUrl(apiBaseUrl, request.url), {
        method: request.method,
        headers,
        body,
        signal: combineSignals(request.timeoutMs || 30_000, request.signal),
      });
    };

    const response = await execute();
    if (response.status === 401 && (await refreshTokens())) {
      return execute();
    }
    return response;
  }

  const httpClient = {
    fetchJson: (request: SdkHttpRequest) => performFetch(request, false),
    fetchBlob: (request: SdkHttpRequest) => performFetch(request, true),
  };

  interface UnlockedAddress {
    email: string;
    addressId: string;
    primaryKeyIndex: number;
    keys: Array<{ id: string; key: unknown }>;
    publicKeys: unknown[];
  }

  let cachedAddresses: UnlockedAddress[] | null = null;

  async function loadAddresses(): Promise<UnlockedAddress[]> {
    if (cachedAddresses) return cachedAddresses;
    const keyPassword = payload.keyPassword ?? "";
    if (!keyPassword) {
      throw new Error("Proton user keyPassword is missing from stored session.");
    }

    // Step 1: Unlock user primary keys from /core/v4/users (needed to decrypt address key Tokens).
    const usersRes = await httpClient.fetchJson({
      url: `${apiBaseUrl}/core/v4/users`,
      method: "GET",
      headers: new Headers(),
      timeoutMs: 30_000,
    });
    if (!usersRes.ok) {
      throw new Error(`Failed to fetch Proton user keys (${usersRes.status}).`);
    }
    const usersData = (await usersRes.json()) as {
      User?: { Keys?: RawProtonKey[] };
    };
    const userPrivateKeys: unknown[] = [];
    const userPublicKeys: unknown[] = [];
    for (const userKey of usersData.User?.Keys ?? []) {
      const priv = await cryptoEndpoint.importPrivateKey({
        armoredKey: userKey.PrivateKey,
        passphrase: keyPassword,
      });
      const pubBin = await cryptoEndpoint.exportPublicKey({ key: priv, format: "binary" });
      const pub = await cryptoEndpoint.importPublicKey({ binaryKey: pubBin });
      userPrivateKeys.push(priv);
      userPublicKeys.push(pub);
    }
    if (userPrivateKeys.length === 0) {
      throw new Error("No unlocked Proton user primary keys found.");
    }

    // Step 2: Fetch addresses and decrypt each address key (via key.Token when present).
    const res = await httpClient.fetchJson({
      url: `${apiBaseUrl}/core/v4/addresses?Page=0&PageSize=50`,
      method: "GET",
      headers: new Headers(),
      timeoutMs: 30_000,
    });
    if (!res.ok) {
      throw new Error(`Failed to fetch Proton addresses (${res.status}).`);
    }
    const data = (await res.json()) as { Addresses?: RawProtonAddress[] };
    const loaded: UnlockedAddress[] = [];
    for (const addr of data.Addresses ?? []) {
      const unlockedKeys: Array<{ id: string; key: unknown }> = [];
      const unlockedPublicKeys: unknown[] = [];
      for (const rawKey of addr.Keys ?? []) {
        let passphrase = keyPassword;
        if (rawKey.Token) {
          const decrypted = await cryptoEndpoint.decryptMessage({
            armoredMessage: rawKey.Token,
            armoredSignature: rawKey.Signature ?? "",
            decryptionKeys: userPrivateKeys,
            verificationKeys: userPublicKeys,
          });
          if (decrypted.verificationStatus !== cryptoConstMod.VERIFICATION_STATUS.SIGNED_AND_VALID) {
            throw new Error(`Failed to verify signature for Proton address key ${rawKey.ID}.`);
          }
          passphrase = String(decrypted.data);
        }
        const key = await cryptoEndpoint.importPrivateKey({
          armoredKey: rawKey.PrivateKey,
          passphrase,
        });
        const pubBin = await cryptoEndpoint.exportPublicKey({ key, format: "binary" });
        const pub = await cryptoEndpoint.importPublicKey({ binaryKey: pubBin });
        unlockedKeys.push({ id: rawKey.ID, key });
        unlockedPublicKeys.push(pub);
      }
      if (unlockedKeys.length > 0) {
        loaded.push({
          email: addr.Email,
          addressId: addr.ID,
          primaryKeyIndex: 0,
          keys: unlockedKeys,
          publicKeys: unlockedPublicKeys,
        });
      }
    }
    cachedAddresses = loaded;
    return loaded;
  }

  const account = {
    async getOwnPrimaryAddress() {
      const addresses = await loadAddresses();
      const match = addresses.find((a) => a.email === payload.email) ?? addresses[0];
      if (!match) throw new Error("No unlocked Proton Drive address found.");
      return {
        email: match.email,
        addressId: match.addressId,
        primaryKeyIndex: match.primaryKeyIndex,
        keys: match.keys,
      };
    },
    async getOwnAddresses() {
      const addresses = await loadAddresses();
      return addresses.map((match) => ({
        email: match.email,
        addressId: match.addressId,
        primaryKeyIndex: match.primaryKeyIndex,
        keys: match.keys,
      }));
    },
    async getOwnAddress(emailOrAddressId: string) {
      const addresses = await loadAddresses();
      const match = addresses.find(
        (a) => a.email === emailOrAddressId || a.addressId === emailOrAddressId
      );
      if (!match) throw new Error(`Proton address not found: ${emailOrAddressId}`);
      return {
        email: match.email,
        addressId: match.addressId,
        primaryKeyIndex: match.primaryKeyIndex,
        keys: match.keys,
      };
    },
    async hasProtonAccount(email: string) {
      const keys = await this.getPublicKeys(email);
      return keys.length > 0;
    },
    async getPublicKeys(email: string) {
      const addresses = await loadAddresses();
      const own = addresses.find((a) => a.email === email);
      if (own) return own.publicKeys;
      const qs = new URLSearchParams({ Email: email, InternalOnly: "1" }).toString();
      const res = await httpClient.fetchJson({
        url: `${apiBaseUrl}/core/v4/keys/all?${qs}`,
        method: "GET",
        headers: new Headers(),
        timeoutMs: 30_000,
      });
      if (!res.ok) return [];
      const data = (await res.json()) as {
        Address?: { Keys?: Array<{ PublicKey?: string }> };
      };
      const results: unknown[] = [];
      for (const k of data.Address?.Keys ?? []) {
        if (k.PublicKey) {
          results.push(await cryptoEndpoint.importPublicKey({ armoredKey: k.PublicKey }));
        }
      }
      return results;
    },
  };

  const srpReadOnlyStub = {
    getSrp: async () => {
      throw new Error("SRP login is not used in read-only connector mode.");
    },
    getSrpVerifier: async () => {
      throw new Error("SRP verifier is not used in read-only connector mode.");
    },
    computeKeyPassword: async () => {
      throw new Error("Key password derivation is not used in read-only connector mode.");
    },
    generateKeySalt: () => {
      throw new Error("Key salt generation is not used in read-only connector mode.");
    },
  };

  const client = new photosMod.ProtonDrivePhotosClient({
    httpClient,
    entitiesCache: new sdkMod.MemoryCache(),
    cryptoCache: new sdkMod.MemoryCache(),
    account,
    openPGPCryptoModule: new sdkMod.OpenPGPCryptoWithCryptoProxy(cryptoRootMod.CryptoProxy),
    srpModule: srpReadOnlyStub,
    config: {
      baseUrl: DEFAULT_DRIVE_HOST,
    },
  });

  // Expose ONLY the narrow read-only subset — never mutating operations.
  return {
    iterateTimeline: (signal?: AbortSignal) => client.iterateTimeline(signal),
    iterateNodes: (nodeUids, signal?: AbortSignal) => client.iterateNodes(nodeUids, signal),
    iterateThumbnails: (nodeUids, thumbnailType, signal?: AbortSignal) =>
      client.iterateThumbnails(nodeUids, thumbnailType, signal),
    getFileDownloader: (nodeUid, signal?: AbortSignal) => client.getFileDownloader(nodeUid, signal),
  };
}
