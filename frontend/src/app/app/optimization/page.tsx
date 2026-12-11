"use client";

import React, { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { apiClient } from "@/lib/api";
import type {
  JobStatusResponse,
  OptimizationEvaluateResponse,
  PredictiveOptimizationResponse,
} from "@/types/api";
import { MapLibreView } from "@/components/MapLibreView";
import { EmptyState, ErrorBanner, LoadingSkeleton, StatusBadge } from "@/components/UiPrimitives";
import { formatEvidenceQuality, formatMetricLabel, sanitizePlannerText } from "@/lib/displayMapping";

export default function OptimizationStudioPage() {
  const [originStopId, setOriginStopId] = useState("20623");
  const [destinationStopId, setDestinationStopId] = useState("20686");
  const [maxDetourRatio, setMaxDetourRatio] = useState(1.5);
  const [targetCandidates, setTargetCandidates] = useState(3);
  const [detourWeight, setDetourWeight] = useState(0.6);
  const [diversityWeight, setDiversityWeight] = useState(0.4);
  const [asyncMode, setAsyncMode] = useState(true);
  const [predictiveMode, setPredictiveMode] = useState(false);
  const [profile, setProfile] = useState<
    "BALANCED" | "FASTEST" | "SHORTEST" | "LOW_RISK" | "TRAFFIC_RESILIENT" | "DEMAND_AWARE"
  >("BALANCED");
  const [horizonMinutes, setHorizonMinutes] = useState<15 | 30 | 60>(15);

  const [jobStatus, setJobStatus] = useState<JobStatusResponse | null>(null);
  const [result, setResult] = useState<OptimizationEvaluateResponse | null>(null);
  const [predictiveResult, setPredictiveResult] = useState<PredictiveOptimizationResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const applyJobUpdate = (j: JobStatusResponse) => {
    setJobStatus(j);
    if (j.status === "COMPLETED" && j.result) {
      if (j.job_type === "optimization_predictive") {
        setPredictiveResult(j.result as PredictiveOptimizationResponse);
      } else {
        setResult(j.result as OptimizationEvaluateResponse);
      }
      setLoading(false);
    } else if (j.status === "FAILED") {
      setError(j.error || "Optimization job failed.");
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!jobStatus || (jobStatus.status !== "PENDING" && jobStatus.status !== "RUNNING")) return;
    const timer = setInterval(() => {
      apiClient
        .getJobStatus(jobStatus.job_id)
        .then(applyJobUpdate)
        .catch((err: unknown) => {
          setError(err instanceof Error ? err.message : "Failed to poll job status.");
          setLoading(false);
        });
    }, 1500);
    return () => clearInterval(timer);
  }, [jobStatus]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setResult(null);
    setPredictiveResult(null);
    setJobStatus(null);

    if (predictiveMode) {
      apiClient
        .evaluatePredictiveOptimization({
          origin_stop_id: originStopId.trim(),
          destination_stop_id: destinationStopId.trim(),
          candidate_count: targetCandidates,
          forecast_horizon_minutes: horizonMinutes,
          profile,
          max_detour_ratio: maxDetourRatio,
          async_mode: asyncMode,
        })
        .then((res) => {
          if ("job_id" in res) {
            applyJobUpdate(res);
          } else {
            setPredictiveResult(res);
            setLoading(false);
          }
        })
        .catch((err: unknown) => {
          setError(err instanceof Error ? err.message : "Predictive optimization request failed.");
          setLoading(false);
        });
      return;
    }

    apiClient
      .evaluateOptimization({
        origin_stop_id: originStopId.trim(),
        destination_stop_id: destinationStopId.trim(),
        max_detour_ratio: maxDetourRatio,
        target_candidates: targetCandidates,
        detour_weight: detourWeight,
        diversity_weight: diversityWeight,
        async_mode: asyncMode,
      })
      .then((res) => {
        if ("job_id" in res) {
          applyJobUpdate(res);
        } else {
          setResult(res);
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Optimization request failed.");
        setLoading(false);
      });
  };

  return (
    <div className="space-y-5">
      <div className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600">
        <strong className="text-[#0f294a]">Scope Notice:</strong> Generates restriction-aware road corridor
        alternatives (via-node + via-way enforced). Does not fabricate travel-time savings, passenger demand, or
        operational approval.
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        {/* Controls */}
        <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-semibold text-[#0f294a]">Corridor Optimization Parameters</h2>

          <div className="flex rounded-md border border-slate-200 bg-slate-50 p-1 text-xs font-semibold">
            <button
              type="button"
              onClick={() => setPredictiveMode(false)}
              className={`flex-1 rounded py-1.5 ${
                !predictiveMode ? "bg-[#0f294a] text-white" : "text-slate-600"
              }`}
            >
              Standard Diversity
            </button>
            <button
              type="button"
              onClick={() => setPredictiveMode(true)}
              className={`flex-1 rounded py-1.5 ${
                predictiveMode ? "bg-[#0f294a] text-white" : "text-slate-600"
              }`}
            >
              Predictive Multi-Obj
            </button>
          </div>

          {predictiveMode ? (
            <div className="space-y-3 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
              <div>
                <label className="block font-medium text-slate-700">Optimization Profile</label>
                <select
                  value={profile}
                  onChange={(e) => setProfile(e.target.value as typeof profile)}
                  className="mt-1 w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  <option value="BALANCED">BALANCED</option>
                  <option value="FASTEST">FASTEST</option>
                  <option value="SHORTEST">SHORTEST</option>
                  <option value="LOW_RISK">LOW_RISK</option>
                  <option value="TRAFFIC_RESILIENT">TRAFFIC_RESILIENT</option>
                  <option value="DEMAND_AWARE">DEMAND_AWARE</option>
                </select>
              </div>
              <div>
                <label className="block font-medium text-slate-700">Forecast Horizon</label>
                <div className="mt-1 flex gap-1.5">
                  {([15, 30, 60] as const).map((h) => (
                    <button
                      key={h}
                      type="button"
                      onClick={() => setHorizonMinutes(h)}
                      className={`flex-1 rounded py-1 font-semibold ${
                        horizonMinutes === h
                          ? "bg-[#0f294a] text-white"
                          : "border border-slate-300 bg-white text-slate-700"
                      }`}
                    >
                      {h}m
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : null}

          <div>
            <label className="block text-xs font-medium text-slate-700">Origin Stop ID</label>
            <input
              type="text"
              value={originStopId}
              onChange={(e) => setOriginStopId(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 px-3 py-1.5 text-sm focus:border-[#0f294a] focus:outline-none"
              placeholder="e.g. 20623 (Banashankari)"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">Destination Stop ID</label>
            <input
              type="text"
              value={destinationStopId}
              onChange={(e) => setDestinationStopId(e.target.value)}
              className="mt-1 w-full rounded border border-slate-300 px-3 py-1.5 text-sm focus:border-[#0f294a] focus:outline-none"
              placeholder="e.g. 20686 (BTM Layout)"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Max Detour Ratio: <strong>{maxDetourRatio.toFixed(2)}x</strong>
            </label>
            <input
              type="range"
              min={1.0}
              max={2.5}
              step={0.05}
              value={maxDetourRatio}
              onChange={(e) => setMaxDetourRatio(Number(e.target.value))}
              className="mt-1 w-full accent-[#0f294a]"
            />
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-[11px] font-medium text-slate-700">Candidates</label>
              <input
                type="number"
                min={1}
                max={5}
                value={targetCandidates}
                onChange={(e) => setTargetCandidates(Number(e.target.value))}
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-slate-700">Detour Wt</label>
              <input
                type="number"
                min={0}
                max={1}
                step={0.1}
                value={detourWeight}
                onChange={(e) => setDetourWeight(Number(e.target.value))}
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-slate-700">Diversity Wt</label>
              <input
                type="number"
                min={0}
                max={1}
                step={0.1}
                value={diversityWeight}
                onChange={(e) => setDiversityWeight(Number(e.target.value))}
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-xs"
              />
            </div>
          </div>

          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={asyncMode}
              onChange={(e) => setAsyncMode(e.target.checked)}
              className="accent-[#0f294a]"
            />
            Run asynchronously (non-blocking job polling)
          </label>

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded bg-[#0f294a] px-4 py-2 text-sm font-semibold text-white hover:bg-[#1e3a5f] disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            <span>{loading ? "Evaluating..." : "Generate Alternatives"}</span>
          </button>

          {jobStatus ? (
            <div className="rounded border border-slate-200 bg-slate-50 p-2.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[11px]">{jobStatus.job_id}</span>
                <StatusBadge status={jobStatus.status} />
              </div>
            </div>
          ) : null}
        </form>

        {/* Map + Results */}
        <div className="space-y-4 lg:col-span-2">
          {error ? <ErrorBanner message={error} /> : null}
          {loading ? <LoadingSkeleton rows={4} /> : null}

          <MapLibreView
            alternativeGeoJSON={result?.geojson || predictiveResult?.geojson || null}
            showRoutes={false}
            showStops={false}
            showAlternatives={true}
            heightClass="h-[360px]"
          />

          {predictiveResult ? (
            <div className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                <div>
                  <h3 className="text-sm font-semibold text-[#0f294a]">
                    Predictive Multi-Objective Ranking ({predictiveResult.profile} ·{" "}
                    {predictiveResult.forecast_horizon_minutes}m)
                  </h3>
                  <p className="text-xs text-slate-500">
                    Evaluation Mode: <strong>{formatEvidenceQuality(predictiveResult.evaluation_mode)}</strong> · Baseline:{" "}
                    {predictiveResult.baseline_distance_m != null
                      ? `${(predictiveResult.baseline_distance_m / 1000).toFixed(2)} km`
                      : "N/A"}
                  </p>
                </div>
                <StatusBadge
                  status={
                    predictiveResult.evaluation_mode === "PREDICTIVE_EVIDENCE_BACKED"
                      ? "FORECAST"
                      : predictiveResult.evaluation_mode === "LIMITED_EVIDENCE"
                        ? "DEGRADED_FALLBACK"
                        : "UNAVAILABLE"
                  }
                />
              </div>

              {predictiveResult.warnings.length > 0 || predictiveResult.missing_evidence.length > 0 ? (
                <div className="space-y-1 rounded border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">
                  {predictiveResult.warnings.map((w, i) => (
                    <p key={`w-${i}`}>{sanitizePlannerText(w)}</p>
                  ))}
                  {predictiveResult.missing_evidence.length > 0 ? (
                    <p className="font-medium">
                      Incomplete / Missing Evidence: {predictiveResult.missing_evidence.map((m) => formatMetricLabel(m)).join(" · ")}
                    </p>
                  ) : null}
                </div>
              ) : null}

              {predictiveResult.candidates.length > 0 ? (
                <div className="grid grid-cols-1 gap-2 rounded border border-slate-100 bg-slate-50 p-2.5 text-[11px] text-slate-700 md:grid-cols-2">
                  <div>
                    <span className="font-semibold text-[#0f294a]">Effective Weights: </span>
                    {Object.entries(predictiveResult.candidates[0].applied_weights)
                      .map(([k, v]) => `${formatMetricLabel(k)}: ${(v * 100).toFixed(1)}%`)
                      .join(", ") || "None"}
                  </div>
                  <div>
                    <span className="font-semibold text-[#0f294a]">Excluded Objectives: </span>
                    {Object.keys(predictiveResult.candidates[0].excluded_objectives).length > 0
                      ? Object.entries(predictiveResult.candidates[0].excluded_objectives)
                          .map(([k, reason]) => `${formatMetricLabel(k)} (${sanitizePlannerText(reason)})`)
                          .join("; ")
                      : "None"}
                  </div>
                </div>
              ) : null}

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pr-3">Rank</th>
                      <th className="py-2 pr-3">Distance</th>
                      <th className="py-2 pr-3">Pred. Time</th>
                      <th className="py-2 pr-3">Op. Risk</th>
                      <th className="py-2 pr-3">Score</th>
                      <th className="py-2 pr-3">Pareto</th>
                      <th className="py-2">Explanation</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {predictiveResult.candidates.map((c) => {
                      const ttObj = c.objectives?.predicted_travel_time;
                      const ttAvailable = Boolean(ttObj?.available) && c.predicted_travel_time_sec != null;
                      return (
                        <tr key={c.candidate_id}>
                          <td className="py-2 pr-3 font-semibold text-[#0f294a]">#{c.rank}</td>
                          <td className="py-2 pr-3">{(c.distance_m / 1000).toFixed(2)} km</td>
                          <td className="py-2 pr-3">
                            {ttAvailable
                              ? `${Math.round((c.predicted_travel_time_sec ?? 0) / 60)} min`
                              : ttObj?.quality_status === "INCOMPLETE"
                                ? "Incomplete coverage"
                                : "Unavailable"}
                          </td>
                          <td className="py-2 pr-3">{c.operational_risk_score.toFixed(3)}</td>
                          <td className="py-2 pr-3 font-mono">{c.weighted_score.toFixed(4)}</td>
                          <td className="py-2 pr-3">
                            <div className="space-y-0.5">
                              <StatusBadge status={c.pareto_status} />
                              <p className="text-[10px] text-slate-500">{c.pareto_explanation}</p>
                            </div>
                          </td>
                          <td className="py-2 text-[11px] text-slate-600">{c.explanation}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {result ? (
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                <div>
                  <h3 className="text-sm font-semibold text-[#0f294a]">
                    Baseline vs. Ranked Alternatives ({result.origin_stop_id} → {result.destination_stop_id})
                  </h3>
                  <p className="text-xs text-slate-500">
                    Baseline distance: <strong>{(result.baseline_distance_m / 1000).toFixed(2)} km</strong> (
                    {result.baseline_edge_count} edges, preserved)
                  </p>
                </div>
                <StatusBadge status={result.status} />
              </div>

              {result.alternatives.length === 0 ? (
                <div className="mt-3">
                  <EmptyState
                    title="No diverse alternatives found"
                    description={result.failure_reason || "Only baseline path met the detour threshold."}
                  />
                </div>
              ) : (
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2 pr-3">Rank</th>
                        <th className="py-2 pr-3">Distance</th>
                        <th className="py-2 pr-3">Detour</th>
                        <th className="py-2 pr-3">Overlap</th>
                        <th className="py-2 pr-3">Unique Dist</th>
                        <th className="py-2 pr-3">Score</th>
                        <th className="py-2">Restrictions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {result.alternatives.map((alt) => (
                        <tr key={alt.candidate_id}>
                          <td className="py-2 pr-3 font-semibold text-[#0f294a]">#{alt.rank}</td>
                          <td className="py-2 pr-3">{(alt.distance_m / 1000).toFixed(2)} km</td>
                          <td className="py-2 pr-3">{alt.detour_ratio.toFixed(3)}x</td>
                          <td className="py-2 pr-3">{(alt.symmetric_overlap_with_baseline * 100).toFixed(1)}%</td>
                          <td className="py-2 pr-3">{(alt.unique_corridor_distance_m / 1000).toFixed(2)} km</td>
                          <td className="py-2 pr-3 font-mono">{alt.score}</td>
                          <td className="py-2">
                            <StatusBadge
                              status={
                                alt.restriction_compliant
                                  ? "RESTRICTION_COMPLIANT"
                                  : "COMPLIANT_WITH_DOCUMENTED_LIMITATIONS"
                              }
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

