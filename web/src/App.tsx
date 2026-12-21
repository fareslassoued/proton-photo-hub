import { useEffect, useState, type FormEvent } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import * as api from "./api/client";
import { CollectionsPage } from "./pages/CollectionsPage";
import { EventsPage } from "./pages/EventsPage";
import { PeoplePage } from "./pages/PeoplePage";
import { SettingsPage } from "./pages/SettingsPage";
import { TimelinePage } from "./pages/TimelinePage";

export function App() {
  const [paired, setPaired] = useState(false);
  const [needsPairing, setNeedsPairing] = useState(false);
  const [sessionReady, setSessionReady] = useState(false);
  const [sessionKey, setSessionKey] = useState(0);
  const [pin, setPin] = useState("");
  const [deviceName, setDeviceName] = useState("Mobile Browser");
  const [pairError, setPairError] = useState<string | null>(null);
  const [pairing, setPairing] = useState(false);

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
    try {
      await api.exchangePairingPin(cleanedPin, cleanedName);
      setPin("");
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
    setPaired(false);
    setNeedsPairing(true);
    setPin("");
    setPairError(null);
  }

  return (
    <div className="app-shell">
      <header className="top-nav">
        <div className="brand">Proton Photo Hub</div>
        <nav className="nav-links" aria-label="Primary navigation">
          <NavLink to="/" end>
            Timeline
          </NavLink>
          <NavLink to="/people">People</NavLink>
          <NavLink to="/collections">Collections</NavLink>
          <NavLink to="/events">Events</NavLink>
          <NavLink to="/settings">Settings</NavLink>
          {paired && !needsPairing && (
            <button type="button" className="secondary" onClick={() => void handleUnpair()}>
              Unpair
            </button>
          )}
        </nav>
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
              {pairError && <p className="error">{pairError}</p>}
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
