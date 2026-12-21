import { timingSafeEqual } from "node:crypto";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { ConnectorHttpError } from "./protonAdapter.js";
import { APP_VERSION_HEADER, type ConnectorAdapter } from "./types.js";

export interface ConnectorServerOptions {
  adapter: ConnectorAdapter;
  secret: string;
  host?: string;
  port?: number;
}

function sendJson(res: ServerResponse, statusCode: number, body: unknown): void {
  const payload = JSON.stringify(body);
  res.writeHead(statusCode, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(payload),
  });
  res.end(payload);
}

function isSecretValid(headerValue: string | string[] | undefined, expected: string): boolean {
  const provided = Array.isArray(headerValue) ? headerValue[0] : headerValue;
  if (!provided) return false;
  const a = Buffer.from(provided, "utf8");
  const b = Buffer.from(expected, "utf8");
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}

async function readJsonBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
  }
  if (chunks.length === 0) return {};
  const text = Buffer.concat(chunks).toString("utf8").trim();
  if (!text) return {};
  const parsed: unknown = JSON.parse(text);
  return typeof parsed === "object" && parsed !== null ? (parsed as Record<string, unknown>) : {};
}

export async function pipeReadableStream(
  stream: ReadableStream<Uint8Array>,
  res: ServerResponse
): Promise<void> {
  const reader = stream.getReader();
  let aborted = false;
  let wakeDrain: (() => void) | null = null;

  const onAbort = () => {
    if (aborted) return;
    aborted = true;
    void reader.cancel().catch(() => {});
    if (wakeDrain) {
      const fn = wakeDrain;
      wakeDrain = null;
      fn();
    }
  };

  res.once("close", onAbort);
  res.once("error", onAbort);

  try {
    while (!aborted && !res.destroyed) {
      const { done, value } = await reader.read();
      if (done || aborted || res.destroyed) break;
      if (value && value.byteLength > 0) {
        if (!res.write(value)) {
          await new Promise<void>((resolve) => {
            const onDrain = () => {
              wakeDrain = null;
              resolve();
            };
            wakeDrain = onDrain;
            res.once("drain", onDrain);
            if (aborted || res.destroyed) {
              res.removeListener("drain", onDrain);
              wakeDrain = null;
              resolve();
            }
          });
        }
      }
    }
  } finally {
    res.removeListener("close", onAbort);
    res.removeListener("error", onAbort);
    if (wakeDrain) {
      res.removeListener("drain", wakeDrain);
      wakeDrain = null;
    }
    reader.releaseLock();
    if (!aborted && !res.writableEnded && !res.destroyed) {
      res.end();
    }
  }
}

export function createConnectorServer({
  adapter,
  secret,
  host = "127.0.0.1",
  port = 8788,
}: ConnectorServerOptions): Server {
  if (!secret) {
    throw new Error("Connector secret must not be empty");
  }

  const server = createServer(async (req, res) => {
    try {
      const url = new URL(req.url ?? "/", `http://${req.headers.host ?? "127.0.0.1"}`);
      const method = req.method ?? "GET";
      const path = url.pathname;

      if (method === "GET" && path === "/health") {
        sendJson(res, 200, { status: "ok", app_version: APP_VERSION_HEADER });
        return;
      }

      if (!isSecretValid(req.headers["x-connector-secret"], secret)) {
        sendJson(res, 401, { error: "unauthorized" });
        return;
      }

      if (method === "GET" && path === "/auth/status") {
        sendJson(res, 200, await adapter.getAuthStatus());
        return;
      }

      if (method === "POST" && path === "/auth/login") {
        sendJson(res, 200, await adapter.startLogin());
        return;
      }

      if (method === "POST" && path === "/auth/login/complete") {
        if (!adapter.completeLogin) {
          sendJson(res, 501, { error: "login_complete_not_supported" });
          return;
        }
        const body = await readJsonBody(req);
        sendJson(res, 200, await adapter.completeLogin(body));
        return;
      }

      if (method === "POST" && path === "/sync/timeline") {
        const body = await readJsonBody(req);
        const cursor = typeof body.cursor === "string" ? body.cursor : null;
        const limit =
          typeof body.limit === "number" && Number.isFinite(body.limit) && body.limit > 0
            ? Math.floor(body.limit)
            : 100;
        const page = await adapter.syncTimeline(cursor, limit);
        sendJson(res, 200, page);
        return;
      }

      const thumbMatch = /^\/media\/([^/]+)\/thumbnail$/.exec(path);
      if (method === "GET" && thumbMatch) {
        const uid = decodeURIComponent(thumbMatch[1]!);
        const payload = await adapter.getThumbnail(uid);
        if (!payload) {
          sendJson(res, 404, { error: "thumbnail_not_found" });
          return;
        }
        res.writeHead(200, {
          "Content-Type": payload.content_type,
          "Content-Length": payload.bytes.byteLength,
          "X-Thumbnail-Variant": payload.variant,
        });
        res.end(payload.bytes);
        return;
      }

      const origMatch = /^\/media\/([^/]+)\/original$/.exec(path);
      if (method === "GET" && origMatch) {
        const uid = decodeURIComponent(origMatch[1]!);
        const payload = await adapter.streamOriginal(uid);
        if (!payload) {
          sendJson(res, 404, { error: "media_not_found" });
          return;
        }
        const safeName = payload.filename.replace(/[\r\n"]/g, "_");
        const headers: Record<string, string | number> = {
          "Content-Type": payload.content_type,
          "Content-Disposition": `inline; filename="${safeName}"`,
        };
        if (payload.size_bytes !== null) {
          headers["Content-Length"] = payload.size_bytes;
        }
        res.writeHead(200, headers);
        await pipeReadableStream(payload.stream, res);
        return;
      }

      sendJson(res, 404, { error: "not_found" });
    } catch (err) {
      if (err instanceof ConnectorHttpError) {
        if (err.statusCode >= 500) {
          console.error(`[proton-connector] ${err.code} (${err.statusCode}): ${err.message}`);
        }
        if (!res.headersSent) {
          sendJson(res, err.statusCode, { error: err.message, code: err.code });
        } else if (!res.writableEnded && !res.destroyed) {
          res.end();
        }
        return;
      }
      const message = err instanceof Error ? err.message : "internal_error";
      console.error(`[proton-connector] unhandled error: ${message}`);
      if (!res.headersSent) {
        sendJson(res, 500, { error: message, code: "internal_error" });
      } else if (!res.writableEnded && !res.destroyed) {
        res.end();
      }
    }
  });

  server.listen(port, host);
  return server;
}
