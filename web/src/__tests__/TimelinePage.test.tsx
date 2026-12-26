import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as api from "../api/client";
import { TimelinePage } from "../pages/TimelinePage";

vi.mock("../api/client");

describe("TimelinePage", () => {
  it("runs hybrid smart search, renders parsed hint chips, and tags an unclustered face in lightbox", async () => {
    const sampleItem: api.MediaItem = {
      id: 10,
      uid: "m-10",
      media_type: "photo",
      filename: "beach.jpg",
      mime_type: "image/jpeg",
      size_bytes: 2048,
      width: 1000,
      height: 800,
      captured_at: "2024-07-10T12:00:00+00:00",
      thumbnail_url: "/api/v1/media/m-10/thumbnail",
      original_url: "/api/v1/media/m-10/original",
      thumbnail_variant: "type2",
      indexed_status: "indexed",
    };

    vi.mocked(api.listPeople).mockResolvedValue({
      people: [
        { id: 1, name: "Sarah", media_count: 5, representative_detection_id: 1, crop_url: null },
      ],
      unnamed_clusters: [],
    });
    vi.mocked(api.searchMedia).mockImplementation(async (params) => ({
      results: [sampleItem],
      total: 1,
      limit: 50,
      offset: 0,
      parsed: {
        raw_query: params.q ?? "",
        person_names: params.q?.includes("Sarah") ? ["Sarah"] : [],
        date_from: params.q?.includes("2024") ? "2024-01-01T00:00:00+00:00" : null,
        date_to: params.q?.includes("2024") ? "2024-12-31T23:59:59+00:00" : null,
        semantic_text: params.q?.includes("beach") ? "beach" : "",
      },
    }));
    vi.mocked(api.getMediaDetail).mockResolvedValue({
      ...sampleItem,
      faces: [
        {
          id: 99,
          bbox: { x: 0.2, y: 0.2, w: 0.3, h: 0.3 },
          confidence: 0.98,
          person_id: null,
          person_name: null,
          cluster_id: null,
          manual_lock: false,
          ignored: false,
          crop_url: "/api/v1/faces/99/crop",
        },
      ],
    });
    vi.mocked(api.tagFace).mockResolvedValue({
      id: 2,
      name: "Uncle Bob",
      media_count: 1,
      representative_detection_id: 99,
      crop_url: "/api/v1/faces/99/crop",
    });

    render(<TimelinePage />);

    const searchInput = await screen.findByRole("searchbox");
    fireEvent.change(searchInput, { target: { value: "Sarah beach 2024" } });
    fireEvent.submit(searchInput.closest("form")!);

    expect(await screen.findByText(/Person: Sarah/i)).toBeInTheDocument();
    expect(screen.getByText(/Year: 2024/i)).toBeInTheDocument();

    const card = await screen.findByRole("button", { name: /beach\.jpg/i });
    fireEvent.click(card);

    fireEvent.click(await screen.findByRole("button", { name: /^Show faces$/i }));
    const overlay = await screen.findByRole("button", { name: /Tag face/i });
    fireEvent.click(overlay);

    const nameInput = await screen.findByPlaceholderText(/Person name/i);
    fireEvent.change(nameInput, { target: { value: "Uncle Bob" } });
    fireEvent.click(screen.getByRole("button", { name: /Save tag/i }));

    await waitFor(() => {
      expect(api.tagFace).toHaveBeenCalledWith(99, { person_name: "Uncle Bob" });
    });
    expect(await screen.findByText("Uncle Bob")).toBeInTheDocument();
  });

  it("renders recurring calendar hint chips and appends results via Load more", async () => {
    const mkItem = (id: number): api.MediaItem => ({
      id,
      uid: `m-${id}`,
      media_type: "photo",
      filename: `photo-${id}.jpg`,
      mime_type: "image/jpeg",
      size_bytes: 1024,
      width: 640,
      height: 480,
      captured_at: "2024-06-16T12:00:00+00:00",
      thumbnail_url: `/api/v1/media/m-${id}/thumbnail`,
      original_url: `/api/v1/media/m-${id}/original`,
      thumbnail_variant: "type1",
      indexed_status: "indexed",
    });

    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.searchMedia).mockImplementation(async (params) => ({
      results: params.offset === 1 ? [mkItem(2)] : [mkItem(1)],
      total: 2,
      limit: 60,
      offset: params.offset ?? 0,
      parsed: {
        raw_query: params.q ?? "",
        person_names: [],
        date_from: null,
        date_to: null,
        semantic_text: "",
        day_of_month: params.q?.includes("16th") ? 16 : null,
      },
    }));

    render(<TimelinePage />);
    expect(await screen.findByRole("button", { name: /photo-1\.jpg/i })).toBeInTheDocument();

    const searchInput = screen.getByRole("searchbox");
    fireEvent.change(searchInput, { target: { value: "on 16th of every month" } });
    fireEvent.submit(searchInput.closest("form")!);

    expect(await screen.findByText(/Day: 16th of every month/i)).toBeInTheDocument();

    const loadMoreBtn = await screen.findByRole("button", { name: /Load more \(1 \/ 2\)/i });
    fireEvent.click(loadMoreBtn);

    expect(await screen.findByRole("button", { name: /photo-2\.jpg/i })).toBeInTheDocument();
  });

  it("toggles Documents (OCR) filter and displays metadata and extracted OCR text in Lightbox", async () => {
    const docItem: api.MediaItem = {
      id: 42,
      uid: "doc-42",
      media_type: "photo",
      filename: "receipt.png",
      mime_type: "image/png",
      size_bytes: 2048,
      width: 1080,
      height: 1920,
      camera_model: "Pixel 9 Pro",
      proton_tags: ["screenshots"],
      ocr_text: "Invoice 2026\nTotal 49.99 EUR",
      ocr_status: "done",
      captured_at: "2026-01-16T12:00:00+00:00",
      thumbnail_url: "/api/v1/media/doc-42/thumbnail",
      original_url: "/api/v1/media/doc-42/original",
      thumbnail_variant: "type1",
      indexed_status: "indexed",
    };

    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.searchMedia).mockResolvedValue({
      results: [docItem],
      total: 1,
      limit: 60,
      offset: 0,
      parsed: {
        raw_query: "",
        person_names: [],
        date_from: null,
        date_to: null,
        semantic_text: "",
        tags: ["screenshots"],
        has_text: true,
      },
    });
    vi.mocked(api.getMediaDetail).mockResolvedValue({ ...docItem, faces: [] });

    render(<TimelinePage />);
    const docsBtn = await screen.findByRole("button", { name: /Documents \(OCR\)/i });
    fireEvent.click(docsBtn);
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith(
        expect.objectContaining({ has_text: true })
      );
    });

    fireEvent.click(await screen.findByRole("button", { name: /receipt\.png/i }));
    expect(await screen.findByText(/Pixel 9 Pro/i)).toBeInTheDocument();
    expect(screen.getByText(/1080 × 1920/i)).toBeInTheDocument();
    expect(screen.getByText(/Extracted text \(OCR\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Total 49\.99 EUR/i)).toBeInTheDocument();
  });

  it("folds people chips by default, expands with name/alias filtering, and retains selected extras", async () => {
    const manyPeople: api.Person[] = Array.from({ length: 12 }, (_, idx) => {
      const id = idx + 1;
      return {
        id,
        name: `Person ${id}`,
        media_count: 100 - id,
        representative_detection_id: id,
        crop_url: null,
        aliases: id === 11 ? [{ id: 101, alias: "Kiddo" }] : [],
      };
    });

    vi.mocked(api.listPeople).mockResolvedValue({
      people: manyPeople,
      unnamed_clusters: [],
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

    render(<TimelinePage />);

    // Collapsed by default: top 8 shown, Person 11 hidden, +4 more toggle present
    expect(await screen.findByRole("button", { name: /Person 1 \(99\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Person 8 \(92\)/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Person 11 \(89\)/i })).not.toBeInTheDocument();

    const expandBtn = screen.getByRole("button", { name: /\+4 more/i });
    expect(expandBtn).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(expandBtn);

    // Expanded: all 12 visible + filter input + Show less toggle
    expect(screen.getByRole("button", { name: /Person 11 \(89\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Person 12 \(88\)/i })).toBeInTheDocument();
    const collapseBtn = screen.getByRole("button", { name: /Show less/i });
    expect(collapseBtn).toHaveAttribute("aria-expanded", "true");

    // Filter by alias narrows visible chips
    const filterInput = screen.getByLabelText(/Filter people/i);
    fireEvent.change(filterInput, { target: { value: "kiddo" } });
    expect(screen.getByRole("button", { name: /Person 11 \(89\)/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Person 1 \(99\)/i })).not.toBeInTheDocument();

    // Selecting Person 11 searches by person_ids: [11]
    fireEvent.click(screen.getByRole("button", { name: /Person 11 \(89\)/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith(
        expect.objectContaining({ person_ids: [11] })
      );
    });

    // Collapsing keeps selected Person 11 visible and shows Clear people
    fireEvent.click(collapseBtn);
    expect(screen.getByRole("button", { name: /Person 11 \(89\)/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Person 12 \(88\)/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /\+3 more/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Clear people/i }));
    await waitFor(() => {
      expect(api.searchMedia).toHaveBeenCalledWith(
        expect.objectContaining({ person_ids: [] })
      );
    });
    expect(screen.queryByRole("button", { name: /Person 11 \(89\)/i })).not.toBeInTheDocument();
  });

  it("shows download status, thumbnail fallback, error alert, and retry in Lightbox", async () => {
    const sampleItem: api.MediaItem = {
      id: 77,
      uid: "m-77",
      media_type: "photo",
      filename: "sample.png",
      mime_type: "image/png",
      size_bytes: 2048,
      width: 1000,
      height: 800,
      captured_at: "2026-12-21T03:16:44+00:00",
      thumbnail_url: "/api/v1/media/m-77/thumbnail",
      original_url: "/api/v1/media/m-77/original",
      thumbnail_variant: "type2",
      indexed_status: "indexed",
    };

    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.searchMedia).mockResolvedValue({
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
    vi.mocked(api.getMediaDetail).mockResolvedValue({
      ...sampleItem,
      original_cached: false,
      faces: [],
    });

    render(<TimelinePage />);
    fireEvent.click(await screen.findByRole("button", { name: /sample\.png/i }));

    expect(
      await screen.findByText(/Downloading & decrypting original from Proton Drive \(2\.0 KB\)\.\.\./i)
    ).toBeInTheDocument();
    expect(screen.getByAltText("sample.png preview")).toHaveAttribute(
      "src",
      "/api/v1/media/m-77/thumbnail"
    );

    const dialog = screen.getByRole("dialog");
    const fullImg = within(dialog).getByAltText("sample.png");
    fireEvent.error(fullImg);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      /Could not download full resolution from Proton Drive — showing local thumbnail\./i
    );
    expect(within(dialog).getByAltText("sample.png preview")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: /^Retry$/i }));
    expect(
      await within(dialog).findByText(
        /Downloading & decrypting original from Proton Drive \(2\.0 KB\)\.\.\./i
      )
    ).toBeInTheDocument();

    const retriedImg = within(dialog).getByAltText("sample.png");
    expect(retriedImg).toHaveAttribute("src", "/api/v1/media/m-77/original?_r=1");
    fireEvent.load(retriedImg);

    expect(
      await within(dialog).findByText(/Full resolution loaded \(2\.0 KB\)/i)
    ).toBeInTheDocument();
    expect(within(dialog).queryByAltText("sample.png preview")).not.toBeInTheDocument();
  });

  it("navigates Lightbox with Prev/Next buttons, arrow keys, touch swipe, and Escape", async () => {
    const mkItem = (id: number): api.MediaItem => ({
      id,
      uid: `m-${id}`,
      media_type: "photo",
      filename: `photo-${id}.jpg`,
      mime_type: "image/jpeg",
      size_bytes: 1024,
      width: 640,
      height: 480,
      captured_at: "2024-06-16T12:00:00+00:00",
      thumbnail_url: `/api/v1/media/m-${id}/thumbnail`,
      original_url: `/api/v1/media/m-${id}/original`,
      thumbnail_variant: "type1",
      indexed_status: "indexed",
    });
    const item1 = mkItem(1);
    const item2 = mkItem(2);

    vi.mocked(api.listPeople).mockResolvedValue({ people: [], unnamed_clusters: [] });
    vi.mocked(api.searchMedia).mockResolvedValue({
      results: [item1, item2],
      total: 2,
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
    vi.mocked(api.getMediaDetail).mockImplementation(async (uid) => {
      const item = uid === "m-1" ? item1 : item2;
      return { ...item, faces: [] };
    });

    render(<TimelinePage />);
    fireEvent.click(await screen.findByRole("button", { name: /photo-1\.jpg/i }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("1 / 2")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /← Prev/i })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: /Next →/i })).not.toBeDisabled();

    // Arrow keys are ignored while focus is inside a text input.
    const searchbox = screen.getByRole("searchbox");
    searchbox.focus();
    fireEvent.keyDown(searchbox, { key: "ArrowRight" });
    expect(within(dialog).getByText("1 / 2")).toBeInTheDocument();
    expect(api.getMediaDetail).not.toHaveBeenCalledWith("m-2");

    // Modified arrow keys (Alt/Ctrl/Meta) must not hijack browser navigation.
    fireEvent.keyDown(window, { key: "ArrowRight", altKey: true });
    fireEvent.keyDown(window, { key: "ArrowRight", ctrlKey: true });
    expect(within(dialog).getByText("1 / 2")).toBeInTheDocument();
    expect(api.getMediaDetail).not.toHaveBeenCalledWith("m-2");

    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(within(dialog).getByText("2 / 2")).toBeInTheDocument();
    await waitFor(() => {
      expect(api.getMediaDetail).toHaveBeenCalledWith("m-2");
    });
    expect(within(dialog).getByRole("button", { name: /Next →/i })).toBeDisabled();

    const getStage = async () => {
      await waitFor(() => {
        expect(dialog.querySelector(".lightbox-stage")).not.toBeNull();
      });
      return dialog.querySelector(".lightbox-stage") as HTMLElement;
    };

    // Swipe right -> previous item; swipe left -> next item.
    let stage = await getStage();
    fireEvent.touchStart(stage, { touches: [{ clientX: 100, clientY: 60 }] });
    fireEvent.touchEnd(stage, { changedTouches: [{ clientX: 190, clientY: 64 }] });
    expect(within(dialog).getByText("1 / 2")).toBeInTheDocument();
    stage = await getStage();

    fireEvent.touchStart(stage, { touches: [{ clientX: 200, clientY: 60 }] });
    fireEvent.touchEnd(stage, { changedTouches: [{ clientX: 120, clientY: 62 }] });
    expect(within(dialog).getByText("2 / 2")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(within(dialog).getByText("1 / 2")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: /Next →/i }));
    expect(within(dialog).getByText("2 / 2")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: /← Prev/i }));
    expect(within(dialog).getByText("1 / 2")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: /Next →/i }));
    expect(within(dialog).getByText("2 / 2")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});
