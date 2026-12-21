import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const device = {
  id: 1,
  name: "Phone",
  created_at: "2024-06-01T10:00:00+00:00",
  last_used_at: null,
  revoked_at: null,
  active: true,
};

const sampleItem = {
  id: 1,
  uid: "m-1",
  media_type: "photo" as const,
  filename: "beach.jpg",
  mime_type: "image/jpeg",
  size_bytes: 1024,
  width: 100,
  height: 100,
  captured_at: "2024-06-01T10:00:00+00:00",
  thumbnail_url: "/api/v1/media/m-1/thumbnail",
  original_url: "/api/v1/media/m-1/original",
  thumbnail_variant: "type2",
  indexed_status: "indexed",
};

describe("LAN cookie pairing flow", () => {
  afterEach(() => {
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it("checks session, shows PIN gate, pairs via cookie flow, and unpairs through logout without query tokens", async () => {
    let cookiePresent = false;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/api/v1/pairing/session")) {
        return jsonResponse({
          authenticated: cookiePresent,
          mode: cookiePresent ? "paired" : "unauthenticated",
          device: cookiePresent ? device : null,
        });
      }
      if (url.includes("/api/v1/pairing/exchange")) {
        expect(init?.method).toBe("POST");
        const body = JSON.parse(String(init?.body ?? "{}")) as {
          pin: string;
          device_name: string;
        };
        expect(body).toEqual({ pin: "654321", device_name: "Phone" });
        cookiePresent = true;
        return jsonResponse({ token: "paired-cookie-token", device });
      }
      if (url.includes("/api/v1/pairing/logout")) {
        expect(init?.method).toBe("POST");
        cookiePresent = false;
        return jsonResponse({ logged_out: true, revoked_device_id: 1 });
      }
      if (!cookiePresent) {
        return jsonResponse({ detail: "Valid Pairing Token required" }, 401);
      }
      if (url.includes("/api/v1/people")) {
        return jsonResponse({ people: [], unnamed_clusters: [] });
      }
      return jsonResponse({
        results: [sampleItem],
        total: 1,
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
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Pair this device/i)).toBeInTheDocument();

    const pinInput = screen.getByLabelText(/6-digit pairing PIN/i);
    const nameInput = screen.getByLabelText(/Device name/i);
    fireEvent.change(pinInput, { target: { value: "654321" } });
    fireEvent.change(nameInput, { target: { value: "Phone" } });
    fireEvent.click(screen.getByRole("button", { name: /Pair device/i }));

    expect(await screen.findByRole("searchbox")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Unpair/i })).toBeInTheDocument();
    const thumbnail = await screen.findByAltText("beach.jpg");
    expect(thumbnail).toHaveAttribute("src", "/api/v1/media/m-1/thumbnail");
    expect(window.localStorage.getItem("pph_pairing_token")).toBeNull();

    expect(fetchMock).toHaveBeenCalled();
    for (const [input, init] of fetchMock.mock.calls) {
      expect(String(input)).not.toContain("token=");
      expect(init?.credentials).toBe("same-origin");
      const headers = (init?.headers ?? {}) as Record<string, string>;
      expect(Object.keys(headers).some((key) => key.toLowerCase() === "authorization")).toBe(false);
    }

    fireEvent.click(screen.getByRole("button", { name: /Unpair/i }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([input]) =>
          String(input).includes("/api/v1/pairing/logout")
        )
      ).toBe(true);
    });
    expect(await screen.findByText(/Pair this device/i)).toBeInTheDocument();
  });

  it("restores a paired browser session from /pairing/session without adding media query tokens", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/pairing/session")) {
        return jsonResponse({ authenticated: true, mode: "paired", device });
      }
      if (url.includes("/api/v1/people")) {
        return jsonResponse({ people: [], unnamed_clusters: [] });
      }
      return jsonResponse({
        results: [sampleItem],
        total: 1,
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
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByRole("searchbox")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Unpair/i })).toBeInTheDocument();
    expect(screen.queryByText(/Pair this device/i)).not.toBeInTheDocument();
    const thumbnail = await screen.findByAltText("beach.jpg");
    expect(thumbnail).toHaveAttribute("src", "/api/v1/media/m-1/thumbnail");
    expect(
      fetchMock.mock.calls.some(([input]) =>
        String(input).includes("/api/v1/pairing/session")
      )
    ).toBe(true);
    for (const [input, init] of fetchMock.mock.calls) {
      expect(String(input)).not.toContain("token=");
      expect(init?.credentials).toBe("same-origin");
    }
  });
});
