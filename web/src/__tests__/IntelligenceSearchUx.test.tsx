import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api/client";
import { PeoplePage } from "../pages/PeoplePage";
import { TimelinePage } from "../pages/TimelinePage";

vi.mock("../api/client");

beforeEach(() => {
  vi.resetAllMocks();
});

function makeItem(id: number, filename: string): api.MediaItem {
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
  };
}

function emptySearchResponse(): api.SearchResponse {
  return {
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
  };
}

const basePeople: api.Person[] = [
  {
    id: 1,
    name: "Sarah",
    media_count: 5,
    representative_detection_id: 1,
    crop_url: null,
  },
  {
    id: 2,
    name: "Leo",
    media_count: 3,
    representative_detection_id: 2,
    crop_url: null,
  },
];

describe("Timeline tag chips, race guard, and Save as Smart Collection", () => {
  it("renders clickable tag chips, filters via tags, and clears selected tags", async () => {
    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.listSearchTags).mockResolvedValue({
      tags: [
        { tag: "favorites", count: 5 },
        { tag: "motion_photos", count: 2 },
      ],
    });
    vi.mocked(api.searchMedia).mockResolvedValue(emptySearchResponse());

    render(<TimelinePage />);

    const favoritesChip = await screen.findByRole("button", { name: /Favorites \(5\)/i });
    expect(screen.getByRole("button", { name: /Motion photos \(2\)/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Clear tags/i })).not.toBeInTheDocument();

    fireEvent.click(favoritesChip);
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith(
        expect.objectContaining({ tags: ["favorites"] })
      );
    });
    expect(favoritesChip).toHaveAttribute("aria-pressed", "true");

    const clearChip = await screen.findByRole("button", { name: /Clear tags/i });
    fireEvent.click(clearChip);
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenLastCalledWith(expect.objectContaining({ tags: [] }));
    });
    expect(screen.queryByRole("button", { name: /Clear tags/i })).not.toBeInTheDocument();
  });

  it("ignores stale earlier search responses when tag chips are clicked rapidly", async () => {
    const pending: Array<{
      params: Parameters<typeof api.searchMedia>[0];
      resolve: (value: api.SearchResponse) => void;
    }> = [];
    let callCount = 0;

    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.listSearchTags).mockResolvedValue({
      tags: [
        { tag: "favorites", count: 5 },
        { tag: "selfies", count: 3 },
      ],
    });
    vi.mocked(api.searchMedia).mockImplementation((params) => {
      callCount += 1;
      if (callCount === 1) return Promise.resolve(emptySearchResponse());
      return new Promise<api.SearchResponse>((resolve) => {
        pending.push({ params, resolve });
      });
    });

    render(<TimelinePage />);
    const favoritesChip = await screen.findByRole("button", { name: /Favorites \(5\)/i });
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledTimes(1);
    });

    fireEvent.click(favoritesChip);
    const selfiesChip = screen.getByRole("button", { name: /Selfies \(3\)/i });
    fireEvent.click(selfiesChip);
    await waitFor(() => {
      expect(pending).toHaveLength(2);
    });
    expect(pending[0]?.params.tags).toEqual(["favorites"]);
    expect(pending[1]?.params.tags).toEqual(["favorites", "selfies"]);

    const freshItem = makeItem(2, "fresh.jpg");
    const staleItem = makeItem(1, "stale.jpg");
    await act(async () => {
      pending[1]?.resolve({
        results: [freshItem],
        total: 1,
        limit: 60,
        offset: 0,
        parsed: emptySearchResponse().parsed,
      });
    });
    expect(await screen.findByRole("button", { name: /fresh\.jpg/i })).toBeInTheDocument();

    await act(async () => {
      pending[0]?.resolve({
        results: [staleItem],
        total: 9,
        limit: 60,
        offset: 0,
        parsed: emptySearchResponse().parsed,
      });
    });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /fresh\.jpg/i })).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /stale\.jpg/i })).not.toBeInTheDocument();
    expect(screen.getByText("1 items")).toBeInTheDocument();
  });

  it("opens an inline Save as Smart Collection form, serializes filters, and creates it", async () => {
    const promptSpy = vi.spyOn(window, "prompt").mockImplementation(() => "unused");
    vi.mocked(api.listPeople).mockResolvedValue({
      people: basePeople,
      unnamed_clusters: [],
    });
    vi.mocked(api.listSearchTags).mockResolvedValue({
      tags: [
        { tag: "favorites", count: 4 },
        { tag: "motion_photos", count: 2 },
      ],
    });
    vi.mocked(api.searchMedia).mockResolvedValue(emptySearchResponse());
    vi.mocked(api.createCollection).mockImplementation(async (payload) => ({
      id: 9,
      name: payload.name,
      kind: "smart",
      smart_query: payload.smart_query ?? null,
      created_at: "2024-06-10T00:00:00+00:00",
      updated_at: "2024-06-10T00:00:00+00:00",
    }));

    render(<TimelinePage />);

    const searchInput = await screen.findByRole("searchbox");
    fireEvent.change(searchInput, { target: { value: "Sarah beach" } });
    fireEvent.submit(searchInput.closest("form")!);

    fireEvent.click(await screen.findByRole("button", { name: /Sarah \(5\)/i }));
    fireEvent.click(screen.getByRole("button", { name: /Leo \(3\)/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Favorites \(4\)/i }));
    fireEvent.click(screen.getByRole("button", { name: /Documents \(OCR\)/i }));
    fireEvent.change(screen.getByLabelText(/Media type/i), { target: { value: "video" } });
    fireEvent.change(screen.getByLabelText(/From date/i), { target: { value: "2024-06-01" } });
    fireEvent.change(screen.getByLabelText(/To date/i), { target: { value: "2024-06-15" } });

    expect(screen.queryByLabelText(/Smart collection name/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Save as Smart Collection/i }));

    const nameInput = await screen.findByLabelText(/Smart collection name/i);
    expect(promptSpy).not.toHaveBeenCalled();
    expect((nameInput as HTMLInputElement).value).toContain("Sarah beach");
    expect((nameInput as HTMLInputElement).value).toContain("Favorites");

    const expectedSmartQuery =
      "Sarah beach Leo tag:favorites has:text type:video from:2024-06-01 to:2024-06-15";
    expect(screen.getByText(expectedSmartQuery)).toBeInTheDocument();

    fireEvent.change(nameInput, { target: { value: "Beach Favorites" } });
    fireEvent.click(screen.getByRole("button", { name: /^Save$/i }));

    await waitFor(() => {
      expect(api.createCollection).toHaveBeenCalledWith({
        name: "Beach Favorites",
        kind: "smart",
        smart_query: expectedSmartQuery,
      });
    });
    expect(
      await screen.findByText(/Saved Smart Collection "Beach Favorites"/i)
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/Smart collection name/i)).not.toBeInTheDocument();

    // Cancel closes the inline form without creating another collection.
    fireEvent.click(screen.getByRole("button", { name: /Save as Smart Collection/i }));
    expect(await screen.findByLabelText(/Smart collection name/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Cancel$/i }));
    await waitFor(() => {
      expect(screen.queryByLabelText(/Smart collection name/i)).not.toBeInTheDocument();
    });
    promptSpy.mockRestore();
  });

  it("deduplicates repeated has:text and conflicting type: tokens when building smart_query", async () => {
    vi.mocked(api.listPeople).mockResolvedValue({ people: basePeople, unnamed_clusters: [] });
    vi.mocked(api.listSearchTags).mockResolvedValue({
      tags: [{ tag: "favorites", count: 2 }],
    });
    vi.mocked(api.searchMedia).mockResolvedValue(emptySearchResponse());

    render(<TimelinePage />);
    const searchInput = await screen.findByRole("searchbox");
    fireEvent.change(searchInput, { target: { value: "has:text type:photo tag:favorites beach" } });
    fireEvent.click(screen.getByRole("button", { name: /Documents \(OCR\)/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Favorites \(2\)/i }));
    fireEvent.change(screen.getByLabelText(/Media type/i), { target: { value: "video" } });
    fireEvent.click(screen.getByRole("button", { name: /Save as Smart Collection/i }));

    expect(await screen.findByText("has:text tag:favorites beach type:video")).toBeInTheDocument();
  });

  it("renders one-sided From and Until parsed date hint chips", async () => {
    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.listSearchTags).mockResolvedValue({ tags: [] });
    vi.mocked(api.searchMedia)
      .mockResolvedValueOnce({
        ...emptySearchResponse(),
        parsed: {
          raw_query: "from:2024-06-01",
          person_names: [],
          date_from: "2024-06-01T00:00:00+00:00",
          date_to: null,
          semantic_text: "",
        },
      })
      .mockResolvedValueOnce({
        ...emptySearchResponse(),
        parsed: {
          raw_query: "to:2024-06-15",
          person_names: [],
          date_from: null,
          date_to: "2024-06-15T23:59:59+00:00",
          semantic_text: "",
        },
      });

    render(<TimelinePage />);
    expect(await screen.findByText("From: 2024-06-01")).toBeInTheDocument();

    const searchInput = screen.getByRole("searchbox");
    fireEvent.change(searchInput, { target: { value: "to:2024-06-15" } });
    fireEvent.submit(searchInput.closest("form")!);
    expect(await screen.findByText("Until: 2024-06-15")).toBeInTheDocument();
  });

  it("resets loadingMore cleanly when a filter search interrupts an in-flight Load more", async () => {
    const firstPage = Array.from({ length: 60 }, (_, idx) => makeItem(idx + 1, `img-${idx}.jpg`));
    const resolvers: Array<(value: api.SearchResponse) => void> = [];
    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.listSearchTags).mockResolvedValue({
      tags: [{ tag: "favorites", count: 1 }],
    });
    vi.mocked(api.searchMedia)
      .mockResolvedValueOnce({
        results: firstPage,
        total: 120,
        limit: 60,
        offset: 0,
        parsed: emptySearchResponse().parsed,
      })
      .mockImplementation(
        () =>
          new Promise<api.SearchResponse>((resolve) => {
            resolvers.push(resolve);
          })
      );

    render(<TimelinePage />);
    const loadMoreBtn = await screen.findByRole("button", { name: /Load more \(60 \/ 120\)/i });
    fireEvent.click(loadMoreBtn);
    expect(await screen.findByRole("button", { name: /Loading\.\.\./i })).toBeDisabled();

    fireEvent.click(await screen.findByRole("button", { name: /Favorites \(1\)/i }));
    await waitFor(() => {
      expect(resolvers).toHaveLength(2);
    });
    await act(async () => {
      resolvers[1]?.({
        results: [makeItem(200, "filtered.jpg")],
        total: 120,
        limit: 60,
        offset: 0,
        parsed: emptySearchResponse().parsed,
      });
    });
    await waitFor(() => {
      const btn = screen.getByRole("button", { name: /Load more \(1 \/ 120\)/i });
      expect(btn).not.toBeDisabled();
    });
    await act(async () => {
      resolvers[0]?.({
        results: [makeItem(999, "stale-more.jpg")],
        total: 120,
        limit: 60,
        offset: 60,
        parsed: emptySearchResponse().parsed,
      });
    });
    expect(screen.queryByRole("button", { name: /stale-more\.jpg/i })).not.toBeInTheDocument();
  });
});

describe("PeoplePage multi-prototype re-match control", () => {
  it("disables Re-match faces while running, shows summary toast, and reloads data", async () => {
    vi.mocked(api.listPeople)
      .mockResolvedValueOnce({
        people: basePeople,
        unnamed_clusters: [
          {
            id: 7,
            detection_count: 4,
            representative_detection_id: 10,
            sample_detection_ids: [10],
            sample_crop_urls: ["/api/v1/faces/10/crop"],
            ignored: false,
          },
        ],
      })
      .mockResolvedValueOnce({
        people: basePeople.map((person) => ({ ...person, prototype_count: 3 })),
        unnamed_clusters: [],
      });
    let resolveRematch!: (value: api.RematchPeopleResponse) => void;
    vi.mocked(api.rematchPeople).mockImplementation(
      () =>
        new Promise<api.RematchPeopleResponse>((resolve) => {
          resolveRematch = resolve;
        })
    );

    render(<PeoplePage />);

    const rematchButton = await screen.findByRole("button", { name: /^Re-match faces$/i });
    expect(rematchButton).not.toBeDisabled();
    fireEvent.click(rematchButton);

    const busyButton = await screen.findByRole("button", { name: /^Re-matching\.\.\.$/i });
    expect(busyButton).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Ignore$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Save$/i })).toBeDisabled();
    expect(screen.getAllByRole("button", { name: /^View photos$/i })[0]).toBeDisabled();
    expect(api.rematchPeople).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveRematch({
        people_updated: 3,
        matched_faces: 12,
        new_clusters: 2,
        remaining_unassigned: 4,
      });
    });

    expect(
      await screen.findByText("Re-matched 12 faces across 3 people (2 new clusters)")
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(api.listPeople).toHaveBeenCalledTimes(2);
    });
    const readyButton = await screen.findByRole("button", { name: /^Re-match faces$/i });
    expect(readyButton).not.toBeDisabled();
  });

  it("surfaces an error toast when re-matching fails", async () => {
    vi.mocked(api.listPeople).mockResolvedValue({
      people: basePeople,
      unnamed_clusters: [],
    });
    vi.mocked(api.rematchPeople).mockRejectedValue(new Error("rematch unavailable"));

    render(<PeoplePage />);
    fireEvent.click(await screen.findByRole("button", { name: /^Re-match faces$/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("rematch unavailable");
    expect(api.listPeople).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: /^Re-match faces$/i })).not.toBeDisabled();
  });
});
