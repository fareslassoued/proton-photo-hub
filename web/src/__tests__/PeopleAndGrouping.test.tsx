import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as api from "../api/client";
import { CollectionsPage } from "../pages/CollectionsPage";
import { EventsPage } from "../pages/EventsPage";
import { PeoplePage } from "../pages/PeoplePage";

vi.mock("../api/client");

describe("PeoplePage, CollectionsPage, and EventsPage", () => {
  it("lists unnamed clusters largest-first, runs Quick Label without skipping, and merges named persons", async () => {
    const cluster10 = {
      id: 10,
      detection_count: 42,
      representative_detection_id: 100,
      sample_detection_ids: [100, 101],
      sample_crop_urls: ["/api/v1/faces/100/crop", "/api/v1/faces/101/crop"],
      ignored: false,
    };
    const cluster11 = {
      id: 11,
      detection_count: 18,
      representative_detection_id: 200,
      sample_detection_ids: [200],
      sample_crop_urls: ["/api/v1/faces/200/crop"],
      ignored: false,
    };
    const cluster12 = {
      id: 12,
      detection_count: 9,
      representative_detection_id: 300,
      sample_detection_ids: [300],
      sample_crop_urls: ["/api/v1/faces/300/crop"],
      ignored: false,
    };
    const sarah = {
      id: 1,
      name: "Sarah",
      media_count: 10,
      representative_detection_id: 1,
      crop_url: "/api/v1/faces/1/crop",
    };
    const leo = {
      id: 2,
      name: "Leo",
      media_count: 42,
      representative_detection_id: 100,
      crop_url: "/api/v1/faces/100/crop",
    };

    // Simulate realistic shrinking cluster list on each reload!
    vi.mocked(api.listPeople)
      .mockResolvedValueOnce({ people: [sarah], unnamed_clusters: [cluster10, cluster11, cluster12] })
      .mockResolvedValueOnce({ people: [sarah, leo], unnamed_clusters: [cluster11, cluster12] })
      .mockResolvedValueOnce({ people: [sarah, leo], unnamed_clusters: [cluster12] })
      .mockResolvedValueOnce({ people: [sarah], unnamed_clusters: [cluster12] });

    vi.mocked(api.nameCluster).mockResolvedValue(leo);
    vi.mocked(api.ignoreCluster).mockResolvedValue({ cluster_id: 11, ignored: true });
    vi.mocked(api.mergePeople).mockResolvedValue({ ...sarah, media_count: 52 });

    render(<PeoplePage />);

    expect(await screen.findByText(/42 faces/i)).toBeInTheDocument();
    expect(screen.getByText(/18 faces/i)).toBeInTheDocument();
    expect(screen.getByText(/9 faces/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Quick Label/i }));
    expect(await screen.findByText(/Quick Label \(1 \/ 3\)/i)).toBeInTheDocument();

    // Naming cluster 10 removes it; Quick Label must stay at index 0 showing cluster 11 (18 faces)!
    fireEvent.change(screen.getByLabelText(/Name for cluster/i), { target: { value: "Leo" } });
    fireEvent.click(screen.getByRole("button", { name: /^Name$/i }));

    await waitFor(() => {
      expect(api.nameCluster).toHaveBeenCalledWith(10, "Leo");
    });
    const quickHeading = await screen.findByText(/Quick Label \(1 \/ 2\) — 18 faces/i);
    const quickPanel = quickHeading.closest(".panel") as HTMLElement;
    fireEvent.click(within(quickPanel).getByRole("button", { name: /^Ignore$/i }));
    await waitFor(() => {
      expect(api.ignoreCluster).toHaveBeenCalledWith(11);
    });
    expect(await screen.findByText(/Quick Label \(1 \/ 1\) — 9 faces/i)).toBeInTheDocument();

    // Merge named Person Leo into Sarah
    fireEvent.change(screen.getByLabelText(/Merge Leo into/i), { target: { value: "1" } });
    const leoSelect = screen.getByLabelText(/Merge Leo into/i);
    fireEvent.click(within(leoSelect.parentElement as HTMLElement).getByRole("button", { name: /Merge person/i }));
    await waitFor(() => {
      expect(api.mergePeople).toHaveBeenCalledWith(2, 1);
    });
  });

  it("manages manual collection items, edits smart collections, and renames events inline", async () => {
    const manualCol = {
      id: 4,
      name: "Favorites",
      kind: "manual" as const,
      smart_query: null,
      created_at: "2024-06-01T00:00:00+00:00",
      updated_at: "2024-06-01T00:00:00+00:00",
    };
    const smartCol = {
      id: 5,
      name: "Leo Park",
      kind: "smart" as const,
      smart_query: "Leo park",
      created_at: "2024-06-01T00:00:00+00:00",
      updated_at: "2024-06-01T00:00:00+00:00",
    };
    const photo1 = {
      id: 1,
      uid: "u1",
      media_type: "photo" as const,
      filename: "beach.jpg",
      mime_type: "image/jpeg",
      size_bytes: 100,
      width: 100,
      height: 100,
      captured_at: "2024-06-01T00:00:00+00:00",
      thumbnail_url: "/api/v1/media/u1/thumbnail",
      original_url: "/api/v1/media/u1/original",
      thumbnail_variant: "type2",
      indexed_status: "indexed",
    };
    const photo2 = {
      ...photo1,
      id: 2,
      uid: "u2",
      filename: "hike.jpg",
      thumbnail_url: "/api/v1/media/u2/thumbnail",
      original_url: "/api/v1/media/u2/original",
    };

    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.listMedia).mockResolvedValue({ items: [photo1, photo2], total: 2, limit: 100, offset: 0 });
    vi.mocked(api.listCollections).mockResolvedValue({ collections: [manualCol, smartCol] });
    vi.mocked(api.listCollectionItems)
      .mockResolvedValueOnce({ items: [photo1] })
      .mockResolvedValueOnce({ items: [photo1, photo2] })
      .mockResolvedValueOnce({ items: [photo2] });
    vi.mocked(api.addCollectionItem).mockResolvedValue(undefined);
    vi.mocked(api.removeCollectionItem).mockResolvedValue(undefined);
    vi.mocked(api.updateCollection).mockResolvedValue({
      ...smartCol,
      name: "Leo Beach",
      smart_query: "Leo beach",
    });

    render(<CollectionsPage />);

    // Open manual collection -> add photo2 -> remove photo1
    const manualTitle = await screen.findByText("Favorites");
    const manualCard = manualTitle.closest(".panel") as HTMLElement;
    fireEvent.click(within(manualCard).getByRole("button", { name: /^Open$/i }));
    expect(await screen.findByAltText("beach.jpg")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Add photo to collection/i), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: /Add to collection/i }));
    await waitFor(() => {
      expect(api.addCollectionItem).toHaveBeenCalledWith(4, 2);
    });
    expect(await screen.findByAltText("hike.jpg")).toBeInTheDocument();

    const removeButtons = screen.getAllByRole("button", { name: /^Remove$/i });
    fireEvent.click(removeButtons[0]!);
    await waitFor(() => {
      expect(api.removeCollectionItem).toHaveBeenCalledWith(4, 1);
    });

    // Edit smart collection name & query
    const smartTitle = screen.getByText("Leo Park");
    const smartCard = smartTitle.closest(".panel") as HTMLElement;
    fireEvent.click(within(smartCard).getByRole("button", { name: /^Edit$/i }));
    fireEvent.change(screen.getByLabelText(/Edit collection name/i), { target: { value: "Leo Beach" } });
    fireEvent.change(screen.getByLabelText(/Edit smart query/i), { target: { value: "Leo beach" } });
    fireEvent.click(screen.getByRole("button", { name: /^Save$/i }));
    await waitFor(() => {
      expect(api.updateCollection).toHaveBeenCalledWith(5, {
        name: "Leo Beach",
        smart_query: "Leo beach",
      });
    });

    vi.mocked(api.listEvents).mockResolvedValue({
      events: [
        {
          id: 7,
          event_key: "evt:1",
          title: "June 8, 2024",
          generated_title: "June 8, 2024",
          custom_title: null,
          start_at: "2024-06-08T09:00:00+00:00",
          end_at: "2024-06-08T12:00:00+00:00",
          item_count: 3,
          cover_media_id: 1,
          cover_thumbnail_url: "/api/v1/media/u1/thumbnail",
        },
      ],
      total: 1,
      limit: 40,
      offset: 0,
      years: [2024],
    });
    vi.mocked(api.renameEvent).mockResolvedValue({
      id: 7,
      event_key: "evt:1",
      title: "Lake Weekend",
      generated_title: "June 8, 2024",
      custom_title: "Lake Weekend",
      start_at: "2024-06-08T09:00:00+00:00",
      end_at: "2024-06-08T12:00:00+00:00",
      item_count: 3,
      cover_media_id: 1,
      cover_thumbnail_url: "/api/v1/media/u1/thumbnail",
    });

    render(<EventsPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Rename/i }));
    fireEvent.change(screen.getByDisplayValue("June 8, 2024"), {
      target: { value: "Lake Weekend" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save title/i }));

    await waitFor(() => {
      expect(api.renameEvent).toHaveBeenCalledWith(7, "Lake Weekend");
    });
  });

  it("adds and removes person aliases on Named People cards", async () => {
    const sarahWithAlias = {
      id: 1,
      name: "Sarah",
      media_count: 10,
      representative_detection_id: 1,
      crop_url: "/api/v1/faces/1/crop",
      aliases: [{ id: 9, alias: "Mom" }],
    };
    const sarahNoAlias = { ...sarahWithAlias, aliases: [] };

    vi.mocked(api.listPeople)
      .mockResolvedValueOnce({ people: [sarahNoAlias], unnamed_clusters: [] })
      .mockResolvedValueOnce({ people: [sarahWithAlias], unnamed_clusters: [] })
      .mockResolvedValueOnce({ people: [sarahNoAlias], unnamed_clusters: [] });
    vi.mocked(api.addPersonAlias).mockResolvedValue(sarahWithAlias);
    vi.mocked(api.removePersonAlias).mockResolvedValue(sarahNoAlias);

    render(<PeoplePage />);

    const aliasInput = await screen.findByLabelText(/Add alias for Sarah/i);
    fireEvent.change(aliasInput, { target: { value: "Mom" } });
    fireEvent.click(screen.getByRole("button", { name: /Add alias/i }));
    await waitFor(() => {
      expect(api.addPersonAlias).toHaveBeenCalledWith(1, "Mom");
    });

    const removeBtn = await screen.findByRole("button", { name: /Remove alias Mom from Sarah/i });
    fireEvent.click(removeBtn);
    await waitFor(() => {
      expect(api.removePersonAlias).toHaveBeenCalledWith(1, 9);
    });
  });

  it("merges an unnamed cluster directly into an existing person with busy state and toast", async () => {
    const sarah = {
      id: 1,
      name: "Sarah",
      media_count: 10,
      representative_detection_id: 1,
      crop_url: "/api/v1/faces/1/crop",
    };
    const cluster = {
      id: 77,
      detection_count: 6,
      representative_detection_id: 500,
      sample_detection_ids: [500],
      sample_crop_urls: ["/api/v1/faces/500/crop"],
      ignored: false,
    };
    let resolveMerge!: (person: api.Person) => void;
    const mergePromise = new Promise<api.Person>((resolve) => {
      resolveMerge = resolve;
    });

    vi.mocked(api.listPeople)
      .mockResolvedValueOnce({ people: [sarah], unnamed_clusters: [cluster] })
      .mockResolvedValueOnce({ people: [{ ...sarah, media_count: 16 }], unnamed_clusters: [] });
    vi.mocked(api.mergeClusterIntoPerson).mockReturnValueOnce(mergePromise);

    render(<PeoplePage />);

    const select = await screen.findByLabelText(/Add cluster 77 to existing person/i);
    fireEvent.change(select, { target: { value: "1" } });
    const addButton = within(select.parentElement as HTMLElement).getByRole("button", {
      name: /Add to person/i,
    });
    expect(addButton).not.toHaveClass("secondary");
    fireEvent.click(addButton);

    await waitFor(() => {
      expect(api.mergeClusterIntoPerson).toHaveBeenCalledWith(77, 1);
    });
    expect(screen.getByRole("button", { name: /Adding\.\.\./i })).toBeDisabled();
    expect(select).toBeDisabled();
    expect(screen.getByText(/Adding faces to Sarah\.\.\./i)).toBeInTheDocument();

    resolveMerge({ ...sarah, media_count: 16 });

    expect(
      await screen.findByText(/Added 6 faces to Sarah \(now 16 photos\)/i)
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/Add cluster 77 to existing person/i)).not.toBeInTheDocument();
  });

  it("shows an error alert and re-enables controls when merging a cluster fails", async () => {
    const sarah = {
      id: 1,
      name: "Sarah",
      media_count: 10,
      representative_detection_id: 1,
      crop_url: "/api/v1/faces/1/crop",
    };
    const cluster = {
      id: 88,
      detection_count: 15,
      representative_detection_id: 600,
      sample_detection_ids: [600],
      sample_crop_urls: ["/api/v1/faces/600/crop"],
      ignored: false,
    };
    vi.mocked(api.listPeople).mockResolvedValueOnce({
      people: [sarah],
      unnamed_clusters: [cluster],
    });
    vi.mocked(api.mergeClusterIntoPerson).mockRejectedValueOnce(new Error("Database is busy"));

    render(<PeoplePage />);

    const select = await screen.findByLabelText(/Add cluster 88 to existing person/i);
    fireEvent.change(select, { target: { value: "1" } });
    fireEvent.click(
      within(select.parentElement as HTMLElement).getByRole("button", { name: /Add to person/i })
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Database is busy");
    expect(select).not.toBeDisabled();
    expect(
      within(select.parentElement as HTMLElement).getByRole("button", { name: /Add to person/i })
    ).not.toBeDisabled();
  });

  it("filters and paginates events with lazy cover thumbnails and total count", async () => {
    const mkEvent = (
      id: number,
      title: string,
      startAt: string,
      coverUid: string
    ): api.HubEvent => ({
      id,
      event_key: `evt:${id}`,
      title,
      generated_title: title,
      custom_title: null,
      start_at: startAt,
      end_at: startAt,
      item_count: 3,
      cover_media_id: id,
      cover_thumbnail_url: `/api/v1/media/${coverUid}/thumbnail`,
    });
    const evt1 = mkEvent(1, "May 1, 2025", "2025-05-01T09:00:00+00:00", "a1");
    const evt2 = mkEvent(2, "Lake Weekend", "2024-06-08T09:00:00+00:00", "b1");
    const evt3 = mkEvent(3, "Jan 2, 2023", "2023-01-02T09:00:00+00:00", "c1");
    const years = [2025, 2024, 2023];

    vi.mocked(api.listEvents).mockImplementation(async (params) => {
      if (params?.q === "Lake") {
        return { events: [evt2], total: 1, limit: 40, offset: 0, years };
      }
      if (params?.year === 2024) {
        return { events: [evt2], total: 1, limit: 40, offset: 0, years };
      }
      if (params?.offset === 2) {
        return { events: [evt3], total: 3, limit: 40, offset: 2, years };
      }
      return { events: [evt1, evt2], total: 3, limit: 40, offset: 0, years };
    });

    render(<EventsPage />);

    expect(await screen.findByText("3 events")).toBeInTheDocument();
    const cover = screen.getByAltText("May 1, 2025");
    expect(cover).toHaveAttribute("loading", "lazy");
    expect(cover).toHaveAttribute("src", "/api/v1/media/a1/thumbnail");
    expect(screen.getByRole("option", { name: "2024" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Load more \(2 \/ 3\)/i }));
    await waitFor(() => {
      expect(api.listEvents).toHaveBeenCalledWith({
        limit: 40,
        offset: 2,
        year: undefined,
        q: undefined,
      });
    });
    expect(await screen.findByText("Jan 2, 2023")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Load more/i })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Filter events by year/i), {
      target: { value: "2024" },
    });
    await waitFor(() => {
      expect(api.listEvents).toHaveBeenCalledWith({
        limit: 40,
        offset: 0,
        year: 2024,
        q: undefined,
      });
    });
    expect(await screen.findByText("1 events")).toBeInTheDocument();
    expect(screen.getByAltText("Lake Weekend")).toHaveAttribute(
      "src",
      "/api/v1/media/b1/thumbnail"
    );

    const searchInput = screen.getByLabelText(/Search events by title/i);
    fireEvent.change(searchInput, { target: { value: "Lake" } });
    fireEvent.submit(searchInput.closest("form")!);
    await waitFor(() => {
      expect(api.listEvents).toHaveBeenCalledWith({
        limit: 40,
        offset: 0,
        year: 2024,
        q: "Lake",
      });
    });
    expect(await screen.findByText("Lake Weekend")).toBeInTheDocument();
  });

  it("paginates Person View photos with limit 60 and Load more", async () => {
    const sarah: api.Person = {
      id: 1,
      name: "Sarah",
      media_count: 70,
      representative_detection_id: 1,
      crop_url: "/api/v1/faces/1/crop",
    };
    const mkPhoto = (id: number): api.MediaItem => ({
      id,
      uid: `p-${id}`,
      media_type: "photo",
      filename: `photo-${id}.jpg`,
      mime_type: "image/jpeg",
      size_bytes: 100,
      width: 100,
      height: 100,
      captured_at: "2024-06-01T00:00:00+00:00",
      thumbnail_url: `/api/v1/media/p-${id}/thumbnail`,
      original_url: `/api/v1/media/p-${id}/original`,
      thumbnail_variant: "type2",
      indexed_status: "indexed",
    });
    const firstPage = Array.from({ length: 60 }, (_, idx) => mkPhoto(idx + 1));
    const secondPage = Array.from({ length: 10 }, (_, idx) => mkPhoto(idx + 61));
    const allPhotos = [...firstPage, ...secondPage];
    const parsed = {
      raw_query: "",
      person_names: [],
      date_from: null,
      date_to: null,
      semantic_text: "",
    };

    vi.mocked(api.listPeople).mockResolvedValue({
      people: [sarah],
      unnamed_clusters: [],
    });
    vi.mocked(api.searchMedia).mockImplementation(async (params) => {
      if (params.limit === 70) {
        return { results: allPhotos, total: 70, limit: 70, offset: 0, parsed };
      }
      if (params.offset === 60) {
        return { results: secondPage, total: 70, limit: 60, offset: 60, parsed };
      }
      return { results: firstPage, total: 70, limit: 60, offset: 0, parsed };
    });
    vi.mocked(api.getMediaDetail).mockImplementation(async (uid) => {
      const item = allPhotos.find((photo) => photo.uid === uid)!;
      return {
        ...item,
        faces: [
          {
            id: 500 + item.id,
            bbox: { x: 0.1, y: 0.1, w: 0.3, h: 0.3 },
            confidence: 0.99,
            person_id: 1,
            person_name: "Sarah",
            cluster_id: null,
            manual_lock: false,
            ignored: false,
            crop_url: `/api/v1/faces/${500 + item.id}/crop`,
          },
        ],
      };
    });
    vi.mocked(api.tagFace).mockResolvedValue(sarah);

    render(<PeoplePage />);

    fireEvent.click(await screen.findByRole("button", { name: /View photos/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith({
        person_ids: [1],
        limit: 60,
        offset: 0,
      });
    });
    expect(await screen.findByText(/60 \/ 70 photos/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Load more \(60 \/ 70\)/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Load more \(60 \/ 70\)/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith({
        person_ids: [1],
        limit: 60,
        offset: 60,
      });
    });
    expect(await screen.findByAltText("photo-70.jpg")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/70 \/ 70 photos/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /Load more/i })).not.toBeInTheDocument();

    // Tagging a photo past item #60 preserves all 70 loaded items and keeps Lightbox nav intact.
    fireEvent.click(screen.getByRole("button", { name: /photo-70\.jpg/i }));
    expect(await screen.findByText("70 / 70")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: /^Show faces$/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Tag face Sarah/i }));
    fireEvent.click(screen.getByRole("button", { name: /Save tag/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith({
        person_ids: [1],
        limit: 70,
        offset: 0,
      });
    });
    fireEvent.click(screen.getByRole("button", { name: /← Prev/i }));
    expect(await screen.findByText("69 / 70")).toBeInTheDocument();
  });
});
