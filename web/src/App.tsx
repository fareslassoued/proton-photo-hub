import { useEffect, useRef, useState, type FormEvent } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import * as api from "./api/client";
import { CollectionsPage } from "./pages/CollectionsPage";
import { EventsPage } from "./pages/EventsPage";
import { PeoplePage } from "./pages/PeoplePage";
import { SettingsPage } from "./pages/SettingsPage";
import { TimelinePage } from "./pages/TimelinePage";
import { parsePairingQrValue } from "./utils/qr";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void> | void;
}

interface DetectedBarcodeLike {
  rawValue?: string;
}

interface BarcodeDetectorLike {
  detect: (source: CanvasImageSource) => Promise<DetectedBarcodeLike[]>;
}

type BarcodeDetectorCtor = new (options?: { formats?: string[] }) => BarcodeDetectorLike;

interface WindowWithBarcodeDetector extends Window {
  BarcodeDetector?: BarcodeDetectorCtor;
}

function getBarcodeDetectorCtor(): BarcodeDetectorCtor | undefined {
  if (typeof window === "undefined") return undefined;
  return (window as WindowWithBarcodeDetector).BarcodeDetector;
}

function canUseQrScanner(): boolean {
  return (
    typeof window !== "undefined" &&
    Boolean(getBarcodeDetectorCtor()) &&
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getUserMedia === "function"
  );
}

export function suggestDeviceName(userAgent: string): string {
  if (/iPad/i.test(userAgent)) return "iPad";
  if (/iPhone/i.test(userAgent)) return "iPhone";
  if (/Android/i.test(userAgent)) return "Android Phone";
  return "Mobile Browser";
}

async function clearShellCaches(): Promise<void> {
  if (typeof caches === "undefined") return;
  try {
    const keys = await caches.keys();
    await Promise.all(
      keys
        .filter((key) => key.startsWith("pph-"))
        .map((key) => caches.delete(key))
    );
  } catch {
    // Shell cache cleanup is best-effort only.
  }
}

const PAIRING_QR_NOTICE = "Pairing PIN loaded from QR code — tap Pair device to confirm.";

export function App() {
  const [paired, setPaired] = useState(false);
  const [needsPairing, setNeedsPairing] = useState(false);
  const [sessionReady, setSessionReady] = useState(false);
  const [sessionKey, setSessionKey] = useState(0);
  const [pin, setPin] = useState("");
  const [deviceName, setDeviceName] = useState("Mobile Browser");
  const [pairError, setPairError] = useState<string | null>(null);
  const [pairNotice, setPairNotice] = useState<string | null>(null);
  const [pairing, setPairing] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);
  const [installPrompt, setInstallPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    return api.onAuthRequired(() => {
      setPaired(false);
      setNeedsPairing(true);
    });
  }, []);

  useEffect(() => {
    let active = true;
    api
      .getPairingSession()
      .then((session) => {
        if (!active) return;
        setPaired(session.mode === "paired");
        setNeedsPairing(!session.authenticated);
      })
      .catch(() => {
        if (active) {
          setPaired(false);
          setNeedsPairing(true);
        }
      })
      .finally(() => {
        if (active) setSessionReady(true);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const match = window.location.hash.match(/^#pair=(\d{6})$/);
    if (!match) return;
    const code = match[1]!;
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    setPin(code);
    setDeviceName(suggestDeviceName(navigator.userAgent));
    setPairNotice(PAIRING_QR_NOTICE);
  }, []);

  useEffect(() => {
    function handleBeforeInstallPrompt(event: Event) {
      event.preventDefault();
      setInstallPrompt(event as BeforeInstallPromptEvent);
    }
    window.addEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
    return () => window.removeEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
  }, []);

  useEffect(() => {
    if (!scanning) return;
    let active = true;
    let stream: MediaStream | null = null;
    let timer: number | null = null;
    let attachedVideo: HTMLVideoElement | null = null;

    const stopStream = (media: MediaStream | null) => {
      if (!media) return;
      for (const track of media.getTracks()) {
        try {
          track.stop();
        } catch {
          // Ignore tracks that are already stopped.
        }
      }
    };

    const finish = () => {
      active = false;
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
      if (stream) {
        stopStream(stream);
        stream = null;
      }
      if (attachedVideo && attachedVideo.srcObject) {
        attachedVideo.srcObject = null;
      }
      attachedVideo = null;
      const video = videoRef.current;
      if (video && video.srcObject) {
        video.srcObject = null;
      }
    };

    async function startScanner() {
      const Detector = getBarcodeDetectorCtor();
      if (!Detector) {
        setScanError("QR scanning is not supported in this browser.");
        setScanning(false);
        return;
      }
      if (
        typeof navigator === "undefined" ||
        typeof navigator.mediaDevices?.getUserMedia !== "function"
      ) {
        setScanError("Camera access is not available in this browser.");
        setScanning(false);
        return;
      }
      try {
        const detector = new Detector({ formats: ["qr_code"] });
        const media = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
          audio: false,
        });
        if (!active) {
          stopStream(media);
          return;
        }
        stream = media;
        const video = videoRef.current;
        if (video) {
          attachedVideo = video;
          video.srcObject = media;
          try {
            const playResult = video.play?.();
            if (playResult && typeof playResult.catch === "function") {
              playResult.catch(() => undefined);
            }
          } catch {
            // Ignore autoplay rejections or environments without play() support.
          }
        }

        const detectLoop = async () => {
          if (!active) return;
          const currentVideo = videoRef.current;
          if (currentVideo) {
            try {
              const codes = await detector.detect(currentVideo);
              if (!active) return;
              for (const code of codes) {
                const parsed = parsePairingQrValue(code.rawValue ?? "");
                if (parsed) {
                  finish();
                  setPin(parsed);
                  setDeviceName(suggestDeviceName(navigator.userAgent));
                  setPairNotice(PAIRING_QR_NOTICE);
                  setScanError(null);
                  setScanning(false);
                  return;
                }
              }
            } catch {
              // Transient detector failures retry on the next tick.
            }
          }
          if (active) {
            timer = window.setTimeout(() => {
              void detectLoop();
            }, 250);
          }
        };
        void detectLoop();
      } catch (err) {
        const wasActive = active;
        finish();
        if (wasActive) {
          setScanError(err instanceof Error ? err.message : "Could not access the camera.");
          setScanning(false);
        }
      }
    }

    void startScanner();
    return finish;
  }, [scanning]);

  async function handlePairSubmit(event: FormEvent) {
    event.preventDefault();
    const cleanedPin = pin.trim();
    const cleanedName = deviceName.trim() || "Mobile Browser";
    if (!/^\d{6}$/.test(cleanedPin)) {
      setPairError("Enter the 6-digit pairing PIN from the host PC.");
      return;
    }
    setPairing(true);
    setPairError(null);
    setScanError(null);
    setScanning(false);
    try {
      await api.exchangePairingPin(cleanedPin, cleanedName);
      setPin("");
      setPairNotice(null);
      setPaired(true);
      setNeedsPairing(false);
      setSessionKey((prev) => prev + 1);
    } catch (err) {
      setPairError(err instanceof Error ? err.message : "Pairing failed");
    } finally {
      setPairing(false);
    }
  }

  async function handleUnpair() {
    try {
      await api.logoutPairing();
    } catch {
      // Still return to the pairing gate if the logout request fails transiently.
    }
    await clearShellCaches();
    setPaired(false);
    setNeedsPairing(true);
    setPin("");
    setPairError(null);
    setPairNotice(null);
    setScanError(null);
    setScanning(false);
  }

  async function handleInstall() {
    const promptEvent = installPrompt;
    if (!promptEvent) return;
    try {
      await promptEvent.prompt();
    } catch {
      // Ignore install prompt failures.
    }
    setInstallPrompt(null);
  }

  const canScanQr = canUseQrScanner();

  return (
    <div className="app-shell">
      <header className="top-nav">
        <div className="brand">Proton Photo Hub</div>
        <nav className="nav-links" aria-label="Primary navigation">
          <NavLink to="/" end>
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <circle cx="8.5" cy="9.5" r="1.5" />
              <path d="m21 15-5-5L5 20" />
            </svg>
            <span>Timeline</span>
          </NavLink>
          <NavLink to="/people">
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <circle cx="9" cy="8" r="3" />
              <path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6" />
              <circle cx="17" cy="9" r="2.5" />
              <path d="M16 14.2c2.8.2 5 2.4 5 5.3" />
            </svg>
            <span>People</span>
          </NavLink>
          <NavLink to="/collections">
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
            </svg>
            <span>Collections</span>
          </NavLink>
          <NavLink to="/events">
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <rect x="3" y="5" width="18" height="16" rx="2" />
              <path d="M16 3v4M8 3v4M3 10h18" />
            </svg>
            <span>Events</span>
          </NavLink>
          <NavLink to="/settings">
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <path d="M4 6h16M4 12h16M4 18h16" />
              <circle cx="9" cy="6" r="2" />
              <circle cx="15" cy="12" r="2" />
              <circle cx="8" cy="18" r="2" />
            </svg>
            <span>Settings</span>
          </NavLink>
        </nav>
        <div className="top-nav-actions">
          {installPrompt && (
            <button type="button" className="secondary" onClick={() => void handleInstall()}>
              Install app
            </button>
          )}
          {paired && !needsPairing && (
            <button type="button" className="secondary" onClick={() => void handleUnpair()}>
              Unpair
            </button>
          )}
        </div>
      </header>
      <main>
        {!sessionReady ? (
          <section className="page">
            <div className="lightbox-status" role="status">
              <span className="spinner" aria-hidden="true" />
              <span>Checking pairing session...</span>
            </div>
          </section>
        ) : needsPairing ? (
          <section className="page">
            <form
              className="panel pairing-card"
              style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
              onSubmit={(e) => void handlePairSubmit(e)}
            >
              <h2>Pair this device</h2>
              <p className="muted">
                On the host PC, open <code>http://127.0.0.1:8787/settings</code> and click{" "}
                <strong>Generate pairing PIN</strong>, then enter the 6-digit code below.
              </p>
              {pairNotice && (
                <p className="muted pairing-notice" role="status">
                  {pairNotice}
                </p>
              )}
              <label htmlFor="pairing-pin" className="muted">
                6-digit pairing PIN
              </label>
              <input
                id="pairing-pin"
                type="text"
                inputMode="numeric"
                maxLength={6}
                autoComplete="one-time-code"
                placeholder="123456"
                value={pin}
                onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
              />
              <label htmlFor="device-name" className="muted">
                Device name
              </label>
              <input
                id="device-name"
                type="text"
                placeholder="Mobile Browser"
                value={deviceName}
                onChange={(e) => setDeviceName(e.target.value)}
              />
              {scanning && (
                <div className="pairing-scanner">
                  <video
                    ref={videoRef}
                    className="pairing-scanner-video"
                    aria-label="QR code camera preview"
                    muted
                    playsInline
                    autoPlay
                  />
                  <p className="muted">Point the camera at the host pairing QR code.</p>
                </div>
              )}
              {scanError && (
                <p className="error" role="alert">
                  {scanError}
                </p>
              )}
              {pairError && (
                <p className="error" role="alert">
                  {pairError}
                </p>
              )}
              {canScanQr &&
                (scanning ? (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setScanning(false)}
                  >
                    Cancel scan
                  </button>
                ) : (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      setScanError(null);
                      setScanning(true);
                    }}
                  >
                    Scan QR code
                  </button>
                ))}
              <button type="submit" disabled={pairing || pin.length !== 6}>
                {pairing ? "Pairing..." : "Pair device"}
              </button>
            </form>
          </section>
        ) : (
          <Routes key={sessionKey}>
            <Route path="/" element={<TimelinePage />} />
            <Route path="/people" element={<PeoplePage />} />
            <Route path="/collections" element={<CollectionsPage />} />
            <Route path="/events" element={<EventsPage />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Routes>
        )}
      </main>
    </div>
  );
}
