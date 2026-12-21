import { pathToFileURL } from "node:url";
import {
  EncryptedFileSessionStore,
  FallbackSessionStore,
  OsKeyringSessionStore,
  checkKeyringAvailability,
  decodeStoredSession,
  encodeSessionForKeychain,
} from "./keyring.js";
import {
  ConnectorHttpError,
  ProtonAdapter,
  buildProtonHeaders,
  detectThumbnailContentType,
} from "./protonAdapter.js";
import {
  ProtonBrowserAuthClient,
  decryptForkKeyPassword,
  generateSignInUrl,
} from "./protonAuth.js";
import { createLivePhotosSdk, registerProtonSdkHooks } from "./sdkLoader.js";
import { createConnectorServer, pipeReadableStream } from "./server.js";
import { APP_VERSION_HEADER } from "./types.js";

export {
  APP_VERSION_HEADER,
  ConnectorHttpError,
  EncryptedFileSessionStore,
  FallbackSessionStore,
  OsKeyringSessionStore,
  ProtonAdapter,
  ProtonBrowserAuthClient,
  buildProtonHeaders,
  checkKeyringAvailability,
  createConnectorServer,
  createLivePhotosSdk,
  decodeStoredSession,
  decryptForkKeyPassword,
  detectThumbnailContentType,
  encodeSessionForKeychain,
  generateSignInUrl,
  pipeReadableStream,
  registerProtonSdkHooks,
};
export type {
  AuthLoginResult,
  AuthStatus,
  ConnectorAdapter,
  MediaType,
  OriginalStreamPayload,
  ThumbnailPayload,
  ThumbnailVariant,
  TimelineMediaRecord,
  TimelinePage,
} from "./types.js";

function isDirectEntry(): boolean {
  const entry = process.argv[1];
  return entry ? import.meta.url === pathToFileURL(entry).href : false;
}

if (isDirectEntry()) {
  const secret = process.env.CONNECTOR_SECRET ?? "";
  if (!secret) {
    console.error("CONNECTOR_SECRET is required to start the Proton connector sidecar.");
    process.exit(1);
  }
  const host = process.env.CONNECTOR_HOST ?? "127.0.0.1";
  const port = Number.parseInt(process.env.CONNECTOR_PORT ?? "8788", 10);
  const sessionStore = new FallbackSessionStore(
    new OsKeyringSessionStore(),
    new EncryptedFileSessionStore(process.env.CONNECTOR_DATA_DIR)
  );
  let adapterRef: ProtonAdapter | null = null;
  const authClient = new ProtonBrowserAuthClient({
    sessionStore,
    onAuthenticated: () => {
      adapterRef?.resetSdk();
    },
  });
  const adapter = new ProtonAdapter({
    sessionStore,
    authClient,
    sdkFactory: (session) =>
      createLivePhotosSdk(session, {
        onSessionUpdated: (updated) => sessionStore.saveSession(updated),
      }),
  });
  adapterRef = adapter;
  const server = createConnectorServer({ adapter, secret, host, port });

  const shutdown = () => {
    adapter.dispose();
    server.close(() => process.exit(0));
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
}
