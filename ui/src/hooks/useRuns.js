import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext.jsx";
import { deriveRunPhase, RUN_PHASES } from "../lib/runPhase.js";
import { usePolling } from "./usePolling.js";

export function useRuns() {
  const { request, status } = useAuth();
  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchRuns = useCallback(
    async (signal) => {
      if (status !== "authenticated") return;
      try {
        const data = await request("/v1/runs", { signal });
        setRuns(data.runs || []);
        setError(null);
      } catch (err) {
        if (err?.name !== "AbortError") setError(err);
      } finally {
        setLoading(false);
      }
    },
    [request, status]
  );

  useEffect(() => {
    fetchRuns();
  }, [fetchRuns]);

  const hasActive = runs.some((r) => r.status === "queued" || r.status === "running");
  usePolling(fetchRuns, { enabled: status === "authenticated" && hasActive, intervalMs: 5000 });

  return { runs, loading, error, refetch: fetchRuns };
}

export function useRunDetails(runs) {
  const { request, status } = useAuth();
  const [detailsMap, setDetailsMap] = useState({});
  const inFlightRef = useRef(new Set());

  useEffect(() => {
    if (status !== "authenticated" || !runs?.length) return;
    const targets = runs
      .filter((r) => (r.status === "waiting_approval" || r.status === "completed") && !detailsMap[r.run_id])
      .map((r) => r.run_id)
      .filter((id) => !inFlightRef.current.has(id))
      .slice(0, 4);

    if (targets.length === 0) return;
    targets.forEach((id) => inFlightRef.current.add(id));

    Promise.all(
      targets.map((id) =>
        request(`/v1/runs/${id}`)
          .then((d) => ({ id, d }))
          .catch(() => null)
      )
    ).then((results) => {
      const updates = {};
      for (const res of results) {
        if (res) updates[res.id] = res.d;
      }
      targets.forEach((id) => inFlightRef.current.delete(id));
      if (Object.keys(updates).length > 0) {
        setDetailsMap((prev) => ({ ...prev, ...updates }));
      }
    });
  }, [runs, status, request, detailsMap]);

  return detailsMap;
}

export function useRun(runId) {
  const { request, status } = useAuth();
  const [run, setRun] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchRun = useCallback(
    async (signal) => {
      if (status !== "authenticated" || !runId) return;
      try {
        const data = await request(`/v1/runs/${runId}`, { signal });
        setRun(data);
        setError(null);
      } catch (err) {
        if (err?.name !== "AbortError") setError(err);
      } finally {
        setLoading(false);
      }
    },
    [request, status, runId]
  );

  useEffect(() => {
    setLoading(true);
    fetchRun();
  }, [fetchRun]);

  const phase = deriveRunPhase(run);
  const shouldPoll = [
    RUN_PHASES.QUEUED,
    RUN_PHASES.RUNNING,
    RUN_PHASES.QUEUED_PUBLISH,
    RUN_PHASES.PUBLISHING,
  ].includes(phase);

  const { retrying } = usePolling(fetchRun, {
    enabled: status === "authenticated" && Boolean(runId) && shouldPoll,
    intervalMs: 2000,
  });

  return { run, phase, loading, error, retrying, refetch: fetchRun };
}

export function useGithubIntegrations() {
  const { request, status } = useAuth();
  const [integrations, setIntegrations] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchIntegrations = useCallback(async () => {
    if (status !== "authenticated") return;
    setLoading(true);
    try {
      const data = await request("/v1/integrations/github");
      setIntegrations(data.integrations || []);
      setError(null);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [request, status]);

  useEffect(() => {
    fetchIntegrations();
  }, [fetchIntegrations]);

  return { integrations, loading, error, refetch: fetchIntegrations };
}
