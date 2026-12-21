import { useCallback, useEffect, useState } from "react";
import * as api from "../api/client";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

function formatCountdown(expiresAtIso: string, nowMs: number): string {
  const remainingMs = Date.parse(expiresAtIso) - nowMs;
  if (!Number.isFinite(remainingMs) || remainingMs <= 0) {
    return "Expired";
  }
  const totalSeconds = Math.ceil(remainingMs / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `Expires in ${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function SettingsPage() {
  const [auth, setAuth] = useState<api.AuthStatus | null>(null);
  const [syncStatus, setSyncStatus] = useState<api.SyncStatus | null>(null);
  const [cache, setCache] = useState<api.CacheStats | null>(null);
  const [ocrStatus, setOcrStatus] = useState<api.OcrStatus | null>(null);
  const [isRunningOcr, setIsRunningOcr] = useState(false);
  const [ocrSummary, setOcrSummary] = useState<string | null>(null);
  const [devices, setDevices] = useState<api.PairedDevice[]>([]);
  const [isLanClient, setIsLanClient] = useState(false);
  const [pinInfo, setPinInfo] = useState<api.PairingPinResponse | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncSummary, setSyncSummary] = useState<string | null>(null);
  const [loginInfo, setLoginInfo] = useState<api.LoginResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [authData, syncData, cacheData] = await Promise.all([
        api.getAuthStatus(),
        api.getSyncStatus(),
        api.getCacheStats(),
      ]);
      setAuth(authData);
      setSyncStatus(syncData);
      setCache(cacheData);
      try {
        if (typeof api.getOcrStatus === "function") {
          setOcrStatus(await api.getOcrStatus());
        }
      } catch {
        setOcrStatus(null);
      }
      try {
        const devicesData = await api.listPairedDevices();
        setDevices(devicesData.devices);
        setIsLanClient(false);
      } catch (err) {
        const isForbidden =
          (err instanceof api.ApiError && err.status === 403) ||
          (err instanceof Error && /loopback/i.test(err.message));
        if (isForbidden) {
          setDevices([]);
          setIsLanClient(true);
        } else {
          throw err;
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load settings");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Poll sync progress while a sync is active.
  useEffect(() => {
    if (!syncStatus?.is_running && !isSyncing) return;
    const timer = window.setInterval(() => {
      void api.getSyncStatus().then((status) => {
        setSyncStatus(status);
        if (!status.is_running && !isSyncing) {
          void load();
        }
      });
    }, 2000);
    return () => window.clearInterval(timer);
  }, [syncStatus?.is_running, isSyncing, load]);

  // Poll auth status while waiting for browser/2FA login to finish.
  useEffect(() => {
    if (!loginInfo?.login_url || auth?.authenticated) return;
    const timer = window.setInterval(() => {
      void api.getAuthStatus().then((status) => {
        setAuth(status);
        if (status.authenticated) {
          setLoginInfo(null);
        }
      });
    }, 2500);
    return () => window.clearInterval(timer);
  }, [loginInfo?.login_url, auth?.authenticated]);

  // Live 1-second PIN expiry countdown.
  useEffect(() => {
    if (!pinInfo) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [pinInfo]);

  async function handleSync(full: boolean) {
    setSyncSummary(null);
    setError(null);
    setIsSyncing(true);
    try {
      const res = await api.runSync({ full });
      const label = full ? "Full reconcile" : "Sync";
      setSyncSummary(
        `${label}: ${res.sync.status} (${res.sync.mode}, ${res.sync.synced_count} synced, ${res.sync.deleted_count} deleted)`
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sync failed");
    } finally {
      setIsSyncing(false);
    }
  }

  async function handleRunOcr() {
    setOcrSummary(null);
    setError(null);
    setIsRunningOcr(true);
    try {
      const res = await api.runOcr(100);
      setOcrSummary(
        `OCR batch: ${res.ocr.processed} processed (${res.ocr.with_text} with text, ${res.ocr.embedded} embedded)`
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "OCR batch failed");
    } finally {
      setIsRunningOcr(false);
    }
  }

  async function handleLogin() {
    setError(null);
    try {
      const res = await api.startLogin();
      setLoginInfo(res);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start Proton login");
    }
  }

  async function handleGeneratePin() {
    const res = await api.createPairingPin(window.location.origin);
    setPinInfo(res);
    setNowMs(Date.now());
  }

  async function handleRevoke(deviceId: number) {
    await api.revokePairedDevice(deviceId);
    await load();
  }

  const running = Boolean(syncStatus?.is_running || isSyncing);

  return (
    <section className="page">
      <h2>Settings &amp; LAN Pairing</h2>
      {isLanClient && (
        <p className="muted">
          Connected as a paired LAN device. Admin controls (Proton login, Sync now, PIN generation,
          and device revocation) are available only on the host PC at{" "}
          <code>http://127.0.0.1:8787/settings</code>.
        </p>
      )}
      {error && <p className="error">{error}</p>}

      <div className="card-grid">
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
          <h3>Source Authentication</h3>
          <div className="muted">Mode: {auth?.mode ?? "..."}</div>
          <div>
            Status:{" "}
            <strong>
              {auth?.authenticated
                ? `Connected${auth.account_email ? ` (${auth.account_email})` : ""}`
                : "Not signed in"}
            </strong>
          </div>
          <button
            type="button"
            className="secondary"
            disabled={isLanClient}
            onClick={() => void handleLogin()}
          >
            Sign in with Proton
          </button>
          {auth?.keyring_available === false && auth.keyring_hint && (
            <p className="error">{auth.keyring_hint}</p>
          )}
          {auth?.last_login_error && (
            <p className="error">{auth.last_login_error}</p>
          )}
          {loginInfo && (
            <div className="muted" style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <span>{loginInfo.message}</span>
              {loginInfo.user_code && (
                <span>
                  Verification code: <strong>{loginInfo.user_code}</strong>
                </span>
              )}
              {loginInfo.login_url && (
                <a href={loginInfo.login_url} target="_blank" rel="noreferrer">
                  Open Proton browser sign-in
                </a>
              )}
            </div>
          )}
        </div>

        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
          <h3>Sync &amp; Local Indexing</h3>
          <div className="muted">
            Source: {syncStatus?.source_key ?? "..."} · Poll: every {syncStatus?.interval_minutes ?? "-"} min
          </div>
          <div>
            State: <strong>{running ? "Syncing in progress..." : "Idle"}</strong>
          </div>
          <div className="muted">
            Last sync: {syncStatus?.last_sync_at ? new Date(syncStatus.last_sync_at).toLocaleString() : "Never"}
          </div>
          <div className="muted">
            Last full reconcile:{" "}
            {syncStatus?.last_full_sync_at
              ? new Date(syncStatus.last_full_sync_at).toLocaleString()
              : "Never"}
            {syncStatus?.reconcile_interval_hours
              ? ` · Auto reconcile every ${syncStatus.reconcile_interval_hours}h`
              : ""}
          </div>
          {syncStatus?.last_error && (
            <p className="error">Last sync error: {syncStatus.last_error}</p>
          )}
          <div className="row">
            <button
              type="button"
              disabled={isLanClient || running || (auth !== null && !auth.authenticated)}
              onClick={() => void handleSync(false)}
            >
              Sync now
            </button>
            <button
              type="button"
              className="secondary"
              disabled={isLanClient || running || (auth !== null && !auth.authenticated)}
              onClick={() => void handleSync(true)}
            >
              Full reconcile
            </button>
          </div>
          {auth !== null && !auth.authenticated && (
            <div className="muted">Sign in with Proton first before syncing.</div>
          )}
          {syncSummary && <div className="muted">{syncSummary}</div>}
        </div>

        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
          <h3>Original Media LRU Cache</h3>
          <div>
            <strong>{cache ? formatBytes(cache.total_bytes) : "..."}</strong> /{" "}
            {cache ? formatBytes(cache.max_bytes) : "..."}
          </div>
          <div className="muted">{cache?.item_count ?? 0} full-res originals cached locally</div>
        </div>

        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
          <h3>OCR &amp; Document Indexing</h3>
          <div>
            <strong>
              {ocrStatus ? `${ocrStatus.done} / ${ocrStatus.total_photos}` : "..."}
            </strong>{" "}
            photos scanned
          </div>
          <div className="muted">
            {ocrStatus
              ? `${ocrStatus.with_text} with text · ${ocrStatus.pending} pending`
              : "Loading OCR status..."}
          </div>
          <button
            type="button"
            className="secondary"
            disabled={isLanClient || isRunningOcr || (ocrStatus !== null && !ocrStatus.enabled)}
            onClick={() => void handleRunOcr()}
          >
            {isRunningOcr ? "Running OCR..." : "Run OCR batch"}
          </button>
          {ocrStatus !== null && !ocrStatus.enabled && (
            <div className="muted">Paused by default (set HUB_OCR_ENABLED=true to enable).</div>
          )}
          {ocrSummary && <div className="muted">{ocrSummary}</div>}
        </div>
      </div>

      <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h3>LAN Device Pairing (Google TV &amp; Smartphone)</h3>
          <button
            type="button"
            disabled={isLanClient}
            onClick={() => void handleGeneratePin()}
          >
            Generate pairing PIN
          </button>
        </div>

        {pinInfo && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            <div>
              One-time PIN: <strong style={{ fontSize: "1.4rem", letterSpacing: "0.18em" }}>{pinInfo.pin}</strong>
            </div>
            <div className="muted">{formatCountdown(pinInfo.expires_at, nowMs)}</div>
            <pre className="qr-payload">{JSON.stringify(pinInfo.qr_payload, null, 2)}</pre>
          </div>
        )}

        <div>
          <h4>Paired Devices</h4>
          {devices.length === 0 ? (
            <p className="muted">No devices paired yet.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
              {devices.map((device) => (
                <div key={device.id} className="row" style={{ justifyContent: "space-between" }}>
                  <div>
                    <strong>{device.name}</strong>{" "}
                    <span className="muted">
                      ({device.active ? "Active" : "Revoked"}) · Last used:{" "}
                      {device.last_used_at ? new Date(device.last_used_at).toLocaleString() : "Never"}
                    </span>
                  </div>
                  {device.active && (
                    <button
                      type="button"
                      className="danger"
                      onClick={() => void handleRevoke(device.id)}
                    >
                      Revoke
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
