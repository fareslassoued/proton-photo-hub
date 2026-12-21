import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "../api/client";
import { Lightbox } from "../components/Lightbox";

export function PeoplePage() {
  const [people, setPeople] = useState<api.Person[]>([]);
  const [clusters, setClusters] = useState<api.UnnamedCluster[]>([]);
  const [quickIndex, setQuickIndex] = useState<number | null>(null);
  const [nameInput, setNameInput] = useState("");
  const [mergeTargetId, setMergeTargetId] = useState("");
  const [personMergeTargets, setPersonMergeTargets] = useState<Record<number, string>>({});
  const [aliasDrafts, setAliasDrafts] = useState<Record<number, string>>({});
  const [clusterDraftNames, setClusterDraftNames] = useState<Record<number, string>>({});
  const [clusterMergeTargets, setClusterMergeTargets] = useState<Record<number, string>>({});
  const [visibleClusterCount, setVisibleClusterCount] = useState(40);
  const [inspectPerson, setInspectPerson] = useState<api.Person | null>(null);
  const [inspectItems, setInspectItems] = useState<api.MediaItem[]>([]);
  const [inspectTotal, setInspectTotal] = useState(0);
  const [inspectLoadingMore, setInspectLoadingMore] = useState(false);
  const [activeUid, setActiveUid] = useState<string | null>(null);
  const [busyClusterIds, setBusyClusterIds] = useState<
    Record<number, "merge" | "name" | "ignore">
  >({});
  const [busyPersonIds, setBusyPersonIds] = useState<Record<number, "alias" | "merge">>({});
  const [quickBusy, setQuickBusy] = useState<"name" | "merge" | "ignore" | null>(null);
  const [rematching, setRematching] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inspectRequestIdRef = useRef(0);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  function setClusterBusy(clusterId: number, action: "merge" | "name" | "ignore") {
    setBusyClusterIds((prev) => ({ ...prev, [clusterId]: action }));
  }

  function clearClusterBusy(clusterId: number) {
    setBusyClusterIds((prev) => {
      const next = { ...prev };
      delete next[clusterId];
      return next;
    });
  }

  function setPersonBusy(personId: number, action: "alias" | "merge") {
    setBusyPersonIds((prev) => ({ ...prev, [personId]: action }));
  }

  function clearPersonBusy(personId: number) {
    setBusyPersonIds((prev) => {
      const next = { ...prev };
      delete next[personId];
      return next;
    });
  }

  const load = useCallback(async (): Promise<api.PeopleResponse | null> => {
    try {
      const data = await api.listPeople();
      setPeople(data.people);
      setClusters(data.unnamed_clusters);
      return data;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load people");
      return null;
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const activeQuickCluster =
    quickIndex !== null && quickIndex >= 0 && quickIndex < clusters.length
      ? clusters[quickIndex]
      : null;

  function clampQuickIndexAfterRemoval(nextClusters: api.UnnamedCluster[]) {
    setQuickIndex((prev) => {
      if (prev === null || nextClusters.length === 0) return null;
      return Math.min(prev, nextClusters.length - 1);
    });
  }

  async function handleQuickName() {
    if (!activeQuickCluster || !nameInput.trim() || quickBusy) return;
    const cluster = activeQuickCluster;
    const trimmed = nameInput.trim();
    setQuickBusy("name");
    setError(null);
    setNotice(null);
    try {
      const updated = await api.nameCluster(cluster.id, trimmed);
      setNameInput("");
      setClusters((prev) => prev.filter((item) => item.id !== cluster.id));
      setNotice(
        `Named ${cluster.detection_count} faces as ${updated.name} (now ${updated.media_count} photos)`
      );
      const data = await load();
      if (data) clampQuickIndexAfterRemoval(data.unnamed_clusters);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to name cluster");
    } finally {
      setQuickBusy(null);
    }
  }

  async function handleQuickMerge() {
    if (!activeQuickCluster || !mergeTargetId || quickBusy) return;
    const cluster = activeQuickCluster;
    const targetId = Number(mergeTargetId);
    setQuickBusy("merge");
    setError(null);
    setNotice(null);
    try {
      const updated = await api.mergeClusterIntoPerson(cluster.id, targetId);
      setMergeTargetId("");
      setClusters((prev) => prev.filter((item) => item.id !== cluster.id));
      setPeople((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(
        `Added ${cluster.detection_count} faces to ${updated.name} (now ${updated.media_count} photos)`
      );
      const data = await load();
      if (data) clampQuickIndexAfterRemoval(data.unnamed_clusters);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to merge cluster");
    } finally {
      setQuickBusy(null);
    }
  }

  async function handleQuickIgnore() {
    if (!activeQuickCluster || quickBusy) return;
    const cluster = activeQuickCluster;
    setQuickBusy("ignore");
    setError(null);
    setNotice(null);
    try {
      await api.ignoreCluster(cluster.id);
      setClusters((prev) => prev.filter((item) => item.id !== cluster.id));
      setNotice(`Ignored cluster (${cluster.detection_count} faces)`);
      const data = await load();
      if (data) clampQuickIndexAfterRemoval(data.unnamed_clusters);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to ignore cluster");
    } finally {
      setQuickBusy(null);
    }
  }

  async function handleMergePerson(sourcePersonId: number) {
    const targetRaw = personMergeTargets[sourcePersonId];
    if (!targetRaw || busyPersonIds[sourcePersonId]) return;
    const targetId = Number(targetRaw);
    const sourcePerson = people.find((person) => person.id === sourcePersonId);
    setPersonBusy(sourcePersonId, "merge");
    setError(null);
    setNotice(null);
    try {
      const updated = await api.mergePeople(sourcePersonId, targetId);
      setPersonMergeTargets((prev) => {
        const next = { ...prev };
        delete next[sourcePersonId];
        return next;
      });
      if (inspectPerson?.id === sourcePersonId) {
        inspectRequestIdRef.current += 1;
        setInspectPerson(null);
        setInspectItems([]);
        setInspectTotal(0);
        setInspectLoadingMore(false);
      }
      setNotice(
        sourcePerson
          ? `Merged ${sourcePerson.name} into ${updated.name} (now ${updated.media_count} photos)`
          : `Merged into ${updated.name} (now ${updated.media_count} photos)`
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to merge person");
    } finally {
      clearPersonBusy(sourcePersonId);
    }
  }

  const anyMutationBusy =
    rematching ||
    Boolean(quickBusy) ||
    Object.keys(busyClusterIds).length > 0 ||
    Object.keys(busyPersonIds).length > 0;

  async function handleRematchFaces() {
    if (anyMutationBusy) return;
    setRematching(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.rematchPeople();
      setNotice(
        `Re-matched ${result.matched_faces} faces across ${result.people_updated} people (${result.new_clusters} new clusters)`
      );
      const data = await load();
      if (data) clampQuickIndexAfterRemoval(data.unnamed_clusters);
      if (inspectPerson) {
        const requestId = ++inspectRequestIdRef.current;
        const targetLimit = Math.max(60, inspectItems.length);
        const res = await api.searchMedia({
          person_ids: [inspectPerson.id],
          limit: targetLimit,
          offset: 0,
        });
        if (requestId === inspectRequestIdRef.current) {
          setInspectItems(res.results);
          setInspectTotal(res.total);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to re-match faces");
    } finally {
      setRematching(false);
    }
  }

  async function handleInspectPerson(person: api.Person) {
    const requestId = ++inspectRequestIdRef.current;
    setInspectPerson(person);
    setInspectItems([]);
    setInspectTotal(0);
    setInspectLoadingMore(false);
    try {
      const res = await api.searchMedia({ person_ids: [person.id], limit: 60, offset: 0 });
      if (requestId !== inspectRequestIdRef.current) return;
      setInspectItems(res.results);
      setInspectTotal(res.total);
    } catch (err) {
      if (requestId !== inspectRequestIdRef.current) return;
      setError(err instanceof Error ? err.message : "Failed to load person photos");
    }
  }

  async function handleInspectLoadMore() {
    if (!inspectPerson || inspectLoadingMore) return;
    const requestId = ++inspectRequestIdRef.current;
    setInspectLoadingMore(true);
    try {
      const res = await api.searchMedia({
        person_ids: [inspectPerson.id],
        limit: 60,
        offset: inspectItems.length,
      });
      if (requestId !== inspectRequestIdRef.current) return;
      setInspectItems((prev) => [...prev, ...res.results]);
      setInspectTotal(res.total);
    } catch (err) {
      if (requestId !== inspectRequestIdRef.current) return;
      setError(err instanceof Error ? err.message : "Failed to load more person photos");
    } finally {
      if (requestId === inspectRequestIdRef.current) setInspectLoadingMore(false);
    }
  }

  async function handleAddAlias(personId: number) {
    const draft = (aliasDrafts[personId] ?? "").trim();
    if (!draft || busyPersonIds[personId]) return;
    setPersonBusy(personId, "alias");
    setError(null);
    setNotice(null);
    try {
      const updated = await api.addPersonAlias(personId, draft);
      setAliasDrafts((prev) => ({ ...prev, [personId]: "" }));
      setNotice(`Added alias "${draft}" to ${updated.name}`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add alias");
    } finally {
      clearPersonBusy(personId);
    }
  }

  async function handleRemoveAlias(personId: number, aliasId: number) {
    if (busyPersonIds[personId]) return;
    setPersonBusy(personId, "alias");
    setError(null);
    setNotice(null);
    try {
      const updated = await api.removePersonAlias(personId, aliasId);
      setNotice(`Removed alias from ${updated.name}`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove alias");
    } finally {
      clearPersonBusy(personId);
    }
  }

  async function handleMergeClusterCard(clusterId: number) {
    const targetRaw = clusterMergeTargets[clusterId];
    if (!targetRaw || busyClusterIds[clusterId]) return;
    const targetId = Number(targetRaw);
    const cluster = clusters.find((item) => item.id === clusterId);
    setClusterBusy(clusterId, "merge");
    setError(null);
    setNotice(null);
    try {
      const updated = await api.mergeClusterIntoPerson(clusterId, targetId);
      setClusterMergeTargets((prev) => {
        const next = { ...prev };
        delete next[clusterId];
        return next;
      });
      setClusters((prev) => prev.filter((item) => item.id !== clusterId));
      setPeople((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(
        cluster
          ? `Added ${cluster.detection_count} faces to ${updated.name} (now ${updated.media_count} photos)`
          : `Added cluster to ${updated.name} (now ${updated.media_count} photos)`
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add cluster to person");
    } finally {
      clearClusterBusy(clusterId);
    }
  }

  async function handleNameClusterCard(clusterId: number) {
    const trimmed = (clusterDraftNames[clusterId] ?? "").trim();
    if (!trimmed || busyClusterIds[clusterId]) return;
    const cluster = clusters.find((item) => item.id === clusterId);
    setClusterBusy(clusterId, "name");
    setError(null);
    setNotice(null);
    try {
      const updated = await api.nameCluster(clusterId, trimmed);
      setClusterDraftNames((prev) => {
        const next = { ...prev };
        delete next[clusterId];
        return next;
      });
      setClusters((prev) => prev.filter((item) => item.id !== clusterId));
      setNotice(
        cluster
          ? `Named ${cluster.detection_count} faces as ${updated.name} (now ${updated.media_count} photos)`
          : `Named cluster as ${updated.name} (now ${updated.media_count} photos)`
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to name cluster");
    } finally {
      clearClusterBusy(clusterId);
    }
  }

  async function handleIgnoreClusterCard(clusterId: number) {
    if (busyClusterIds[clusterId]) return;
    const cluster = clusters.find((item) => item.id === clusterId);
    setClusterBusy(clusterId, "ignore");
    setError(null);
    setNotice(null);
    try {
      await api.ignoreCluster(clusterId);
      setClusters((prev) => prev.filter((item) => item.id !== clusterId));
      setNotice(
        cluster ? `Ignored cluster (${cluster.detection_count} faces)` : "Ignored cluster"
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to ignore cluster");
    } finally {
      clearClusterBusy(clusterId);
    }
  }

  return (
    <section className="page">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>People &amp; Face Onboarding</h2>
        <div className="row">
          <button
            type="button"
            className="secondary"
            disabled={anyMutationBusy}
            onClick={() => void handleRematchFaces()}
          >
            {rematching ? "Re-matching..." : "Re-match faces"}
          </button>
          {clusters.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setQuickIndex(0);
                setNameInput("");
              }}
            >
              Quick Label ({clusters.length})
            </button>
          )}
        </div>
      </div>

      {error && <p className="error">{error}</p>}

      {activeQuickCluster && quickIndex !== null && (
        <div
          className={`panel${quickBusy ? " panel-busy" : ""}`}
          style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
        >
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong>
              Quick Label ({quickIndex + 1} / {clusters.length}) — {activeQuickCluster.detection_count} faces
            </strong>
            <button
              type="button"
              className="secondary"
              disabled={Boolean(quickBusy) || rematching}
              onClick={() => setQuickIndex(null)}
            >
              Exit
            </button>
          </div>
          <div className="crop-strip">
            {activeQuickCluster.sample_crop_urls.map((url, idx) => (
              <img key={url} src={url} alt={`Face preview ${idx + 1}`} className="face-crop" />
            ))}
          </div>
          <div className="row">
            <input
              type="text"
              aria-label="Name for cluster"
              placeholder="e.g. Leo, Sarah, Mom"
              value={nameInput}
              disabled={Boolean(quickBusy) || rematching}
              onChange={(e) => setNameInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void handleQuickName();
                }
              }}
            />
            <button
              type="button"
              disabled={!nameInput.trim() || Boolean(quickBusy) || rematching}
              onClick={() => void handleQuickName()}
            >
              {quickBusy === "name" ? "Naming..." : "Name"}
            </button>
            {people.length > 0 && (
              <>
                <select
                  aria-label="Merge into existing person"
                  value={mergeTargetId}
                  disabled={Boolean(quickBusy) || rematching}
                  onChange={(e) => setMergeTargetId(e.target.value)}
                >
                  <option value="">Merge into...</option>
                  {people.map((person) => (
                    <option key={person.id} value={person.id}>
                      {person.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className={mergeTargetId ? undefined : "secondary"}
                  disabled={!mergeTargetId || Boolean(quickBusy) || rematching}
                  onClick={() => void handleQuickMerge()}
                >
                  {quickBusy === "merge" ? "Merging..." : "Merge"}
                </button>
              </>
            )}
            <button
              type="button"
              className="secondary"
              disabled={Boolean(quickBusy) || rematching}
              onClick={() => void handleQuickIgnore()}
            >
              {quickBusy === "ignore" ? "Ignoring..." : "Ignore"}
            </button>
            <button
              type="button"
              className="secondary"
              disabled={Boolean(quickBusy) || rematching}
              onClick={() =>
                setQuickIndex((prev) =>
                  prev === null || prev + 1 >= clusters.length ? null : prev + 1
                )
              }
            >
              Skip
            </button>
          </div>
          {quickBusy && (
            <div className="status-inline" role="status">
              {quickBusy === "merge"
                ? "Merging faces into existing person..."
                : quickBusy === "name"
                  ? "Saving cluster name..."
                  : "Ignoring cluster..."}
            </div>
          )}
        </div>
      )}

      <div>
        <h3>Named People</h3>
        {people.length === 0 ? (
          <p className="muted">No named people yet. Run Quick Label or tag a face in the lightbox.</p>
        ) : (
          <div className="card-grid">
            {people.map((person) => {
              const personBusy = busyPersonIds[person.id];
              return (
                <div
                  key={person.id}
                  className={`panel${personBusy ? " panel-busy" : ""}`}
                  style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}
                >
                  <div className="row">
                    {person.crop_url && (
                      <img
                        src={person.crop_url}
                        alt={person.name}
                        className="face-crop"
                        loading="lazy"
                      />
                    )}
                    <div>
                      <strong>{person.name}</strong>
                      <div className="muted">{person.media_count} photos</div>
                    </div>
                  </div>
                  {(person.aliases?.length ?? 0) > 0 && (
                    <div className="row" style={{ gap: "0.35rem" }}>
                      {person.aliases?.map((alias) => (
                        <span key={alias.id} className="hint-chip" style={{ gap: "0.35rem" }}>
                          {alias.alias}
                          <button
                            type="button"
                            className="secondary"
                            aria-label={`Remove alias ${alias.alias} from ${person.name}`}
                            disabled={Boolean(personBusy) || rematching}
                            style={{ padding: "0 0.35rem", fontSize: "0.75rem", lineHeight: 1.2 }}
                            onClick={() => void handleRemoveAlias(person.id, alias.id)}
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                  <div className="row">
                    <input
                      type="text"
                      aria-label={`Add alias for ${person.name}`}
                      placeholder="Add alias (e.g. nickname, baby)"
                      value={aliasDrafts[person.id] ?? ""}
                      disabled={Boolean(personBusy) || rematching}
                      onChange={(e) =>
                        setAliasDrafts((prev) => ({ ...prev, [person.id]: e.target.value }))
                      }
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          void handleAddAlias(person.id);
                        }
                      }}
                    />
                    <button
                      type="button"
                      className="secondary"
                      disabled={
                        !(aliasDrafts[person.id] ?? "").trim() || Boolean(personBusy) || rematching
                      }
                      onClick={() => void handleAddAlias(person.id)}
                    >
                      {personBusy === "alias" ? "Saving..." : "Add alias"}
                    </button>
                  </div>
                  <div className="row">
                    <button
                      type="button"
                      className="secondary"
                      disabled={Boolean(personBusy) || rematching}
                      onClick={() => void handleInspectPerson(person)}
                    >
                      View photos
                    </button>
                    {people.length > 1 && (
                      <>
                        <select
                          aria-label={`Merge ${person.name} into`}
                          value={personMergeTargets[person.id] ?? ""}
                          disabled={Boolean(personBusy) || rematching}
                          onChange={(e) =>
                            setPersonMergeTargets((prev) => ({
                              ...prev,
                              [person.id]: e.target.value,
                            }))
                          }
                        >
                          <option value="">Merge into...</option>
                          {people
                            .filter((other) => other.id !== person.id)
                            .map((other) => (
                              <option key={other.id} value={other.id}>
                                {other.name}
                              </option>
                            ))}
                        </select>
                        <button
                          type="button"
                          className="secondary"
                          disabled={
                            !personMergeTargets[person.id] || Boolean(personBusy) || rematching
                          }
                          onClick={() => void handleMergePerson(person.id)}
                        >
                          {personBusy === "merge" ? "Merging..." : "Merge person"}
                        </button>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {inspectPerson && (
        <div className="panel" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h3>
              {inspectPerson.name} — {inspectItems.length} / {inspectTotal} photos (click to reassign
              or split faces)
            </h3>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                inspectRequestIdRef.current += 1;
                setInspectPerson(null);
                setInspectItems([]);
                setInspectTotal(0);
                setInspectLoadingMore(false);
              }}
            >
              Close
            </button>
          </div>
          <div className="media-grid">
            {inspectItems.map((item) => (
              <button
                key={item.uid}
                type="button"
                className="media-card"
                onClick={() => setActiveUid(item.uid)}
              >
                <img src={item.thumbnail_url} alt={item.filename} loading="lazy" />
                <div className="media-card-meta">{item.filename}</div>
              </button>
            ))}
          </div>
          {inspectItems.length < inspectTotal && (
            <div className="row" style={{ justifyContent: "center" }}>
              <button
                type="button"
                className="secondary"
                disabled={inspectLoadingMore}
                onClick={() => void handleInspectLoadMore()}
              >
                {inspectLoadingMore
                  ? "Loading..."
                  : `Load more (${inspectItems.length} / ${inspectTotal})`}
              </button>
            </div>
          )}
        </div>
      )}

      <div>
        <h3>Unnamed Face Clusters (largest first)</h3>
        {clusters.length === 0 ? (
          <p className="muted">No unnamed clusters pending review.</p>
        ) : (
          <>
            <div className="card-grid">
              {clusters.slice(0, visibleClusterCount).map((cluster) => {
                const busyAction = busyClusterIds[cluster.id];
                const selectedMergeId = clusterMergeTargets[cluster.id] ?? "";
                const selectedMergePerson = selectedMergeId
                  ? people.find((person) => person.id === Number(selectedMergeId))
                  : undefined;
                return (
                  <div
                    key={cluster.id}
                    className={`panel${busyAction ? " panel-busy" : ""}`}
                    style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}
                  >
                    <strong>{cluster.detection_count} faces</strong>
                    <div className="crop-strip">
                      {cluster.sample_crop_urls.map((url, idx) => (
                        <img
                          key={url}
                          src={url}
                          alt={`Face preview ${cluster.id}-${idx + 1}`}
                          className="face-crop"
                          loading="lazy"
                        />
                      ))}
                    </div>
                    {people.length > 0 && (
                      <div className="row">
                        <select
                          aria-label={`Add cluster ${cluster.id} to existing person`}
                          value={selectedMergeId}
                          disabled={Boolean(busyAction) || rematching}
                          onChange={(e) =>
                            setClusterMergeTargets((prev) => ({
                              ...prev,
                              [cluster.id]: e.target.value,
                            }))
                          }
                        >
                          <option value="">Add to existing...</option>
                          {people.map((person) => (
                            <option key={person.id} value={person.id}>
                              {person.name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          className={selectedMergeId ? undefined : "secondary"}
                          disabled={!selectedMergeId || Boolean(busyAction) || rematching}
                          onClick={() => void handleMergeClusterCard(cluster.id)}
                        >
                          {busyAction === "merge" ? "Adding..." : "Add to person"}
                        </button>
                      </div>
                    )}
                    <div className="row">
                      <input
                        type="text"
                        placeholder="Name..."
                        value={clusterDraftNames[cluster.id] ?? ""}
                        disabled={Boolean(busyAction) || rematching}
                        onChange={(e) =>
                          setClusterDraftNames((prev) => ({
                            ...prev,
                            [cluster.id]: e.target.value,
                          }))
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            void handleNameClusterCard(cluster.id);
                          }
                        }}
                      />
                      <button
                        type="button"
                        disabled={
                          !(clusterDraftNames[cluster.id] ?? "").trim() ||
                          Boolean(busyAction) ||
                          rematching
                        }
                        onClick={() => void handleNameClusterCard(cluster.id)}
                      >
                        {busyAction === "name" ? "Saving..." : "Save"}
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        disabled={Boolean(busyAction) || rematching}
                        onClick={() => void handleIgnoreClusterCard(cluster.id)}
                      >
                        {busyAction === "ignore" ? "Ignoring..." : "Ignore"}
                      </button>
                    </div>
                    {busyAction && (
                      <div className="status-inline" role="status">
                        {busyAction === "merge"
                          ? `Adding faces to ${selectedMergePerson?.name ?? "person"}...`
                          : busyAction === "name"
                            ? "Saving name..."
                            : "Ignoring cluster..."}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
            {visibleClusterCount < clusters.length && (
              <div className="row" style={{ justifyContent: "center", marginTop: "1rem" }}>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setVisibleClusterCount((prev) => prev + 40)}
                >
                  Show more clusters ({visibleClusterCount} / {clusters.length})
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {activeUid && (
        <Lightbox
          mediaUid={activeUid}
          items={inspectItems}
          onNavigate={(uid) => setActiveUid(uid)}
          people={people}
          onClose={() => setActiveUid(null)}
          onTagged={async () => {
            await load();
            if (inspectPerson) {
              const requestId = ++inspectRequestIdRef.current;
              const targetLimit = Math.max(60, inspectItems.length);
              const res = await api.searchMedia({
                person_ids: [inspectPerson.id],
                limit: targetLimit,
                offset: 0,
              });
              if (requestId !== inspectRequestIdRef.current) return;
              setInspectItems(res.results);
              setInspectTotal(res.total);
            }
          }}
        />
      )}

      {notice && (
        <div className="toast toast-ok" role="status">
          <span>{notice}</span>
          <button
            type="button"
            className="secondary"
            aria-label="Dismiss notification"
            onClick={() => setNotice(null)}
          >
            ×
          </button>
        </div>
      )}

      {error && (
        <div className="toast toast-error" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="secondary"
            aria-label="Dismiss error"
            onClick={() => setError(null)}
          >
            ×
          </button>
        </div>
      )}
    </section>
  );
}
