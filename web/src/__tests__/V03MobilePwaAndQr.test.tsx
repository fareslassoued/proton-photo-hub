import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App, suggestDeviceName } from "../App";
import * as api from "../api/client";
import { Lightbox } from "../components/Lightbox";
import { SettingsPage } from "../pages/SettingsPage";
import { buildQrSvgModel, parsePairingQrValue } from "../utils/qr";

vi.mock("../api/client");

const originalClipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, "clipboard");
const originalMediaDevicesDescriptor = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");
const originalUserAgentDescriptor = Object.getOwnPropertyDescriptor(navigator, "userAgent");

function restoreNavigatorProperty(
  key: "clipboard" | "mediaDevices" | "userAgent",
  descriptor: PropertyDescriptor | undefined
) {
  if (descriptor) {
    Object.defineProperty(navigator, key, descriptor);
  } else {
    delete (navigator as unknown as Record<string, unknown>)[key];
  }
}

function mockUserAgent(userAgent: string) {
  Object.defineProperty(navigator, "userAgent", {
    configurable: true,
    value: userAgent,
  });
}

function makeMediaDetail(): api.MediaDetail {
  return {
    id: 1,
    uid: "m-1",
    media_type: "photo",
    filename: "sample-photo.jpg",
    mime_type: "image/jpeg",
    size_bytes: 1024,
    width: 640,
    height: 480,
    captured_at: "2024-06-10T12:00:00+00:00",
    thumbnail_url: "/api/v1/media/m-1/thumbnail",
    original_url: "/api/v1/media/m-1/original",
    thumbnail_variant: "type1",
    indexed_status: "indexed",
    faces: [],
  };
}

function mockSettingsBase(options: { includePublicUrl?: boolean; publicUrl?: string | null } = {}) {
  vi.mocked(api.getAuthStatus).mockResolvedValue({
    authenticated: true,
    account_email: "tester@example.test",
    mode: "keyring",
  });
  vi.mocked(api.getSyncStatus).mockResolvedValue({
    source_key: "proton",
    cursor: null,
    last_sync_at: null,
    last_full_sync_at: null,
    last_error: null,
    is_running: false,
    interval_minutes: 15,
    reconcile_interval_hours: 24,
  });
  vi.mocked(api.getCacheStats).mockResolvedValue({
    total_bytes: 1024,
    max_bytes: 2048,
    item_count: 1,
  });
  vi.mocked(api.getOcrStatus).mockResolvedValue({
    enabled: true,
    pending: 0,
    done: 1,
    skipped: 0,
    failed: 0,
    with_text: 0,
    total_photos: 1,
  });
  vi.mocked(api.getIndexStatus).mockResolvedValue({
    model_version: "test-model",
    index_video_thumbnails: true,
    counts: { photo: {}, video: {}, videos_with_thumbnails_skipped: 0 },
  });
  vi.mocked(api.getPlacesStatus).mockResolvedValue({
    geotagged_total: 0,
    resolved: 0,
    pending: 0,
    distinct_places: 0,
  });
  vi.mocked(api.listPairedDevices).mockResolvedValue(
    options.includePublicUrl
      ? { devices: [], public_url: options.publicUrl ?? null }
      : { devices: [] }
  );
}

function installScannerMocks(options: { codes?: Array<{ rawValue: string }> } = {}) {
  const stopTrack = vi.fn();
  const stream = {
    getTracks: () => [{ stop: stopTrack }],
  } as unknown as MediaStream;
  const getUserMedia = vi.fn(async () => stream);
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia },
  });
  const detectMock = vi.fn(async () => options.codes ?? []);
  class MockBarcodeDetector {
    detect = detectMock;
    constructor(_options?: { formats?: string[] }) {}
  }
  vi.stubGlobal("BarcodeDetector", MockBarcodeDetector);
  return { stopTrack, stream, getUserMedia, detectMock };
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.onAuthRequired).mockReturnValue(() => undefined);
  vi.mocked(api.getPairingSession).mockResolvedValue({
    authenticated: false,
    mode: "unauthenticated",
    device: null,
  });
  vi.mocked(api.logoutPairing).mockResolvedValue({ logged_out: true, revoked_device_id: null });
  vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
  vi.mocked(api.listSearchTags).mockResolvedValue({ tags: [] });
  vi.mocked(api.listSearchPlaces).mockResolvedValue({ places: [] });
  vi.mocked(api.listMediaYears).mockResolvedValue({ years: [] });
  vi.mocked(api.listMemories).mockResolvedValue({
    month: 1,
    day: 1,
    items: [],
    years: [],
  });
  vi.mocked(api.searchMedia).mockResolvedValue({
    results: [],
    total: 0,
    limit: 60,
    offset: 0,
    parsed: {
      raw_query: "",
      person_names: [],
      date_from: null,
      date_to: null,
      semantic_text: "",
    },
  });
  vi.mocked(api.getMediaDetail).mockResolvedValue(makeMediaDetail());
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  restoreNavigatorProperty("clipboard", originalClipboardDescriptor);
  restoreNavigatorProperty("mediaDevices", originalMediaDevicesDescriptor);
  restoreNavigatorProperty("userAgent", originalUserAgentDescriptor);
  window.history.replaceState(null, "", "/");
});

describe("QR pairing utilities", () => {
  it("builds an SVG model with a quiet zone and non-empty module path", () => {
    const model = buildQrSvgModel("https://hub.example.test/#pair=123456");
    expect(model.size).toBeGreaterThan(25);
    expect(model.path.length).toBeGreaterThan(0);
    expect(model.path).toContain("M4 4h1v1h-1z");
    expect(model.path).toMatch(/^M\d+ \d+h1v1h-1z/);
    expect(model.path).not.toMatch(/NaN|undefined/);
  });

  it("parses bare PINs, hash fragments, full URLs, and JSON payloads", () => {
    expect(parsePairingQrValue("123456")).toBe("123456");
    expect(parsePairingQrValue("  123456  ")).toBe("123456");
    expect(parsePairingQrValue("#pair=654321")).toBe("654321");
    expect(parsePairingQrValue("https://hub.example.test/#pair=654321")).toBe("654321");
    expect(parsePairingQrValue("https://hub.example.test/path?x=1#pair=222333")).toBe("222333");
    expect(
      parsePairingQrValue('{"pin":"333444","hub_url":"https://hub.example.test"}')
    ).toBe("333444");
  });

  it("rejects values without a valid 6-digit PIN", () => {
    const invalidValues = [
      "",
      "   ",
      "12345",
      "1234567",
      "abcdef",
      "https://hub.example.test/",
      "https://hub.example.test/#other=123456",
      "#pair=12345",
      '{"pin":"12345"}',
      '{"pin":123456}',
      "{not-json",
      "hello world",
    ];
    for (const value of invalidValues) {
      expect(parsePairingQrValue(value)).toBeNull();
    }
  });

  it("suggests a device name from the user agent", () => {
    expect(suggestDeviceName("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)")).toBe("iPad");
    expect(
      suggestDeviceName("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)")
    ).toBe("iPhone");
    expect(suggestDeviceName("Mozilla/5.0 (Linux; Android 14; Pixel 8)")).toBe("Android Phone");
    expect(suggestDeviceName("Mozilla/5.0 (X11; Linux x86_64)")).toBe("Mobile Browser");
  });
});

describe("SettingsPage QR pairing", () => {
  it("prefills Hub URL from public_url, renders an SVG QR, and copies pair_url", async () => {
    const expiresAt = new Date(Date.now() + 300_000).toISOString();
    mockSettingsBase({ includePublicUrl: true, publicUrl: "https://hub.example.test" });
    vi.mocked(api.createPairingPin).mockResolvedValue({
      pin: "482913",
      expires_at: expiresAt,
      pair_url: "https://hub.example.test/#pair=482913",
      qr_payload: {
        hub_url: "https://hub.example.test",
        pin: "482913",
        expires_at: expiresAt,
      },
    });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    render(<SettingsPage />);

    const hubInput = (await screen.findByLabelText(/Hub URL for QR/i)) as HTMLInputElement;
    await waitFor(() => {
      expect(hubInput.value).toBe("https://hub.example.test");
    });

    fireEvent.change(hubInput, { target: { value: "https://phone.example.test" } });
    fireEvent.click(screen.getByRole("button", { name: /Generate pairing PIN/i }));

    await waitFor(() => {
      expect(api.createPairingPin).toHaveBeenCalledWith("https://phone.example.test");
    });

    const qr = await screen.findByRole("img", { name: "Pairing QR code" });
    expect(qr.tagName.toLowerCase()).toBe("svg");
    expect(qr).toHaveAttribute("viewBox");
    expect(qr).toHaveClass("pairing-qr-svg");
    expect(qr.querySelector("rect")).toHaveAttribute("fill", "#ffffff");
    const path = qr.querySelector("path");
    expect(path?.getAttribute("d") ?? "").toMatch(/^M/);
    expect(path?.getAttribute("fill")).toBe("#0f1117");

    const pairUrl = "https://hub.example.test/#pair=482913";
    expect(screen.getByText(pairUrl)).toBeInTheDocument();
    expect(screen.getByText("482913")).toBeInTheDocument();
    expect(screen.getByText(/Expires in/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Copy link/i }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(pairUrl);
    });
    expect(await screen.findByRole("button", { name: "Copied!" })).toBeInTheDocument();
  });

  it("falls back to the current origin and derived pair URL when optional fields are missing", async () => {
    const expiresAt = new Date(Date.now() + 300_000).toISOString();
    mockSettingsBase();
    vi.mocked(api.createPairingPin).mockResolvedValue({
      pin: "482913",
      expires_at: expiresAt,
      qr_payload: {
        hub_url: "https://fallback.example.test/",
        pin: "482913",
        expires_at: expiresAt,
      },
    });

    render(<SettingsPage />);

    const hubInput = (await screen.findByLabelText(/Hub URL for QR/i)) as HTMLInputElement;
    await waitFor(() => {
      expect(hubInput.value).toBe(window.location.origin);
    });

    fireEvent.click(screen.getByRole("button", { name: /Generate pairing PIN/i }));
    await waitFor(() => {
      expect(api.createPairingPin).toHaveBeenCalledWith(window.location.origin);
    });

    expect(await screen.findByRole("img", { name: "Pairing QR code" })).toBeInTheDocument();
    expect(
      await screen.findByText("https://fallback.example.test/#pair=482913")
    ).toBeInTheDocument();
  });
});

describe("App pairing gate deep links, scanner, and cache wipe", () => {
  it("loads a #pair deep link without auto-submitting and strips the hash", async () => {
    mockUserAgent(
      "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
    );
    window.history.replaceState(null, "", "/#pair=482913");
    const replaceStateSpy = vi.spyOn(window.history, "replaceState");
    vi.mocked(api.exchangePairingPin).mockReturnValue(
      new Promise<{ token: string; device: api.PairedDevice }>(() => undefined)
    );

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Pair this device/i)).toBeInTheDocument();
    expect(window.location.hash).toBe("");
    expect(replaceStateSpy).toHaveBeenCalled();

    const pinInput = screen.getByLabelText(/6-digit pairing PIN/i) as HTMLInputElement;
    const nameInput = screen.getByLabelText(/Device name/i) as HTMLInputElement;
    expect(pinInput.value).toBe("482913");
    expect(nameInput.value).toBe("iPhone");
    expect(screen.getByText(/Pairing PIN loaded from QR code/i)).toBeInTheDocument();
    expect(api.exchangePairingPin).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /Pair device/i }));
    await waitFor(() => {
      expect(api.exchangePairingPin).toHaveBeenCalledWith("482913", "iPhone");
    });
  });

  it("clears pph-* shell caches on unpair while leaving unrelated caches intact", async () => {
    vi.mocked(api.getPairingSession).mockResolvedValue({
      authenticated: true,
      mode: "paired",
      device: {
        id: 1,
        name: "Test Phone",
        created_at: "2024-06-01T10:00:00+00:00",
        last_used_at: null,
        revoked_at: null,
        active: true,
      },
    });
    const deletedKeys: string[] = [];
    const cacheMock = {
      keys: vi.fn(async () => ["pph-shell-v1", "pph-legacy", "unrelated-cache"]),
      delete: vi.fn(async (key: string) => {
        deletedKeys.push(key);
        return true;
      }),
    };
    vi.stubGlobal("caches", cacheMock);
    vi.mocked(api.logoutPairing).mockResolvedValue({ logged_out: true, revoked_device_id: 1 });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByRole("button", { name: /Unpair/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Unpair/i }));

    expect(await screen.findByText(/Pair this device/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(cacheMock.keys).toHaveBeenCalled();
    });
    expect(cacheMock.delete).toHaveBeenCalledWith("pph-shell-v1");
    expect(cacheMock.delete).toHaveBeenCalledWith("pph-legacy");
    expect(cacheMock.delete).not.toHaveBeenCalledWith("unrelated-cache");
    expect(deletedKeys.sort()).toEqual(["pph-legacy", "pph-shell-v1"]);
  });

  it("hides the QR scanner button when BarcodeDetector is unavailable", async () => {
    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Pair this device/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Scan QR code/i })).not.toBeInTheDocument();
  });

  it("scans a pairing QR code, fills the PIN, and stops camera tracks", async () => {
    const { stopTrack } = installScannerMocks({
      codes: [{ rawValue: "https://hub.example.test/#pair=739104" }],
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Pair this device/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Scan QR code/i }));

    await waitFor(() => {
      expect(stopTrack).toHaveBeenCalled();
    });
    const pinInput = screen.getByLabelText(/6-digit pairing PIN/i) as HTMLInputElement;
    expect(pinInput.value).toBe("739104");
    expect(screen.getByText(/Pairing PIN loaded from QR code/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Cancel scan/i })).not.toBeInTheDocument();
  });

  it("stops camera tracks when scanning is cancelled", async () => {
    const { stopTrack, getUserMedia } = installScannerMocks({ codes: [] });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Pair this device/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Scan QR code/i }));

    const cancelButton = await screen.findByRole("button", { name: /Cancel scan/i });
    await waitFor(() => {
      expect(getUserMedia).toHaveBeenCalled();
    });
    expect(stopTrack).not.toHaveBeenCalled();

    fireEvent.click(cancelButton);
    await waitFor(() => {
      expect(stopTrack).toHaveBeenCalled();
    });
    expect(await screen.findByRole("button", { name: /Scan QR code/i })).toBeInTheDocument();
  });
});

describe("Lightbox swipe gestures", () => {
  function renderLightbox() {
    const onClose = vi.fn();
    const onNavigate = vi.fn();
    render(
      <Lightbox
        mediaUid="m-1"
        items={[{ uid: "m-1" }, { uid: "m-2" }]}
        onNavigate={onNavigate}
        people={[]}
        onClose={onClose}
      />
    );
    return { onClose, onNavigate };
  }

  async function getStage() {
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("sample-photo.jpg");
    await waitFor(() => {
      expect(dialog.querySelector(".lightbox-stage")).not.toBeNull();
    });
    return dialog.querySelector(".lightbox-stage") as HTMLElement;
  }

  it("closes on a vertical swipe-down but ignores small drags", async () => {
    const { onClose, onNavigate } = renderLightbox();
    const stage = await getStage();

    fireEvent.touchStart(stage, { touches: [{ clientX: 100, clientY: 100 }] });
    fireEvent.touchEnd(stage, { changedTouches: [{ clientX: 106, clientY: 140 }] });
    expect(onClose).not.toHaveBeenCalled();
    expect(onNavigate).not.toHaveBeenCalled();

    fireEvent.touchStart(stage, { touches: [{ clientX: 100, clientY: 100 }] });
    fireEvent.touchEnd(stage, { changedTouches: [{ clientX: 110, clientY: 210 }] });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("navigates to the next item on a horizontal left swipe without closing", async () => {
    const { onClose, onNavigate } = renderLightbox();
    const stage = await getStage();

    fireEvent.touchStart(stage, { touches: [{ clientX: 200, clientY: 100 }] });
    fireEvent.touchEnd(stage, { changedTouches: [{ clientX: 120, clientY: 110 }] });

    expect(onNavigate).toHaveBeenCalledWith("m-2");
    expect(onClose).not.toHaveBeenCalled();
  });
});
