import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api/client";
import { Lightbox } from "../components/Lightbox";
import { PeoplePage } from "../pages/PeoplePage";
import { SettingsPage } from "../pages/SettingsPage";
import { TimelinePage } from "../pages/TimelinePage";

vi.mock("../api/client");

function makeItem(
  id: number,
  filename: string,
  overrides: Partial<api.MediaItem> = {}
): api.MediaItem {
  return {
    id,
    uid: `m-${id}`,
    media_type: "photo",
    filename,
    mime_type: "image/jpeg",
    size_bytes: 1024,
    width: 640,
    height: 480,
    captured_at: "2024-06-10T12:00:00+00:00",
    thumbnail_url: `/api/v1/media/m-${id}/thumbnail`,
    original_url: `/api/v1/media/m-${id}/original`,
    thumbnail_variant: "type1",
    indexed_status: "indexed",
    ...overrides,
  };
}

function makeParsed(overrides: Partial<api.ParsedQuery> = {}): api.ParsedQuery {
  return {
    raw_query: "",
    person_names: [],
    date_from: null,
    date_to: null,
    semantic_text: "",
    ...overrides,
  };
}

function emptySearchResponse(): api.SearchResponse {
  return {
    results: [],
    total: 0,
    limit: 60,
    offset: 0,
    parsed: makeParsed(),
  };
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.getOriginalDownloadUrl).mockImplementation((originalUrl) => {
    const separator = originalUrl.includes("?") ? "&" : "?";
    return `${originalUrl}${separator}download=1`;
  });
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
  vi.mocked(api.searchMedia).mockResolvedValue(emptySearchResponse());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("getOriginalDownloadUrl and getCompatibleVideoUrl helpers", () => {
  it("appends download=1 safely with or without an existing query string", async () => {
    const actualClient = await vi.importActual<typeof import("../api/client")>(
      "../api/client"
    );
    expect(actualClient.getOriginalDownloadUrl("/api/v1/media/m-1/original")).toBe(
      "/api/v1/media/m-1/original?download=1"
    );
    expect(
      actualClient.getOriginalDownloadUrl("/api/v1/media/m-1/original?foo=bar")
    ).toBe("/api/v1/media/m-1/original?foo=bar&download=1");
    expect(
      actualClient.getOriginalDownloadUrl("/api/v1/media/m-1/original?download=0#frag")
    ).toBe("/api/v1/media/m-1/original?download=1#frag");
    expect(actualClient.getCompatibleVideoUrl("/api/v1/media/m-1/original")).toBe(
      "/api/v1/media/m-1/original?transcode=h264"
    );
    expect(
      actualClient.getCompatibleVideoUrl("/api/v1/media/m-1/original?foo=bar#frag")
    ).toBe("/api/v1/media/m-1/original?foo=bar&transcode=h264#frag");
  });
});

describe("Timeline daily-driver discovery", () => {
  it("renders the On This Day memories strip on the unfiltered Timeline and navigates across memories in the Lightbox", async () => {
    const memoryItem = makeItem(201, "harbor.jpg", {
      captured_at: "2023-08-14T10:00:00+00:00",
    });
    const secondMemoryItem = makeItem(202, "lanterns.jpg", {
      captured_at: "2022-08-14T20:00:00+00:00",
    });
    vi.mocked(api.listMemories).mockResolvedValue({
      month: 8,
      day: 14,
      items: [memoryItem, secondMemoryItem],
      years: [2023, 2022],
    });
    vi.mocked(api.getMediaDetail).mockImplementation(async (uid) => ({
      ...(uid === "m-202" ? secondMemoryItem : memoryItem),
      faces: [],
      place_label: uid === "m-202" ? "Old Town, Fjordland" : "Lakeside, Fjordland",
    }));

    render(<TimelinePage />);

    expect(await screen.findByText("On This Day")).toBeInTheDocument();
    const searchbox = screen.getByRole("searchbox");
    fireEvent.change(searchbox, { target: { value: "forest" } });
    fireEvent.submit(searchbox.closest("form")!);
    await waitFor(() => {
      expect(screen.queryByText("On This Day")).not.toBeInTheDocument();
    });

    fireEvent.change(searchbox, { target: { value: "" } });
    fireEvent.submit(searchbox.closest("form")!);
    expect(await screen.findByText("On This Day")).toBeInTheDocument();

    const memoryButton = await screen.findByRole("button", {
      name: /harbor\.jpg.*2023/i,
    });
    fireEvent.click(memoryButton);

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Place: Lakeside, Fjordland")).toBeInTheDocument();
    expect(within(dialog).getByText("1 / 2")).toBeInTheDocument();
    await waitFor(() => {
      expect(api.getMediaDetail).toHaveBeenCalledWith("m-201");
    });

    fireEvent.click(within(dialog).getByRole("button", { name: /Next →/i }));
    expect(within(dialog).getByText("2 / 2")).toBeInTheDocument();
    expect(await within(dialog).findByText("Place: Old Town, Fjordland")).toBeInTheDocument();
    await waitFor(() => {
      expect(api.getMediaDetail).toHaveBeenCalledWith("m-202");
    });
  });

  it("shows the Year quick-jump rail and sticky month headers chronologically, but keeps semantic results flat", async () => {
    const decemberItem = makeItem(1, "winter.jpg", {
      captured_at: "2024-12-05T12:00:00+00:00",
    });
    const novemberItem = makeItem(2, "autumn.jpg", {
      captured_at: "2024-11-02T12:00:00+00:00",
    });
    const olderItem = makeItem(3, "older.jpg", {
      captured_at: "2023-06-10T12:00:00+00:00",
    });
    const relevanceFirst = makeItem(4, "relevance-first.jpg", {
      captured_at: "2024-12-05T12:00:00+00:00",
    });
    const relevanceSecond = makeItem(5, "relevance-second.jpg", {
      captured_at: "2024-11-02T12:00:00+00:00",
    });

    vi.mocked(api.listMediaYears).mockResolvedValue({
      years: [
        { year: 2024, count: 12 },
        { year: 2023, count: 8 },
      ],
    });
    vi.mocked(api.searchMedia).mockImplementation(async (params) => {
      if (params.q && params.q.trim()) {
        return {
          results: [relevanceFirst, relevanceSecond],
          total: 2,
          limit: 60,
          offset: 0,
          parsed: makeParsed({ raw_query: params.q, semantic_text: params.q.trim() }),
        };
      }
      if (params.date_from?.startsWith("2023")) {
        return {
          results: [olderItem],
          total: 1,
          limit: 60,
          offset: 0,
          parsed: makeParsed({
            date_from: "2023-01-01T00:00:00+00:00",
            date_to: "2023-12-31T23:59:59+00:00",
          }),
        };
      }
      return {
        results: [decemberItem, novemberItem],
        total: 2,
        limit: 60,
        offset: 0,
        parsed: makeParsed(),
      };
    });

    render(<TimelinePage />);

    const yearRail = await screen.findByRole("group", { name: /Year quick-jump/i });
    const decemberHeading = await screen.findByRole("heading", { name: "December 2024" });
    expect(decemberHeading).toHaveClass("sticky-month-header");
    expect(screen.getByRole("heading", { name: "November 2024" })).toBeInTheDocument();
    expect(within(yearRail).getByRole("button", { name: "All" })).toHaveAttribute(
      "aria-pressed",
      "true"
    );
    expect(
      within(yearRail).getByRole("button", { name: /2024 \(12\)/i })
    ).toBeInTheDocument();

    fireEvent.click(within(yearRail).getByRole("button", { name: /2023 \(8\)/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenLastCalledWith(
        expect.objectContaining({
          date_from: "2023-01-01",
          date_to: "2023-12-31",
        })
      );
    });
    expect(await screen.findByRole("heading", { name: "June 2023" })).toBeInTheDocument();
    expect(within(yearRail).getByRole("button", { name: /2023 \(8\)/i })).toHaveAttribute(
      "aria-pressed",
      "true"
    );

    fireEvent.click(within(yearRail).getByRole("button", { name: /2023 \(8\)/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenLastCalledWith(
        expect.objectContaining({ date_from: undefined, date_to: undefined })
      );
    });
    await waitFor(() => {
      expect(within(yearRail).getByRole("button", { name: "All" })).toHaveAttribute(
        "aria-pressed",
        "true"
      );
    });

    const searchbox = screen.getByRole("searchbox");
    fireEvent.change(searchbox, { target: { value: "golden sunset" } });
    fireEvent.submit(searchbox.closest("form")!);
    expect(
      await screen.findByRole("button", { name: /relevance-first\.jpg/i })
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "December 2024" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "November 2024" })).not.toBeInTheDocument();
    const semanticCards = screen.getAllByRole("button", {
      name: /relevance-(first|second)\.jpg/i,
    });
    expect(semanticCards.map((card) => card.getAttribute("aria-label"))).toEqual([
      "relevance-first.jpg",
      "relevance-second.jpg",
    ]);
  });

  it("renders foldable Place chips, parsed Place hints, and serializes place into Smart Collections", async () => {
    const places: api.SearchPlaceCount[] = [
      { label: "Lakeside, Fjordland", city: "Lakeside", country: "Fjordland", count: 12 },
      { label: "Lake City, Fjordland", city: "Lake City", country: "Fjordland", count: 9 },
      { label: "Fjordland", city: null, country: "Fjordland", count: 5 },
      ...Array.from({ length: 7 }, (_, index) => ({
        label: `Town ${index + 1}, Exampleland`,
        city: `Town ${index + 1}`,
        country: "Exampleland",
        count: 2,
      })),
    ];
    vi.mocked(api.listSearchPlaces).mockResolvedValue({ places });
    vi.mocked(api.searchMedia).mockImplementation(async (params) => {
      const parsed = makeParsed();
      if (params.place) {
        parsed.place_contains = params.place;
      }
      return {
        results: [],
        total: 0,
        limit: 60,
        offset: 0,
        parsed,
      };
    });
    vi.mocked(api.createCollection).mockImplementation(async (payload) => ({
      id: 5,
      name: payload.name,
      kind: "smart",
      smart_query: payload.smart_query ?? null,
      created_at: "2024-06-10T00:00:00+00:00",
      updated_at: "2024-06-10T00:00:00+00:00",
    }));

    render(<TimelinePage />);

    expect(
      await screen.findByRole("button", { name: /Lakeside, Fjordland \(12\)/i })
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Town 6, Exampleland/i })
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /\+2 more places/i }));
    expect(
      screen.getByRole("button", { name: /Town 6, Exampleland \(2\)/i })
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Lakeside, Fjordland \(12\)/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenLastCalledWith(
        expect.objectContaining({ place: "Lakeside, Fjordland" })
      );
    });
    expect(await screen.findByText("Place: Lakeside, Fjordland")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save as Smart Collection/i }));
    expect(await screen.findByText('place:"Lakeside, Fjordland"')).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Cancel$/i }));

    fireEvent.click(screen.getByRole("button", { name: /^Fjordland \(5\)$/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenLastCalledWith(
        expect.objectContaining({ place: "Fjordland" })
      );
    });
    expect(await screen.findByText("Place: Fjordland")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save as Smart Collection/i }));
    expect(await screen.findByText("place:Fjordland")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Cancel$/i }));

    fireEvent.click(screen.getByRole("button", { name: /Lake City, Fjordland \(9\)/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenLastCalledWith(
        expect.objectContaining({ place: "Lake City, Fjordland" })
      );
    });
    expect(await screen.findByText("Place: Lake City, Fjordland")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save as Smart Collection/i }));
    expect(await screen.findByText('place:"Lake City, Fjordland"')).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Save$/i }));
    await waitFor(() => {
      expect(api.createCollection).toHaveBeenCalledWith({
        name: expect.any(String),
        kind: "smart",
        smart_query: 'place:"Lake City, Fjordland"',
      });
    });
    expect(await screen.findByText(/Saved Smart Collection/i)).toBeInTheDocument();
  });
});

describe("Timeline infinite scroll", () => {
  it("falls back to the manual Load more button when IntersectionObserver is unavailable", async () => {
    vi.stubGlobal("IntersectionObserver", undefined);
    const first = makeItem(1, "first.jpg");
    const second = makeItem(2, "second.jpg");
    vi.mocked(api.searchMedia).mockImplementation(async (params) => {
      if (params.offset === 1) {
        return {
          results: [second],
          total: 2,
          limit: 60,
          offset: 1,
          parsed: makeParsed(),
        };
      }
      return {
        results: [first],
        total: 2,
        limit: 60,
        offset: 0,
        parsed: makeParsed(),
      };
    });

    render(<TimelinePage />);

    expect(await screen.findByRole("button", { name: /first\.jpg/i })).toBeInTheDocument();
    const loadMore = screen.getByRole("button", { name: /Load more \(1 \/ 2\)/i });
    expect(api.searchMedia).toHaveBeenCalledTimes(1);

    fireEvent.click(loadMore);
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenLastCalledWith(
        expect.objectContaining({ offset: 1 })
      );
    });
    expect(await screen.findByRole("button", { name: /second\.jpg/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Load more/i })).not.toBeInTheDocument();
  });

  it("appends pages with IntersectionObserver without duplicating concurrent requests", async () => {
    let observerCallback: IntersectionObserverCallback | null = null;
    const observe = vi.fn();
    const disconnect = vi.fn();
    class MockIntersectionObserver {
      root = null;
      rootMargin = "";
      thresholds = [];
      constructor(callback: IntersectionObserverCallback) {
        observerCallback = callback;
      }
      observe = observe;
      unobserve = vi.fn();
      disconnect = disconnect;
      takeRecords = vi.fn(() => []);
    }
    vi.stubGlobal(
      "IntersectionObserver",
      MockIntersectionObserver as unknown as typeof IntersectionObserver
    );

    const first = makeItem(1, "first.jpg");
    let resolveAppend!: (value: api.SearchResponse) => void;
    vi.mocked(api.searchMedia).mockImplementation((params) => {
      if (params.offset === 1) {
        return new Promise<api.SearchResponse>((resolve) => {
          resolveAppend = resolve;
        });
      }
      return Promise.resolve({
        results: [first],
        total: 3,
        limit: 60,
        offset: 0,
        parsed: makeParsed(),
      });
    });

    render(<TimelinePage />);
    expect(await screen.findByRole("button", { name: /first\.jpg/i })).toBeInTheDocument();
    await waitFor(() => expect(observe).toHaveBeenCalled());

    const trigger = () => {
      act(() => {
        observerCallback?.(
          [{ isIntersecting: true } as IntersectionObserverEntry],
          {} as IntersectionObserver
        );
      });
    };
    trigger();
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith(
        expect.objectContaining({ offset: 1 })
      );
    });
    expect(api.searchMedia).toHaveBeenCalledTimes(2);
    trigger();
    expect(api.searchMedia).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveAppend({
        results: [makeItem(2, "second.jpg"), makeItem(3, "third.jpg")],
        total: 3,
        limit: 60,
        offset: 1,
        parsed: makeParsed(),
      });
    });
    expect(await screen.findByRole("button", { name: /second\.jpg/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /third\.jpg/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Load more/i })).not.toBeInTheDocument();
  });

  it("stops IntersectionObserver auto-retries after append failure until Load more is clicked", async () => {
    const observe = vi.fn();
    class MockIntersectionObserver {
      root = null;
      rootMargin = "";
      thresholds = [];
      constructor(callback: IntersectionObserverCallback) {
        callback([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver);
      }
      observe = observe;
      unobserve = vi.fn();
      disconnect = vi.fn();
      takeRecords = vi.fn(() => []);
    }
    vi.stubGlobal(
      "IntersectionObserver",
      MockIntersectionObserver as unknown as typeof IntersectionObserver
    );

    let failAppend = true;
    vi.mocked(api.searchMedia).mockImplementation(async (params) => {
      if (params.offset === 1) {
        if (failAppend) {
          failAppend = false;
          throw new Error("Transient append error");
        }
        return {
          results: [makeItem(2, "recovered.jpg")],
          total: 2,
          limit: 60,
          offset: 1,
          parsed: makeParsed(),
        };
      }
      return {
        results: [makeItem(1, "initial.jpg")],
        total: 2,
        limit: 60,
        offset: 0,
        parsed: makeParsed(),
      };
    });

    render(<TimelinePage />);
    expect(await screen.findByText("Transient append error")).toBeInTheDocument();
    expect(api.searchMedia).toHaveBeenCalledTimes(2);
    expect(observe).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: /Load more \(1 \/ 2\)/i }));
    expect(await screen.findByRole("button", { name: /recovered\.jpg/i })).toBeInTheDocument();
    expect(api.searchMedia).toHaveBeenCalledTimes(3);
  });
});

describe("Lightbox daily-driver polish", () => {
  it("prefetches adjacent items and provides Download, Place badge, face toggle, and Find similar navigation", async () => {
    const onNavigate = vi.fn();
    const detailItem: api.MediaDetail = {
      ...makeItem(1, "forest.jpg"),
      place_label: "Lakeside, Fjordland",
      faces: [
        {
          id: 101,
          bbox: { x: 0.1, y: 0.1, w: 0.2, h: 0.2 },
          confidence: 0.95,
          person_id: null,
          person_name: null,
          cluster_id: null,
          manual_lock: false,
          ignored: false,
          crop_url: "/api/v1/faces/101/crop",
        },
      ],
    };
    const nextItem: api.MediaDetail = {
      ...makeItem(2, "river.jpg"),
      faces: [],
    };
    vi.mocked(api.getMediaDetail).mockImplementation(async (uid) => {
      if (uid === "m-2") return nextItem;
      return detailItem;
    });
    vi.mocked(api.findSimilarMedia).mockResolvedValue({
      source_uid: "m-1",
      items: [{ ...makeItem(99, "similar-one.jpg"), score: 0.91 }],
    });

    render(
      <Lightbox
        mediaUid="m-1"
        items={[{ uid: "m-1" }, { uid: "m-2" }]}
        onNavigate={onNavigate}
        people={[]}
        onClose={vi.fn()}
      />
    );

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("forest.jpg")).toBeInTheDocument();

    const downloadLink = within(dialog).getByRole("link", { name: /Download/i });
    expect(downloadLink).toHaveAttribute(
      "href",
      "/api/v1/media/m-1/original?download=1"
    );
    expect(downloadLink).toHaveAttribute("download", "forest.jpg");
    expect(within(dialog).getByText("Place: Lakeside, Fjordland")).toBeInTheDocument();

    // Face overlays default hidden until the user clicks Show faces.
    expect(
      within(dialog).queryByRole("button", { name: /^Tag face$/i })
    ).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /^Show faces$/i }));
    expect(
      await within(dialog).findByRole("button", { name: /^Tag face$/i })
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /^Hide faces$/i }));
    expect(
      within(dialog).queryByRole("button", { name: /^Tag face$/i })
    ).not.toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: /Find similar/i }));
    expect(await within(dialog).findByText("91%")).toBeInTheDocument();
    expect(api.findSimilarMedia).toHaveBeenCalledWith("m-1");
    fireEvent.click(
      within(dialog).getByRole("button", { name: /similar-one\.jpg.*91%/i })
    );
    expect(onNavigate).toHaveBeenCalledWith("m-99");

    await waitFor(
      () => {
        expect(api.getMediaDetail).toHaveBeenCalledWith("m-2");
      },
      { timeout: 1500 }
    );
  });

  it("renders clickable face chips for videos and hides them with the face toggle", async () => {
    const videoDetail: api.MediaDetail = {
      ...makeItem(3, "clip.mp4", { media_type: "video" }),
      faces: [
        {
          id: 301,
          bbox: { x: 0, y: 0, w: 0.2, h: 0.2 },
          confidence: 0.9,
          person_id: 1,
          person_name: "Jordan",
          cluster_id: null,
          manual_lock: true,
          ignored: false,
          crop_url: "/api/v1/faces/301/crop",
        },
        {
          id: 302,
          bbox: { x: 0.2, y: 0, w: 0.2, h: 0.2 },
          confidence: 0.88,
          person_id: null,
          person_name: null,
          cluster_id: 5,
          manual_lock: false,
          ignored: false,
          crop_url: "/api/v1/faces/302/crop",
        },
      ],
    };
    vi.mocked(api.getMediaDetail).mockResolvedValue(videoDetail);

    render(
      <Lightbox
        mediaUid="m-3"
        items={[{ uid: "m-3" }]}
        people={[]}
        onClose={vi.fn()}
      />
    );

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("clip.mp4")).toBeInTheDocument();
    expect(dialog.querySelector(".lightbox-stage video")).not.toBeNull();
    expect(dialog.querySelectorAll(".face-box")).toHaveLength(0);
    // Video face chips default hidden until the user clicks Show faces.
    expect(
      within(dialog).queryByRole("button", { name: /Tag face/i })
    ).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /^Show faces$/i }));
    expect(
      within(dialog).getByRole("button", { name: /Tag face Jordan/i })
    ).toBeInTheDocument();
    const unnamedChip = within(dialog).getByRole("button", { name: /^Tag face$/i });
    expect(unnamedChip).toHaveClass("face-chip");

    fireEvent.click(unnamedChip);
    expect(await within(dialog).findByPlaceholderText(/Person name/i)).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: /^Hide faces$/i }));
    expect(
      within(dialog).queryByRole("button", { name: /Tag face/i })
    ).not.toBeInTheDocument();
    expect(within(dialog).queryByPlaceholderText(/Person name/i)).not.toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: /^Show faces$/i })
    ).toBeInTheDocument();
  });

  it("falls back automatically to H.264 transcoding when video playback errors", async () => {
    vi.mocked(api.getCompatibleVideoUrl).mockImplementation((url) => `${url}?transcode=h264`);
    vi.mocked(api.getMediaDetail).mockResolvedValue({
      ...makeItem(3, "pixel-hevc.mp4", { media_type: "video" }),
      faces: [],
    });

    render(
      <Lightbox
        mediaUid="m-3"
        items={[{ uid: "m-3" }]}
        people={[]}
        onClose={vi.fn()}
      />
    );

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("pixel-hevc.mp4")).toBeInTheDocument();
    const originalVideo = dialog.querySelector(".lightbox-stage video") as HTMLVideoElement;
    expect(originalVideo).toHaveAttribute("src", "/api/v1/media/m-3/original");

    fireEvent.error(originalVideo);
    expect(
      await within(dialog).findByText("Transcoding video for browser playback...")
    ).toBeInTheDocument();
    const fallbackVideo = dialog.querySelector(".lightbox-stage video") as HTMLVideoElement;
    expect(fallbackVideo).toHaveAttribute("src", "/api/v1/media/m-3/original?transcode=h264");

    fireEvent.canPlay(fallbackVideo);
    expect(
      await within(dialog).findByText("Video ready · H.264 compatible stream")
    ).toBeInTheDocument();

    fireEvent.error(fallbackVideo);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Could not play video in this browser — try Download."
    );
    expect(within(dialog).getByRole("button", { name: /^Retry$/i })).toBeInTheDocument();
  });

  it("ignores stale Find similar responses after mediaUid changes", async () => {
    let resolveFirst!: (value: api.SimilarMediaResponse) => void;
    const itemA: api.MediaDetail = { ...makeItem(1, "item-a.jpg"), faces: [] };
    const itemB: api.MediaDetail = { ...makeItem(2, "item-b.jpg"), faces: [] };
    vi.mocked(api.getMediaDetail).mockImplementation(async (uid) =>
      uid === "m-1" ? itemA : itemB
    );
    vi.mocked(api.findSimilarMedia).mockImplementation((uid) => {
      if (uid === "m-1") {
        return new Promise<api.SimilarMediaResponse>((resolve) => {
          resolveFirst = resolve;
        });
      }
      return Promise.resolve({
        source_uid: "m-2",
        items: [{ ...makeItem(20, "match-b.jpg"), score: 0.91 }],
      });
    });

    const { rerender } = render(
      <Lightbox
        mediaUid="m-1"
        items={[{ uid: "m-1" }, { uid: "m-2" }]}
        people={[]}
        onClose={vi.fn()}
      />
    );
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("item-a.jpg")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /^Find similar$/i }));
    await waitFor(() => expect(api.findSimilarMedia).toHaveBeenCalledWith("m-1"));

    rerender(
      <Lightbox
        mediaUid="m-2"
        items={[{ uid: "m-1" }, { uid: "m-2" }]}
        people={[]}
        onClose={vi.fn()}
      />
    );
    expect(await within(dialog).findByText("item-b.jpg")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /^Find similar$/i }));
    expect(await within(dialog).findByAltText("match-b.jpg")).toBeInTheDocument();

    await act(async () => {
      resolveFirst({
        source_uid: "m-1",
        items: [{ ...makeItem(10, "stale-a.jpg"), score: 0.99 }],
      });
    });
    expect(within(dialog).queryByAltText("stale-a.jpg")).not.toBeInTheDocument();
    expect(within(dialog).getByAltText("match-b.jpg")).toBeInTheDocument();
  });
});

describe("People cluster face inspector", () => {
  const jordan: api.Person = {
    id: 1,
    name: "Jordan",
    media_count: 5,
    representative_detection_id: 1,
    crop_url: null,
  };

  function makeCluster(id: number, detectionCount: number): api.UnnamedCluster {
    return {
      id,
      detection_count: detectionCount,
      representative_detection_id: 501,
      sample_detection_ids: [501],
      sample_crop_urls: ["/api/v1/faces/501/crop"],
      ignored: false,
    };
  }

  function makeClusterFace(id: number, filename: string): api.ClusterFace {
    return {
      id,
      media_id: id,
      media_uid: `m-${id}`,
      filename,
      captured_at: "2024-07-04T12:00:00+00:00",
      bbox: { x: 0.1, y: 0.1, w: 0.2, h: 0.2 },
      confidence: 0.92,
      crop_url: `/api/v1/faces/${id}/crop`,
      thumbnail_url: `/api/v1/media/m-${id}/thumbnail`,
    };
  }

  it("paginates faces and applies batch assign, create, split, and ignore actions", async () => {
    const cluster = makeCluster(77, 3);
    const face1 = makeClusterFace(501, "one.jpg");
    const face2 = makeClusterFace(502, "two.jpg");
    const face3 = makeClusterFace(503, "three.jpg");
    const allFaces = [face1, face2, face3];
    let initialCalls = 0;

    vi.mocked(api.listPeople).mockResolvedValue({
      people: [jordan],
      unnamed_clusters: [cluster],
    });
    vi.mocked(api.listClusterFaces).mockImplementation(async (_clusterId, params) => {
      const offset = params?.offset ?? 0;
      if (offset > 0) {
        return { cluster_id: 77, total: 3, limit: 120, offset, faces: [face3] };
      }
      initialCalls += 1;
      if (initialCalls === 1) {
        return {
          cluster_id: 77,
          total: 3,
          limit: 120,
          offset: 0,
          faces: [face1, face2],
        };
      }
      return { cluster_id: 77, total: 3, limit: 120, offset: 0, faces: allFaces };
    });
    vi.mocked(api.assignFaces).mockImplementation(async (payload) => ({
      ...jordan,
      name: payload.person_name ?? jordan.name,
      media_count: jordan.media_count + payload.detection_ids.length,
    }));
    vi.mocked(api.splitFaces).mockResolvedValue({ cluster_id: 88, detection_count: 1 });
    vi.mocked(api.ignoreFaces).mockResolvedValue({ ignored_count: 1 });

    render(<PeoplePage />);

    fireEvent.click(await screen.findByRole("button", { name: /^Inspect faces$/i }));
    const dialog = await screen.findByRole("dialog", {
      name: /Inspect faces for cluster 77/i,
    });
    expect(
      await within(dialog).findByText("Inspect faces — 2 / 3 faces")
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("checkbox", { name: "Select face 501" })
    ).toBeInTheDocument();

    fireEvent.click(
      within(dialog).getByRole("button", { name: /Load more faces \(2 \/ 3\)/i })
    );
    await waitFor(() => {
      expect(api.listClusterFaces).toHaveBeenCalledWith(77, { limit: 120, offset: 2 });
    });
    expect(
      await within(dialog).findByText("Inspect faces — 3 / 3 faces")
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("checkbox", { name: "Select face 503" })
    ).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Select face 501" }));
    fireEvent.change(
      within(dialog).getByLabelText(/Assign selected faces to existing person/i),
      { target: { value: "1" } }
    );
    fireEvent.click(within(dialog).getByRole("button", { name: /^Assign selected$/i }));
    await waitFor(() => {
      expect(api.assignFaces).toHaveBeenCalledWith({
        detection_ids: [501],
        person_id: 1,
      });
    });
    expect(await screen.findByText("Assigned 1 faces to Jordan")).toBeInTheDocument();
    await waitFor(() => {
      expect(
        within(dialog).getByRole("checkbox", { name: "Select face 501" })
      ).not.toBeChecked();
    });

    fireEvent.click(within(dialog).getByRole("button", { name: /^Select all$/i }));
    expect(
      within(dialog).getByRole("checkbox", { name: "Select face 501" })
    ).toBeChecked();
    expect(
      within(dialog).getByRole("checkbox", { name: "Select face 503" })
    ).toBeChecked();
    fireEvent.click(within(dialog).getByRole("button", { name: /^Clear selection$/i }));
    expect(
      within(dialog).getByRole("checkbox", { name: "Select face 501" })
    ).not.toBeChecked();

    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Select face 502" }));
    fireEvent.change(
      within(dialog).getByLabelText(/New person name for selected faces/i),
      { target: { value: "Riley" } }
    );
    fireEvent.click(within(dialog).getByRole("button", { name: /^Create & assign$/i }));
    await waitFor(() => {
      expect(api.assignFaces).toHaveBeenCalledWith({
        detection_ids: [502],
        person_name: "Riley",
      });
    });
    expect(await screen.findByText("Created Riley with 1 faces")).toBeInTheDocument();
    await waitFor(() => {
      expect(
        within(dialog).getByRole("checkbox", { name: "Select face 502" })
      ).not.toBeChecked();
    });

    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Select face 503" }));
    fireEvent.click(
      within(dialog).getByRole("button", { name: /^Split to new cluster$/i })
    );
    await waitFor(() => {
      expect(api.splitFaces).toHaveBeenCalledWith([503]);
    });
    expect(
      await screen.findByText(/Split 1 faces into new cluster \(88\)/i)
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(
        within(dialog).getByRole("checkbox", { name: "Select face 503" })
      ).not.toBeChecked();
    });

    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Select face 501" }));
    fireEvent.click(within(dialog).getByRole("button", { name: /^Ignore selected$/i }));
    await waitFor(() => {
      expect(api.ignoreFaces).toHaveBeenCalledWith([501]);
    });
    expect(await screen.findByText("Ignored 1 faces")).toBeInTheDocument();
  });

  it("disables inspector controls during a busy action and closes when the cluster becomes empty", async () => {
    const cluster = makeCluster(78, 1);
    const face1 = makeClusterFace(601, "single.jpg");
    vi.mocked(api.listPeople)
      .mockResolvedValueOnce({ people: [jordan], unnamed_clusters: [cluster] })
      .mockResolvedValue({ people: [jordan], unnamed_clusters: [] });
    vi.mocked(api.listClusterFaces).mockResolvedValue({
      cluster_id: 78,
      total: 1,
      limit: 120,
      offset: 0,
      faces: [face1],
    });
    let resolveSplit!: (value: { cluster_id: number; detection_count: number }) => void;
    vi.mocked(api.splitFaces).mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveSplit = resolve;
        })
    );

    render(<PeoplePage />);

    fireEvent.click(await screen.findByRole("button", { name: /Quick Label/i }));
    const quickHeading = await screen.findByText(/Quick Label \(1 \/ 1\)/i);
    const quickPanel = quickHeading.closest(".panel") as HTMLElement;
    fireEvent.click(within(quickPanel).getByRole("button", { name: /^Inspect faces$/i }));

    const dialog = await screen.findByRole("dialog", {
      name: /Inspect faces for cluster 78/i,
    });
    const checkbox = await within(dialog).findByRole("checkbox", {
      name: "Select face 601",
    });
    fireEvent.click(checkbox);
    fireEvent.click(
      within(dialog).getByRole("button", { name: /^Split to new cluster$/i })
    );

    const busyButton = await within(dialog).findByRole("button", {
      name: /^Splitting\.\.\.$/i,
    });
    expect(busyButton).toBeDisabled();
    expect(
      within(dialog).getByRole("checkbox", { name: "Select face 601" })
    ).toBeDisabled();
    expect(
      within(dialog).getByRole("button", { name: /^Ignore selected$/i })
    ).toBeDisabled();

    await act(async () => {
      resolveSplit({ cluster_id: 90, detection_count: 1 });
    });
    await waitFor(() => {
      expect(
        screen.queryByRole("dialog", { name: /Inspect faces for cluster 78/i })
      ).not.toBeInTheDocument();
    });
    expect(
      await screen.findByText(/Split 1 faces into new cluster \(90\)/i)
    ).toBeInTheDocument();
  });

  it("closes Cluster Face Inspector on Escape and clamps Quick Label index when emptying the last cluster", async () => {
    let clusters = [makeCluster(11, 2), makeCluster(22, 1)];
    vi.mocked(api.listPeople).mockImplementation(async () => ({
      people: [jordan],
      unnamed_clusters: clusters,
    }));
    vi.mocked(api.listClusterFaces).mockResolvedValue({
      cluster_id: 22,
      total: 1,
      limit: 120,
      offset: 0,
      faces: [
        {
          id: 701,
          media_id: 7,
          media_uid: "m-7",
          filename: "last-cluster.jpg",
          captured_at: "2024-06-07T10:00:00+00:00",
          bbox: { x: 0.1, y: 0.1, w: 0.2, h: 0.2 },
          confidence: 0.92,
          crop_url: "/api/v1/faces/701/crop",
          thumbnail_url: "/api/v1/media/m-7/thumbnail",
        },
      ],
    });
    vi.mocked(api.ignoreFaces).mockImplementation(async () => {
      clusters = [makeCluster(11, 2)];
      return { ignored_count: 1 };
    });

    render(<PeoplePage />);
    fireEvent.click(await screen.findByRole("button", { name: /Quick Label \(2\)/i }));
    fireEvent.click(screen.getByRole("button", { name: /^Skip$/i }));
    const quickHeading = await screen.findByText(/Quick Label \(2 \/ 2\)/i);
    const quickPanel = quickHeading.closest(".panel") as HTMLElement;

    fireEvent.click(within(quickPanel).getByRole("button", { name: /^Inspect faces$/i }));
    const dialog = await screen.findByRole("dialog", { name: /Inspect faces for cluster 22/i });
    expect(await within(dialog).findByRole("checkbox", { name: "Select face 701" })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /Inspect faces for cluster 22/i })).not.toBeInTheDocument();
    });

    fireEvent.click(within(quickPanel).getByRole("button", { name: /^Inspect faces$/i }));
    const reopened = await screen.findByRole("dialog", { name: /Inspect faces for cluster 22/i });
    fireEvent.click(await within(reopened).findByRole("checkbox", { name: "Select face 701" }));
    fireEvent.click(within(reopened).getByRole("button", { name: /^Ignore selected$/i }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /Inspect faces for cluster 22/i })).not.toBeInTheDocument();
    });
    expect(await screen.findByText(/Quick Label \(1 \/ 1\)/i)).toBeInTheDocument();
  });
});

describe("Settings daily-driver controls", () => {
  function mockSettingsBase() {
    vi.mocked(api.getAuthStatus).mockResolvedValue({
      authenticated: true,
      account_email: null,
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
      total_bytes: 0,
      max_bytes: 1024,
      item_count: 0,
    });
    vi.mocked(api.getOcrStatus).mockResolvedValue({
      enabled: false,
      pending: 0,
      done: 0,
      skipped: 0,
      failed: 0,
      with_text: 0,
      total_photos: 0,
    });
    vi.mocked(api.listPairedDevices).mockResolvedValue({ devices: [] });
  }

  it("shows Places status and video-face pending counts, and runs Index pending and Resolve places", async () => {
    mockSettingsBase();
    let pendingFaceScan = 5;
    let resolvedPlaces = 12;
    vi.mocked(api.getIndexStatus).mockImplementation(async () => ({
      model_version: "v1",
      index_video_thumbnails: true,
      detect_video_faces: true,
      index_batch_size: 8,
      counts: {
        photo: {},
        video: {},
        videos_with_thumbnails_skipped: 0,
        videos_pending_face_scan: pendingFaceScan,
      },
    }));
    vi.mocked(api.getPlacesStatus).mockImplementation(async () => ({
      geotagged_total: 20,
      resolved: resolvedPlaces,
      pending: 20 - resolvedPlaces,
      distinct_places: resolvedPlaces === 20 ? 5 : 4,
    }));
    vi.mocked(api.runIndex).mockImplementation(async (limit) => {
      expect(limit).toBe(500);
      pendingFaceScan = 0;
      return {
        index: { indexed: 5, skipped: 1, failed: 0, clustered: 0 },
        counts: {
          photo: {},
          video: {},
          videos_with_thumbnails_skipped: 0,
          videos_pending_face_scan: 0,
        },
      };
    });
    vi.mocked(api.backfillPlaces).mockImplementation(async (limit) => {
      expect(limit).toBe(2000);
      resolvedPlaces = 20;
      return {
        processed: 20,
        updated: 8,
        events_refreshed: true,
        status: {
          geotagged_total: 20,
          resolved: 20,
          pending: 0,
          distinct_places: 5,
        },
      };
    });

    render(<SettingsPage />);

    expect(await screen.findByText(/Video faces pending scan: 5/i)).toBeInTheDocument();
    expect(await screen.findByText(/^12 \/ 20$/)).toBeInTheDocument();
    expect(screen.getByText(/8 pending · 4 distinct places/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Index pending$/i }));
    await waitFor(() => {
      expect(api.runIndex).toHaveBeenCalledWith(500);
    });
    expect(
      await screen.findByText(
        /Index run: 5 indexed, 1 skipped, 0 failed · 0 video faces pending/i
      )
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/Video faces pending scan: 0/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /^Resolve places$/i }));
    await waitFor(() => {
      expect(api.backfillPlaces).toHaveBeenCalledWith(2000);
    });
    expect(
      await screen.findByText(
        /Places backfill: resolved 8 of 20 geotagged items \(20 resolved, 0 pending, 5 distinct places\)/i
      )
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/^20 \/ 20$/)).toBeInTheDocument();
    });
  });

  it("disables Resolve places and Index pending for paired LAN clients", async () => {
    mockSettingsBase();
    vi.mocked(api.listPairedDevices).mockRejectedValue(
      new Error("Loopback access required")
    );
    vi.mocked(api.getIndexStatus).mockResolvedValue({
      model_version: "v1",
      index_video_thumbnails: true,
      counts: {
        photo: {},
        video: {},
        videos_with_thumbnails_skipped: 0,
        videos_pending_face_scan: 3,
      },
    });
    vi.mocked(api.getPlacesStatus).mockResolvedValue({
      geotagged_total: 5,
      resolved: 1,
      pending: 4,
      distinct_places: 1,
    });

    render(<SettingsPage />);

    expect(
      await screen.findByText(/Connected as a paired LAN device/i)
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /^Resolve places$/i })
      ).toBeDisabled();
    });
    expect(screen.getByRole("button", { name: /^Index pending$/i })).toBeDisabled();
  });
});
