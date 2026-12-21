import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as api from "../api/client";
import { SettingsPage } from "../pages/SettingsPage";

vi.mock("../api/client");

describe("SettingsPage", () => {
  it("shows sync state/errors, triggers sync, displays live PIN countdown, and revokes devices", async () => {
    const expiresAt = new Date(Date.now() + 295_000).toISOString();
    vi.mocked(api.getAuthStatus).mockResolvedValue({
      authenticated: true,
      account_email: "family@proton.me",
      mode: "keyring",
    });
    vi.mocked(api.getSyncStatus).mockResolvedValue({
      source_key: "proton",
      cursor: null,
      last_sync_at: "2024-06-01T10:00:00+00:00",
      last_full_sync_at: "2024-06-01T09:00:00+00:00",
      last_error: "network timeout",
      is_running: false,
      interval_minutes: 15,
      reconcile_interval_hours: 24,
    });
    vi.mocked(api.getCacheStats).mockResolvedValue({
      total_bytes: 1024 * 1024,
      max_bytes: 2 * 1024 ** 3,
      item_count: 3,
    });
    vi.mocked(api.getOcrStatus).mockResolvedValue({
      enabled: true,
      pending: 5,
      done: 10,
      skipped: 2,
      failed: 0,
      with_text: 4,
      total_photos: 15,
    });
    vi.mocked(api.runOcr).mockResolvedValue({
      ocr: { processed: 5, with_text: 2, embedded: 2, failed: 0 },
      status: { pending: 0, done: 15, skipped: 2, failed: 0, with_text: 6, total_photos: 15 },
    });
    vi.mocked(api.listPairedDevices).mockResolvedValue({
      devices: [
        {
          id: 4,
          name: "Living Room TV",
          created_at: "2024-06-01T10:00:00+00:00",
          last_used_at: "2024-06-02T10:00:00+00:00",
          revoked_at: null,
          active: true,
        },
      ],
    });
    vi.mocked(api.runSync).mockResolvedValue({
      sync: {
        status: "completed",
        synced_count: 2,
        deleted_count: 0,
        error: null,
        mode: "incremental",
      },
      index: { indexed: 2, skipped: 0, failed: 0, clustered: 0 },
      events_count: 1,
    });
    vi.mocked(api.createPairingPin).mockResolvedValue({
      pin: "482913",
      expires_at: expiresAt,
      qr_payload: {
        hub_url: "http://127.0.0.1:8787",
        pin: "482913",
        expires_at: expiresAt,
      },
    });
    vi.mocked(api.revokePairedDevice).mockResolvedValue({ revoked: true, id: 4 });

    render(<SettingsPage />);

    expect(await screen.findByText(/family@proton\.me/i)).toBeInTheDocument();
    expect(screen.getByText(/Living Room TV/i)).toBeInTheDocument();
    expect(screen.getByText(/Last sync error: network timeout/i)).toBeInTheDocument();
    expect(screen.getByText(/^Idle$/i)).toBeInTheDocument();
    expect(screen.getByText(/Last full reconcile:/i)).toBeInTheDocument();
    expect(screen.getByText(/Auto reconcile every 24h/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Sync now/i }));
    await waitFor(() => {
      expect(api.runSync).toHaveBeenCalledWith({ full: false });
    });

    fireEvent.click(screen.getByRole("button", { name: /Full reconcile/i }));
    await waitFor(() => {
      expect(api.runSync).toHaveBeenCalledWith({ full: true });
    });

    expect(await screen.findByText(/10 \/ 15/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Run OCR batch/i }));
    await waitFor(() => {
      expect(api.runOcr).toHaveBeenCalledWith(100);
    });

    fireEvent.click(screen.getByRole("button", { name: /Generate pairing PIN/i }));
    expect(await screen.findByText("482913")).toBeInTheDocument();
    expect(await screen.findByText(/Expires in 04:5\d/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Revoke/i }));
    await waitFor(() => {
      expect(api.revokePairedDevice).toHaveBeenCalledWith(4);
    });
  });

  it("displays running sync indicator when is_running is true", async () => {
    vi.mocked(api.getAuthStatus).mockResolvedValue({
      authenticated: false,
      account_email: null,
      mode: "keyring",
    });
    vi.mocked(api.getSyncStatus).mockResolvedValue({
      source_key: "proton",
      cursor: "v1|abc",
      last_sync_at: null,
      last_full_sync_at: null,
      last_error: null,
      is_running: true,
      interval_minutes: 15,
      reconcile_interval_hours: 24,
    });
    vi.mocked(api.getCacheStats).mockResolvedValue({
      total_bytes: 0,
      max_bytes: 2 * 1024 ** 3,
      item_count: 0,
    });
    vi.mocked(api.listPairedDevices).mockResolvedValue({ devices: [] });

    render(<SettingsPage />);
    expect(await screen.findByText(/Syncing in progress/i)).toBeInTheDocument();
  });

  it("disables Sync now when unauthenticated and renders missing-keyring hint", async () => {
    vi.mocked(api.getAuthStatus).mockResolvedValue({
      authenticated: false,
      account_email: null,
      mode: "keyring",
      keyring_available: false,
      keyring_hint: "OS keyring tool 'secret-tool' is not installed.",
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
      total_bytes: 0,
      max_bytes: 2 * 1024 ** 3,
      item_count: 0,
    });
    vi.mocked(api.listPairedDevices).mockResolvedValue({ devices: [] });

    render(<SettingsPage />);
    expect(await screen.findByText(/secret-tool/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sync now/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Full reconcile/i })).toBeDisabled();
    expect(screen.getByText(/Sign in with Proton first before syncing/i)).toBeInTheDocument();
    expect(screen.getByText(/Last full reconcile: Never/i)).toBeInTheDocument();
  });
});
