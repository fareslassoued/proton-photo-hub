import assert from "node:assert/strict";
import { createCipheriv, randomBytes } from "node:crypto";
import test from "node:test";
import {
  MemorySessionStore,
  decodeStoredSession,
  encodeSessionForKeychain,
} from "../src/keyring.js";
import {
  ProtonAdapter,
  buildProtonHeaders,
  detectThumbnailContentType,
  type ReadOnlyPhotosSdk,
  type SdkTimelineItem,
} from "../src/protonAdapter.js";
import { ProtonBrowserAuthClient, decryptForkKeyPassword } from "../src/protonAuth.js";
import { registerProtonSdkHooks } from "../src/sdkLoader.js";
import { APP_VERSION_HEADER } from "../src/types.js";

function makeSdkFake(options?: {
  type2Ok?: boolean;
  type2Empty?: boolean;
  type2Bytes?: Uint8Array;
  timelineItems?: SdkTimelineItem[];
  claimedSize?: number | undefined;
  revisionClaimedSize?: number | undefined;
  encryptedStorageSize?: number;
  signatureIssues?: boolean;
}): {
  sdk: ReadOnlyPhotosSdk;
  requestedThumbnailTypes: number[];
  getTimelineCalls: () => number;
  timeline: SdkTimelineItem[];
} {
  const requestedThumbnailTypes: number[] = [];
  let timelineCalls = 0;
  const timeline: SdkTimelineItem[] = options?.timelineItems ?? [
    { nodeUid: "p-1", captureTime: new Date("2024-06-01T10:00:00.000Z"), tags: [] },
    { nodeUid: "v-1", captureTime: new Date("2024-06-02T11:00:00.000Z"), tags: [2] },
    { nodeUid: "p-2", captureTime: new Date("2024-06-03T12:00:00.000Z"), tags: [5] },
  ];
  const nodes = new Map<
    string,
    {
      uid: string;
      name: string | { ok: true; value: string };
      mediaType: string;
      totalStorageSize: number;
      photo?: { tags?: number[] };
      activeRevision?: {
        claimedSize?: number;
        claimedAdditionalMetadata?: Record<string, unknown>;
      };
    }
  >([
    [
      "p-1",
      {
        uid: "p-1",
        name: { ok: true, value: "park.jpg" },
        mediaType: "image/jpeg",
        totalStorageSize: options?.encryptedStorageSize ?? 99999,
        photo: { tags: [0] },
        activeRevision:
          options && "revisionClaimedSize" in options
            ? { claimedSize: options.revisionClaimedSize }
            : {
                claimedSize: 2048,
                claimedAdditionalMetadata: {
                  Media: { Width: 4032, Height: 3024 },
                  Camera: { Device: "Pixel 9 Pro" },
                  Location: { Latitude: 48.1351, Longitude: 11.582 },
                },
              },
      },
    ],
    [
      "v-1",
      {
        uid: "v-1",
        name: "clip.mp4",
        mediaType: "video/mp4",
        totalStorageSize: 88888,
        activeRevision: {
          claimedSize: 9999,
          claimedAdditionalMetadata: { Media: { Width: 1920, Height: 1080, Duration: 12.5 } },
        },
      },
    ],
    [
      "p-2",
      {
        uid: "p-2",
        name: "selfie.png",
        mediaType: "image/png",
        totalStorageSize: 77777,
        photo: { tags: [5] },
        activeRevision: { claimedSize: 4096 },
      },
    ],
    [
      "p-new",
      {
        uid: "p-new",
        name: "newest.jpg",
        mediaType: "image/jpeg",
        totalStorageSize: 55555,
        activeRevision: { claimedSize: 1024 },
      },
    ],
  ]);

  const sdk: ReadOnlyPhotosSdk = {
    async *iterateTimeline() {
      timelineCalls += 1;
      for (const item of timeline) {
        yield item;
      }
    },
    async *iterateNodes(nodeUids) {
      for (const uid of nodeUids) {
        const key = typeof uid === "string" ? uid : uid.uid;
        const node = nodes.get(key);
        if (node) yield node;
      }
    },
    async *iterateThumbnails(nodeUids, thumbnailType = 1) {
      requestedThumbnailTypes.push(thumbnailType);
      for (const raw of nodeUids) {
        const uid = typeof raw === "string" ? raw : raw.uid;
        if (thumbnailType === 2 && options?.type2Ok === false) {
          yield { nodeUid: uid, ok: false, error: "missing hd preview" };
          continue;
        }
        if (thumbnailType === 2 && options?.type2Empty) {
          yield { nodeUid: uid, ok: true, thumbnail: new Uint8Array(0) };
          continue;
        }
        const bytes =
          thumbnailType === 2 && options?.type2Bytes
            ? options.type2Bytes
            : new Uint8Array([0x52, 0x49, 0x46, 0x46, 0, 0, 0, 0, 0x57, 0x45, 0x42, 0x50, thumbnailType]);
        yield {
          nodeUid: uid,
          ok: true,
          thumbnail: bytes,
        };
      }
    },
    async getFileDownloader(nodeUid) {
      const uid = typeof nodeUid === "string" ? nodeUid : nodeUid.uid;
      return {
        getClaimedSizeInBytes: () =>
          options && "claimedSize" in options
            ? options.claimedSize
            : nodes.get(uid)?.activeRevision?.claimedSize,
        downloadToStream(writable) {
          const completion = (async () => {
            const writer = writable.getWriter();
            await writer.write(new Uint8Array([10, 20, 30]));
            await writer.write(new Uint8Array([40, 50]));
            await writer.close();
          })();
          return {
            pause() {},
            resume() {},
            completion: () => completion,
            isDownloadCompleteWithSignatureIssues: () => Boolean(options?.signatureIssues),
          };
        },
      };
    },
  };

  return { sdk, requestedThumbnailTypes, getTimelineCalls: () => timelineCalls, timeline };
}

test("buildProtonHeaders includes required x-pm-appversion header", () => {
  const headers = buildProtonHeaders({ "X-Custom": "1" });
  assert.equal(headers["x-pm-appversion"], APP_VERSION_HEADER);
  assert.equal(headers["X-Custom"], "1");
});

test("ProtonAdapter uses stable keyset cursor, calls iterateTimeline once per snapshot, and handles mid-sync arrivals across restart", async () => {
  const { sdk, getTimelineCalls, timeline } = makeSdkFake();
  const store = new MemorySessionStore();
  const adapter = new ProtonAdapter({ sdk, sessionStore: store });

  const page1 = await adapter.syncTimeline(null, 2);
  assert.equal(getTimelineCalls(), 1);
  assert.equal(page1.items.length, 2);
  // Sorted captureTime DESC: p-2 (June 3), v-1 (June 2), p-1 (June 1)
  assert.equal(page1.items[0]?.uid, "p-2");
  assert.deepEqual(page1.items[0]?.tags, ["selfies"]);
  assert.equal(page1.items[1]?.uid, "v-1");
  assert.equal(page1.items[1]?.media_type, "video");
  assert.deepEqual(page1.items[1]?.tags, ["videos"]);
  assert.equal(page1.items[1]?.duration_seconds, 12.5);
  assert.equal(page1.items[1]?.width, 1920);
  assert.equal(page1.items[1]?.height, 1080);
  assert.equal(page1.has_more, true);
  assert.ok(page1.next_cursor?.startsWith("v1|"));
  assert.equal(page1.all_known_uids, null);

  // Page 2 reuses the snapshot without re-calling iterateTimeline
  const page2 = await adapter.syncTimeline(page1.next_cursor, 2);
  assert.equal(getTimelineCalls(), 1);
  assert.equal(page2.items.length, 1);
  assert.equal(page2.items[0]?.uid, "p-1");
  assert.equal(page2.items[0]?.filename, "park.jpg");
  assert.deepEqual(page2.items[0]?.tags, ["favorites"]);
  assert.equal(page2.items[0]?.width, 4032);
  assert.equal(page2.items[0]?.height, 3024);
  assert.equal(page2.items[0]?.camera_model, "Pixel 9 Pro");
  assert.equal(page2.items[0]?.latitude, 48.1351);
  assert.equal(page2.items[0]?.longitude, 11.582);
  assert.equal(page2.has_more, false);
  assert.equal(page2.next_cursor, null);
  assert.deepEqual(page2.all_known_uids, ["p-2", "v-1", "p-1"]);

  // Simulate mid-sync insertion of a newer photo AND sidecar restart (fresh adapter instance)
  timeline.push({
    nodeUid: "p-new",
    captureTime: new Date("2024-06-10T00:00:00.000Z"),
    tags: [],
  });
  const restarted = new ProtonAdapter({ sdk, sessionStore: store });
  const resumedPage2 = await restarted.syncTimeline(page1.next_cursor, 2);
  assert.equal(getTimelineCalls(), 2);
  assert.deepEqual(
    resumedPage2.items.map((item) => item.uid),
    ["p-1"]
  );
  assert.equal(resumedPage2.has_more, false);
});

test("ProtonAdapter detects WebP, JPEG, and PNG thumbnail MIME types and falls back to Type1", async () => {
  const jpegBytes = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00]);
  const pngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const webpBytes = new Uint8Array([0x52, 0x49, 0x46, 0x46, 0, 0, 0, 0, 0x57, 0x45, 0x42, 0x50]);

  assert.equal(detectThumbnailContentType(jpegBytes), "image/jpeg");
  assert.equal(detectThumbnailContentType(pngBytes), "image/png");
  assert.equal(detectThumbnailContentType(webpBytes), "image/webp");

  const hd = makeSdkFake({ type2Ok: true, type2Bytes: jpegBytes });
  const hdAdapter = new ProtonAdapter({ sdk: hd.sdk, sessionStore: new MemorySessionStore() });
  const hdThumb = await hdAdapter.getThumbnail("p-1");
  assert.equal(hdThumb?.variant, "type2");
  assert.equal(hdThumb?.content_type, "image/jpeg");
  assert.deepEqual(hd.requestedThumbnailTypes, [2]);

  const fallback = makeSdkFake({ type2Ok: false });
  const fbAdapter = new ProtonAdapter({ sdk: fallback.sdk, sessionStore: new MemorySessionStore() });
  const fbThumb = await fbAdapter.getThumbnail("p-1");
  assert.equal(fbThumb?.variant, "type1");
  assert.equal(fbThumb?.content_type, "image/webp");
  assert.deepEqual(fallback.requestedThumbnailTypes, [2, 1]);

  const empty = makeSdkFake({ type2Empty: true });
  const emptyAdapter = new ProtonAdapter({ sdk: empty.sdk, sessionStore: new MemorySessionStore() });
  const emptyThumb = await emptyAdapter.getThumbnail("p-1");
  assert.equal(emptyThumb?.variant, "type1");
  assert.deepEqual(empty.requestedThumbnailTypes, [2, 1]);
});

test("ProtonAdapter prefers claimedSize over encrypted totalStorageSize and rejects signature issues", async () => {
  const noClaimed = makeSdkFake({
    claimedSize: undefined,
    revisionClaimedSize: undefined,
    encryptedStorageSize: 99999,
  });
  const adapterUnknown = new ProtonAdapter({
    sdk: noClaimed.sdk,
    sessionStore: new MemorySessionStore(),
  });
  const origUnknown = await adapterUnknown.streamOriginal("p-1");
  assert.ok(origUnknown);
  assert.equal(origUnknown.size_bytes, null);

  const valid = makeSdkFake({ claimedSize: 2048, encryptedStorageSize: 99999 });
  const adapterValid = new ProtonAdapter({
    sdk: valid.sdk,
    sessionStore: new MemorySessionStore(),
  });
  const origValid = await adapterValid.streamOriginal("p-1");
  assert.ok(origValid);
  assert.equal(origValid.size_bytes, 2048);
  assert.equal(origValid.filename, "park.jpg");
  const reader = origValid.stream.getReader();
  const chunks: number[] = [];
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(...value);
  }
  assert.deepEqual(chunks, [10, 20, 30, 40, 50]);

  const tampered = makeSdkFake({ signatureIssues: true });
  const adapterTampered = new ProtonAdapter({
    sdk: tampered.sdk,
    sessionStore: new MemorySessionStore(),
  });
  const origTampered = await adapterTampered.streamOriginal("p-1");
  assert.ok(origTampered);
  const badReader = origTampered.stream.getReader();
  await assert.rejects(async () => {
    while (true) {
      const { done } = await badReader.read();
      if (done) break;
    }
  }, /Signature verification failed/);
});

test("ProtonBrowserAuthClient initiates desktop login fork URL, polls 422, decrypts AES-GCM payload, persists keyPassword, and rejects plaintext passwords", async () => {
  const store = new MemorySessionStore();
  let sdkInitialized = 0;
  let pollCount = 0;
  let capturedKey: Buffer | null = null;

  const fakeFetch: typeof fetch = async (input) => {
    const url = String(input);
    if (url.endsWith("/auth/v4/sessions/forks")) {
      return new Response(
        JSON.stringify({ Selector: "sel-123", UserCode: "ABCD-EFGH" }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    if (url.includes("/auth/v4/sessions/forks/sel-123")) {
      pollCount += 1;
      if (pollCount === 1) {
        return new Response(JSON.stringify({ Code: 422, Error: "Pending" }), { status: 422 });
      }
      assert.ok(capturedKey);
      const nonce = randomBytes(12);
      const cipher = createCipheriv("aes-256-gcm", capturedKey, nonce);
      cipher.setAAD(Buffer.from("fork", "utf8"));
      const encrypted = Buffer.concat([
        cipher.update(JSON.stringify({ keyPassword: "decrypted-mailbox-keypass" }), "utf8"),
        cipher.final(),
      ]);
      const tag = cipher.getAuthTag();
      const payloadBlob = Buffer.concat([nonce, encrypted, tag]).toString("base64");
      return new Response(
        JSON.stringify({
          UID: "uid-abc",
          AccessToken: "access-1",
          RefreshToken: "refresh-1",
          Payload: payloadBlob,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    if (url.endsWith("/core/v4/users")) {
      return new Response(
        JSON.stringify({ User: { Email: "family@proton.me" } }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    return new Response("not found", { status: 404 });
  };

  const authClient = new ProtonBrowserAuthClient({
    sessionStore: store,
    apiBaseUrl: "https://account.proton.test/api",
    webBaseUrl: "https://account.proton.test",
    pollIntervalMs: 10,
    maxPollAttempts: 5,
    fetchImpl: fakeFetch,
  });
  const { sdk } = makeSdkFake();
  const adapter = new ProtonAdapter({
    sessionStore: store,
    authClient,
    sdkFactory: async () => {
      sdkInitialized += 1;
      return sdk;
    },
  });

  try {
    const before = await adapter.getAuthStatus();
    assert.equal(before.authenticated, false);

    const login = await adapter.startLogin();
    assert.equal(login.status, "browser_login_required");
    assert.equal(login.user_code, "ABCD-EFGH");
    assert.ok(login.login_url);
    assert.ok(
      login.login_url.startsWith("https://account.proton.test/desktop/login?app=drive&pv=3#payload=")
    );
    const encodedPayload = login.login_url.split("#payload=")[1]!;
    const decodedPayload = decodeURIComponent(encodedPayload);
    const [version, userCode, b64Key, authClientId] = decodedPayload.split(":");
    assert.equal(version, "0");
    assert.equal(userCode, "ABCD-EFGH");
    assert.equal(authClientId, "external-drive");
    capturedKey = Buffer.from(b64Key!, "base64");
    assert.equal(capturedKey.byteLength, 32);

    // Wait for background fork poll to decrypt payload and persist session
    for (let i = 0; i < 30; i += 1) {
      if ((await store.loadSession()) !== null) break;
      await new Promise((r) => setTimeout(r, 15));
    }

    const stored = await store.loadSession();
    assert.ok(stored);
    assert.equal(stored.email, "family@proton.me");
    const parsedBlob = JSON.parse(stored.sessionBlob) as { keyPassword?: string };
    assert.equal(parsedBlob.keyPassword, "decrypted-mailbox-keypass");

    // Wrong encryption key must fail AES-GCM auth tag verification
    assert.throws(() => {
      const nonce = randomBytes(12);
      const cipher = createCipheriv("aes-256-gcm", capturedKey!, nonce);
      cipher.setAAD(Buffer.from("wrong-aad", "utf8"));
      const ct = Buffer.concat([cipher.update('{"keyPassword":"pw"}', "utf8"), cipher.final()]);
      const blob = Buffer.concat([nonce, ct, cipher.getAuthTag()]).toString("base64");
      decryptForkKeyPassword(blob, capturedKey!);
    });

    const after = await adapter.getAuthStatus();
    assert.equal(after.authenticated, true);
    assert.equal(after.account_email, "family@proton.me");

    // Lazy SDK factory runs automatically when timeline sync is invoked
    const page = await adapter.syncTimeline(null, 10);
    assert.equal(sdkInitialized, 1);
    assert.equal(page.items.length, 3);

    await assert.rejects(
      () =>
        adapter.completeLogin({
          email: "family@proton.me",
          uid: "u",
          accessToken: "a",
          refreshToken: "r",
          password: "secret",
        }),
      /Plaintext passwords/
    );
  } finally {
    adapter.dispose();
  }
});

test("keychain session encode/decode round-trips base64 safely and SDK hooks load ProtonDrivePhotosClient and crypto modules", async () => {
  const session = {
    email: "family@proton.me",
    sessionBlob: JSON.stringify({ uid: "u1", accessToken: "t1", refreshToken: "r1" }),
  };
  const encoded = encodeSessionForKeychain(session);
  assert.equal(/\s/.test(encoded), false);
  assert.deepEqual(decodeStoredSession(encoded), session);
  assert.deepEqual(decodeStoredSession(JSON.stringify(session)), session);
  assert.equal(decodeStoredSession("not-json-or-base64!!!"), null);

  registerProtonSdkHooks();
  const cryptoPolyfillName = "@protontech/crypto/polyfill";
  await import(cryptoPolyfillName);
  assert.equal(
    (new Uint8Array([0xde, 0xad, 0xbe, 0xef]) as unknown as { toHex(): string }).toHex(),
    "deadbeef"
  );

  const photosModuleName = "@protontech/drive-sdk/dist/protonDrivePhotosClient.js";
  const cryptoRootName = "@protontech/crypto";
  const cryptoConstName = "@protontech/crypto/constants";
  const cryptoApiName = "@protontech/crypto/proxy/endpoint/api.ts";
  const [photosMod, cryptoRoot, cryptoConst, cryptoApi] = (await Promise.all([
    import(photosModuleName),
    import(cryptoRootName),
    import(cryptoConstName),
    import(cryptoApiName),
  ])) as [
    { ProtonDrivePhotosClient?: unknown },
    { CryptoProxy?: { setEndpoint?: unknown } },
    { VERIFICATION_STATUS?: { SIGNED_AND_VALID?: unknown } },
    { Api?: { init?: unknown } },
  ];
  assert.equal(typeof photosMod.ProtonDrivePhotosClient, "function");
  assert.equal(typeof cryptoRoot.CryptoProxy?.setEndpoint, "function");
  assert.equal(typeof cryptoConst.VERIFICATION_STATUS?.SIGNED_AND_VALID, "number");
  assert.equal(typeof cryptoApi.Api?.init, "function");
});

test("ProtonBrowserAuthClient surfaces upstream fork failure as ConnectorHttpError(502) with detail", async () => {
  const { ConnectorHttpError } = await import("../src/protonAdapter.js");
  const authClient = new ProtonBrowserAuthClient({
    sessionStore: new MemorySessionStore(),
    apiBaseUrl: "https://account.proton.test/api",
    fetchImpl: async () =>
      new Response(JSON.stringify({ Code: 8002, Error: "Invalid fork request" }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      }),
  });
  await assert.rejects(
    () => authClient.startBrowserLogin(),
    (err: unknown) => {
      assert.ok(err instanceof ConnectorHttpError);
      assert.equal(err.statusCode, 502);
      assert.equal(err.code, "proton_upstream_error");
      assert.match(err.message, /Invalid fork request/);
      return true;
    }
  );
  authClient.dispose();
});

test("EncryptedFileSessionStore encrypts at rest and FallbackSessionStore recovers from missing keyring collection", async () => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const { EncryptedFileSessionStore, FallbackSessionStore } = await import("../src/keyring.js");

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "pph-session-test-"));
  try {
    const fileStore = new EncryptedFileSessionStore(tmpDir);
    const sample = {
      email: "family@proton.me",
      sessionBlob: JSON.stringify({
        email: "family@proton.me",
        uid: "secret-uid-123",
        accessToken: "secret-access-token",
        refreshToken: "secret-refresh-token",
        keyPassword: "secret-key-password",
      }),
    };

    const failingKeyring = {
      async loadSession() {
        return null;
      },
      async saveSession() {
        throw new Error(
          'secret-tool: Object does not exist at path "/org/freedesktop/secrets/collection/login"'
        );
      },
      async clearSession() {},
      checkAvailability() {
        return { available: false, hint: "no keyring" };
      },
      getMode() {
        return "keyring" as const;
      },
    };

    const fallback = new FallbackSessionStore(failingKeyring, fileStore);
    assert.deepEqual(fallback.checkAvailability(), { available: true, hint: null });

    await fallback.saveSession(sample);
    assert.equal(fallback.getMode(), "encrypted_file");
    assert.deepEqual(await fallback.loadSession(), sample);

    // Raw file on disk must NOT contain plaintext email, tokens, or keyPassword
    const rawOnDisk = fs.readFileSync(fileStore.sessionPath, "utf8");
    assert.equal(rawOnDisk.includes("family@proton.me"), false);
    assert.equal(rawOnDisk.includes("secret-access-token"), false);
    assert.equal(rawOnDisk.includes("secret-key-password"), false);
    assert.equal(fs.statSync(fileStore.sessionPath).mode & 0o777, 0o600);
    assert.equal(fs.statSync(fileStore.keyPath).mode & 0o777, 0o600);

    // Tampered ciphertext returns null cleanly
    fs.writeFileSync(fileStore.sessionPath, Buffer.from("tampered-data").toString("base64"));
    assert.equal(await fileStore.loadSession(), null);

    await fallback.clearSession();
    assert.equal(fs.existsSync(fileStore.sessionPath), false);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
