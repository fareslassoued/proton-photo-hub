import assert from "node:assert/strict";
import { EventEmitter, once } from "node:events";
import type { AddressInfo } from "node:net";
import type { ServerResponse } from "node:http";
import test from "node:test";
import { createConnectorServer, pipeReadableStream } from "../src/server.js";
import type { ConnectorAdapter } from "../src/types.js";
import { APP_VERSION_HEADER } from "../src/types.js";

function createFakeAdapter(): ConnectorAdapter {
  return {
    async getAuthStatus() {
      return { authenticated: true, account_email: "family@proton.me", mode: "keyring" };
    },
    async startLogin() {
      return { status: "authenticated", login_url: null, message: "Signed in via keyring" };
    },
    async completeLogin(payload) {
      return {
        authenticated: true,
        account_email: String(payload.email ?? "family@proton.me"),
        mode: "keyring",
      };
    },
    async syncTimeline(cursor, limit) {
      assert.equal(cursor, "c-1");
      assert.equal(limit, 2);
      return {
        items: [
          {
            uid: "uid-1",
            media_type: "photo",
            filename: "beach.jpg",
            mime_type: "image/jpeg",
            size_bytes: 1234,
            width: 1200,
            height: 800,
            duration_seconds: null,
            camera_model: null,
            latitude: null,
            longitude: null,
            tags: [],
            captured_at: "2024-06-01T12:00:00.000Z",
          },
        ],
        next_cursor: null,
        has_more: false,
        all_known_uids: ["uid-1"],
      };
    },
    async getThumbnail(uid) {
      if (uid === "missing") return null;
      return {
        bytes: new Uint8Array([1, 2, 3, 4]),
        content_type: "image/webp",
        variant: "type2",
      };
    },
    async streamOriginal(uid) {
      if (uid === "missing") return null;
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(new Uint8Array([9, 8, 7]));
          controller.enqueue(new Uint8Array([6, 5]));
          controller.close();
        },
      });
      return {
        stream,
        content_type: "image/jpeg",
        filename: "beach.jpg",
        size_bytes: 5,
      };
    },
  };
}

test("connector server enforces secret and serves all endpoints including login/complete", async () => {
  const secret = "test-shared-secret-123";
  const server = createConnectorServer({
    adapter: createFakeAdapter(),
    secret,
    host: "127.0.0.1",
    port: 0,
  });
  await once(server, "listening");
  const { port } = server.address() as AddressInfo;
  const baseUrl = `http://127.0.0.1:${port}`;
  const authHeaders = { "X-Connector-Secret": secret };

  try {
    const health = await fetch(`${baseUrl}/health`);
    assert.equal(health.status, 200);
    assert.deepEqual(await health.json(), {
      status: "ok",
      app_version: APP_VERSION_HEADER,
    });

    for (const [method, path] of [
      ["GET", "/auth/status"],
      ["POST", "/auth/login"],
      ["POST", "/auth/login/complete"],
      ["POST", "/sync/timeline"],
      ["GET", "/media/uid-1/thumbnail"],
      ["GET", "/media/uid-1/original"],
    ] as const) {
      const noSecret = await fetch(`${baseUrl}${path}`, { method });
      assert.equal(noSecret.status, 401, `${method} ${path} should reject missing secret`);

      const wrongSecret = await fetch(`${baseUrl}${path}`, {
        method,
        headers: { "X-Connector-Secret": "wrong-secret" },
      });
      assert.equal(wrongSecret.status, 401, `${method} ${path} should reject wrong secret`);
    }

    const authStatus = await fetch(`${baseUrl}/auth/status`, { headers: authHeaders });
    assert.equal(authStatus.status, 200);
    assert.deepEqual(await authStatus.json(), {
      authenticated: true,
      account_email: "family@proton.me",
      mode: "keyring",
    });

    const login = await fetch(`${baseUrl}/auth/login`, { method: "POST", headers: authHeaders });
    assert.equal(login.status, 200);
    assert.equal((await login.json()).status, "authenticated");

    const complete = await fetch(`${baseUrl}/auth/login/complete`, {
      method: "POST",
      headers: { ...authHeaders, "Content-Type": "application/json" },
      body: JSON.stringify({
        email: "completed@proton.me",
        uid: "u",
        accessToken: "a",
        refreshToken: "r",
      }),
    });
    assert.equal(complete.status, 200);
    assert.equal((await complete.json()).account_email, "completed@proton.me");

    const syncRes = await fetch(`${baseUrl}/sync/timeline`, {
      method: "POST",
      headers: { ...authHeaders, "Content-Type": "application/json" },
      body: JSON.stringify({ cursor: "c-1", limit: 2 }),
    });
    assert.equal(syncRes.status, 200);
    const page = await syncRes.json();
    assert.equal(page.items.length, 1);
    assert.equal(page.has_more, false);
    assert.deepEqual(page.all_known_uids, ["uid-1"]);

    const thumb = await fetch(`${baseUrl}/media/uid-1/thumbnail`, { headers: authHeaders });
    assert.equal(thumb.status, 200);
    assert.equal(thumb.headers.get("content-type"), "image/webp");
    assert.equal(thumb.headers.get("x-thumbnail-variant"), "type2");
    assert.deepEqual(new Uint8Array(await thumb.arrayBuffer()), new Uint8Array([1, 2, 3, 4]));

    const thumbMissing = await fetch(`${baseUrl}/media/missing/thumbnail`, {
      headers: authHeaders,
    });
    assert.equal(thumbMissing.status, 404);

    const orig = await fetch(`${baseUrl}/media/uid-1/original`, { headers: authHeaders });
    assert.equal(orig.status, 200);
    assert.equal(orig.headers.get("content-type"), "image/jpeg");
    assert.match(orig.headers.get("content-disposition") ?? "", /beach\.jpg/);
    assert.deepEqual(new Uint8Array(await orig.arrayBuffer()), new Uint8Array([9, 8, 7, 6, 5]));

    const origMissing = await fetch(`${baseUrl}/media/missing/original`, {
      headers: authHeaders,
    });
    assert.equal(origMissing.status, 404);
  } finally {
    await new Promise<void>((resolve, reject) =>
      server.close((err) => (err ? reject(err) : resolve()))
    );
  }
});

test("pipeReadableStream cancels reader and exits promptly on disconnect while awaiting drain", async () => {
  let cancelled = false;
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) {
      controller.enqueue(new Uint8Array([1, 2, 3]));
    },
    cancel() {
      cancelled = true;
    },
  });

  const fakeRes = new EventEmitter() as EventEmitter & {
    destroyed: boolean;
    writableEnded: boolean;
    write: () => boolean;
    end: () => void;
  };
  fakeRes.destroyed = false;
  fakeRes.writableEnded = false;
  fakeRes.write = () => {
    setTimeout(() => {
      fakeRes.destroyed = true;
      fakeRes.emit("close");
    }, 10);
    return false;
  };
  fakeRes.end = () => {
    fakeRes.writableEnded = true;
  };

  await pipeReadableStream(stream, fakeRes as unknown as ServerResponse);
  assert.equal(cancelled, true);
});

test("connector server maps unauthenticated ProtonAdapter sync to HTTP 401 with proton_auth_required", async () => {
  const { MemorySessionStore } = await import("../src/keyring.js");
  const { ProtonAdapter } = await import("../src/protonAdapter.js");
  const secret = "test-unauth-secret";
  const adapter = new ProtonAdapter({ sessionStore: new MemorySessionStore() });
  const server = createConnectorServer({ adapter, secret, host: "127.0.0.1", port: 0 });
  await once(server, "listening");
  const { port } = server.address() as AddressInfo;
  const baseUrl = `http://127.0.0.1:${port}`;

  try {
    const statusRes = await fetch(`${baseUrl}/auth/status`, {
      headers: { "X-Connector-Secret": secret },
    });
    assert.equal(statusRes.status, 200);
    const statusBody = await statusRes.json();
    assert.equal(statusBody.authenticated, false);
    assert.equal(statusBody.keyring_available, true);

    const syncRes = await fetch(`${baseUrl}/sync/timeline`, {
      method: "POST",
      headers: { "X-Connector-Secret": secret, "Content-Type": "application/json" },
      body: JSON.stringify({ cursor: null, limit: 10 }),
    });
    assert.equal(syncRes.status, 401);
    const syncBody = await syncRes.json();
    assert.equal(syncBody.code, "proton_auth_required");
    assert.match(syncBody.error, /Sign in with Proton/i);
  } finally {
    await new Promise<void>((resolve, reject) =>
      server.close((err) => (err ? reject(err) : resolve()))
    );
  }
});
