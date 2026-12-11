"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Play, Plus } from "lucide-react";
import { apiClient } from "@/lib/api";
import type {
  NetworkScenarioComparisonResponse,
  NetworkScenarioEvaluation,
  NetworkScenarioSummary,
  ScenarioComparisonResponse,
  ScenarioDetail,
  ScenarioSummaryItem,
} from "@/types/api";
import { EmptyState, ErrorBanner, LoadingSkeleton, StatusBadge } from "@/components/UiPrimitives";
import {
  formatBaselineReference,
  formatDeltaValue,
  formatEvidenceQuality,
  formatMetricLabel,
  formatMetricValue,
  sanitizePlannerText,
} from "@/lib/displayMapping";

export default function ScenariosPage() {
  const [tab, setTab] = useState<"corridor" | "network">("corridor");
  const [scenarios, setScenarios] = useState<ScenarioSummaryItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [detail, setDetail] = useState<ScenarioDetail | null>(null);
  const [comparison, setComparison] = useState<ScenarioComparisonResponse | null>(null);

  // Network-level scenario state
  const [netScenarios, setNetScenarios] = useState<NetworkScenarioSummary[]>([]);
  const [selectedNetId, setSelectedNetId] = useState<string>("");
  const [netEval, setNetEval] = useState<NetworkScenarioEvaluation | null>(null);
  const [netCmp, setNetCmp] = useState<NetworkScenarioComparisonResponse | null>(null);
  const [netName, setNetName] = useState("Network_Coverage_Extension");
  const [netDesc, setNetDesc] = useState("Evaluate route modification or removal against baseline");
  const [opType, setOpType] = useState<"ADD_ROUTE" | "REMOVE_ROUTE" | "REPLACE_ROUTE" | "MODIFY_ROUTE">("REMOVE_ROUTE");
  const [targetRouteId, setTargetRouteId] = useState("");
  const [candStopIds, setCandStopIds] = useState("STOP_A, STOP_B, STOP_C");
  const [minCovConstraint, setMinCovConstraint] = useState(0.0);
  const [maxDetourConstraint, setMaxDetourConstraint] = useState(1.5);

  const [newName, setNewName] = useState("Bengaluru_Corridor_Review");
  const [patternIdsText, setPatternIdsText] = useState("PAT_1030_1_d91c4e1fad, PAT_1007_0_81a726fc62");
  const [maxDetour, setMaxDetour] = useState(1.5);

  const [loading, setLoading] = useState(true);
  const [evaluating, setEvaluating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const refreshList = useCallback(() => {
    setLoading(true);
    setReloadTick((t) => t + 1);
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    Promise.all([
      apiClient.listScenarios(ac.signal),
      apiClient.listNetworkScenarios(ac.signal),
    ])
      .then(([list, netList]) => {
        setScenarios(list);
        setSelectedId((prev) => prev || list[0]?.scenario_id || "");
        setNetScenarios(netList);
        setSelectedNetId((prev) => prev || netList[0]?.scenario_id || "");
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ac.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to list scenarios.");
        setLoading(false);
      });
    return () => ac.abort();
  }, [reloadTick]);

  useEffect(() => {
    if (!selectedId) return;
    const ac = new AbortController();
    Promise.all([apiClient.getScenario(selectedId, ac.signal), apiClient.compareScenario(selectedId)])
      .then(([det, cmp]) => {
        setDetail(det);
        setComparison(cmp);
      })
      .catch((err: unknown) => {
        if (!ac.signal.aborted) setError(err instanceof Error ? err.message : "Failed to load scenario.");
      });
    return () => ac.abort();
  }, [selectedId]);

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const pids = patternIdsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    apiClient
      .createScenario({
        scenario_name: newName.trim(),
        selected_pattern_ids: pids,
        detour_weight: 0.6,
        diversity_weight: 0.4,
        max_detour_ratio: maxDetour,
      })
      .then((created) => {
        setSelectedId(created.scenario_id);
        refreshList();
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to create scenario."));
  };

  const handleEvaluate = () => {
    if (!selectedId) return;
    setEvaluating(true);
    setError(null);
    apiClient
      .evaluateScenario(selectedId, false)
      .then((res) => {
        if ("scenario_id" in res) {
          setDetail(res);
          return apiClient.compareScenario(selectedId).then(setComparison);
        }
      })
      .then(() => refreshList())
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Scenario evaluation failed."))
      .finally(() => setEvaluating(false));
  };

  const handleCreateNetwork = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const stops = candStopIds.split(",").map((s) => s.trim()).filter(Boolean);
    const needsCandidate = opType !== "REMOVE_ROUTE";
    apiClient
      .createNetworkScenario({
        scenario_name: netName.trim(),
        description: netDesc.trim(),
        operations: targetRouteId.trim()
          ? [
              {
                operation_id: `OP_${Date.now()}`,
                operation_type: opType,
                target_route_id: targetRouteId.trim(),
                reason: netDesc.trim(),
                replacement_route: needsCandidate
                  ? {
                      route_id: targetRouteId.trim(),
                      pattern_id: `${targetRouteId.trim()}_CAND`,
                      route_short_name: targetRouteId.trim(),
                      ordered_stop_ids: stops.length >= 2 ? stops : ["STOP_A", "STOP_B"],
                      ordered_nodes: [1, 2],
                      edges: [{ u: 1, v: 2, key: 0, length_m: 1200, bus_accessible: true }],
                      distance_m: 1200,
                      scheduled_trips_per_day: 12,
                      detour_ratio_vs_baseline: 1.1,
                    }
                  : undefined,
              },
            ]
          : [],
        constraints: {
          max_detour_ratio: maxDetourConstraint,
          min_stop_coverage_ratio: minCovConstraint,
        },
      })
      .then((created) => {
        setSelectedNetId(created.scenario_id);
        refreshList();
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to create network scenario."));
  };

  const handleEvaluateNetwork = () => {
    if (!selectedNetId) return;
    setEvaluating(true);
    setError(null);
    apiClient
      .evaluateNetworkScenario(selectedNetId)
      .then((ev) => {
        setNetEval(ev);
        const evalIds = Array.from(new Set([...netScenarios.filter((s) => s.status === "EVALUATED").map((s) => s.scenario_id), ev.scenario_id]));
        return apiClient.compareNetworkScenarios(evalIds).then(setNetCmp).catch(() => null);
      })
      .then(() => refreshList())
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Network evaluation failed."))
      .finally(() => setEvaluating(false));
  };

  return (
    <div className="space-y-5">
      {error ? <ErrorBanner message={error} onRetry={refreshList} /> : null}

      <div className="flex items-center gap-2 border-b border-slate-200 pb-3">
        <button
          type="button"
          onClick={() => setTab("corridor")}
          className={`rounded px-3 py-1.5 text-xs font-semibold ${
            tab === "corridor" ? "bg-[#0f294a] text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
        >
          Corridor Pattern Scenarios
        </button>
        <button
          type="button"
          onClick={() => setTab("network")}
          className={`rounded px-3 py-1.5 text-xs font-semibold ${
            tab === "network" ? "bg-[#0f294a] text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
        >
          Network-Level Scenarios
        </button>
      </div>

      {tab === "network" ? (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
          <div className="space-y-4">
            <form onSubmit={handleCreateNetwork} className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
              <h2 className="text-sm font-semibold text-[#0f294a]">Create Network Scenario</h2>
              <div>
                <label className="block text-xs font-medium text-slate-700">Scenario Name</label>
                <input
                  type="text"
                  value={netName}
                  onChange={(e) => setNetName(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Description</label>
                <input
                  type="text"
                  value={netDesc}
                  onChange={(e) => setNetDesc(e.target.value)}
                  className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-xs font-medium text-slate-700">Operation</label>
                  <select
                    value={opType}
                    onChange={(e) => setOpType(e.target.value as typeof opType)}
                    className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-xs"
                  >
                    <option value="ADD_ROUTE">Add Route</option>
                    <option value="REMOVE_ROUTE">Remove Route</option>
                    <option value="REPLACE_ROUTE">Replace Route</option>
                    <option value="MODIFY_ROUTE">Modify Route</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">Target Route ID</label>
                  <input
                    type="text"
                    placeholder="e.g. R-101"
                    value={targetRouteId}
                    onChange={(e) => setTargetRouteId(e.target.value)}
                    className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-xs"
                  />
                </div>
              </div>
              {opType !== "REMOVE_ROUTE" ? (
                <div>
                  <label className="block text-xs font-medium text-slate-700">Candidate Stops (comma-separated)</label>
                  <input
                    type="text"
                    value={candStopIds}
                    onChange={(e) => setCandStopIds(e.target.value)}
                    className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono text-[11px]"
                  />
                </div>
              ) : null}
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-xs font-medium text-slate-700">Max Detour</label>
                  <input
                    type="number"
                    step={0.05}
                    min={1}
                    max={3}
                    value={maxDetourConstraint}
                    onChange={(e) => setMaxDetourConstraint(Number(e.target.value))}
                    className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">Min Coverage</label>
                  <input
                    type="number"
                    step={0.05}
                    min={0}
                    max={1}
                    value={minCovConstraint}
                    onChange={(e) => setMinCovConstraint(Number(e.target.value))}
                    className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-xs"
                  />
                </div>
              </div>
              <button
                type="submit"
                className="flex w-full items-center justify-center gap-1.5 rounded bg-[#0f294a] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1e3a5f]"
              >
                <Plus className="h-3.5 w-3.5" /> Create Network Scenario
              </button>
            </form>

            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <h2 className="text-sm font-semibold text-[#0f294a]">Network Scenarios ({netScenarios.length})</h2>
              {netScenarios.length === 0 ? (
                <EmptyState title="No network scenarios" description="Create a network scenario above." />
              ) : (
                <div className="mt-3 max-h-64 space-y-1.5 overflow-y-auto">
                  {netScenarios.map((s) => (
                    <button
                      key={s.scenario_id}
                      type="button"
                      onClick={() => setSelectedNetId(s.scenario_id)}
                      className={`flex w-full items-center justify-between rounded border px-3 py-2 text-left text-xs ${
                        s.scenario_id === selectedNetId
                          ? "border-[#0f294a] bg-[#0f294a]/5 text-[#0f294a]"
                          : "border-slate-200 hover:bg-slate-50"
                      }`}
                    >
                      <div>
                        <p className="font-semibold">{s.scenario_name}</p>
                        <p className="text-[11px] text-slate-500">
                          Baseline: {formatBaselineReference(s.baseline_version)}
                        </p>
                      </div>
                      <StatusBadge status={s.status} />
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="space-y-4 lg:col-span-2">
            {selectedNetId ? (
              <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <h2 className="text-base font-bold text-[#0f294a]">
                      {netEval?.scenario_name || netScenarios.find((s) => s.scenario_id === selectedNetId)?.scenario_name}
                    </h2>
                    <p className="text-xs text-slate-500">
                      Baseline:{" "}
                      <span className="font-medium text-slate-700">
                        {formatBaselineReference(
                          netEval?.baseline_version ||
                            netScenarios.find((s) => s.scenario_id === selectedNetId)?.baseline_version
                        )}
                      </span>{" "}
                      · {formatEvidenceQuality(netEval?.evidence_quality)}
                      {netEval?.evaluated_at_utc ? ` · Evaluated ${new Date(netEval.evaluated_at_utc).toLocaleString()}` : ""}
                    </p>
                    <details className="mt-1 text-[11px] text-slate-400">
                      <summary className="cursor-pointer hover:text-slate-600">Technical Reference</summary>
                      <span className="font-mono">
                        Reference: {selectedNetId} · Baseline ID:{" "}
                        {netEval?.baseline_version ||
                          netScenarios.find((s) => s.scenario_id === selectedNetId)?.baseline_version}{" "}
                        · Checksum:{" "}
                        {(
                          netEval?.baseline_fingerprint ||
                          netScenarios.find((s) => s.scenario_id === selectedNetId)?.baseline_fingerprint ||
                          "N/A"
                        ).slice(0, 12)}
                      </span>
                    </details>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={netEval?.status || netScenarios.find((s) => s.scenario_id === selectedNetId)?.status || "DRAFT"} />
                    <button
                      type="button"
                      disabled={evaluating}
                      onClick={handleEvaluateNetwork}
                      className="inline-flex items-center gap-1.5 rounded bg-[#0f294a] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1e3a5f] disabled:opacity-50"
                    >
                      <Play className="h-3.5 w-3.5" />
                      {evaluating ? "Evaluating..." : "Evaluate vs Baseline"}
                    </button>
                  </div>
                </div>

                {netEval ? (
                  <>
                    {netEval.constraint_violations.length > 0 ? (
                      <div className="rounded border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
                        <p className="font-semibold">Hard Constraint Violations (Rejected)</p>
                        <ul className="mt-1 list-disc pl-4">
                          {netEval.constraint_violations.map((v, i) => (
                            <li key={i}>{v}</li>
                          ))}
                        </ul>
                      </div>
                    ) : (
                      <div className="rounded border border-emerald-200 bg-emerald-50 p-2.5 text-xs text-emerald-900">
                        All configured hard constraints passed.
                      </div>
                    )}

                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="border-b border-slate-200 text-slate-500">
                          <tr>
                            <th className="py-2 pr-3">Metric (Schedule/Topology Derived)</th>
                            <th className="py-2 pr-3">Baseline</th>
                            <th className="py-2 pr-3">Scenario</th>
                            <th className="py-2 pr-3">Abs Delta</th>
                            <th className="py-2">% Change</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {Object.entries(netEval.absolute_changes).map(([k, delta]) => {
                            const bVal = (netEval.baseline_metrics as unknown as Record<string, unknown>)[k];
                            const sVal = (netEval.scenario_metrics as unknown as Record<string, unknown>)[k];
                            return (
                              <tr key={k}>
                                <td className="py-2 pr-3 font-medium text-slate-700">{formatMetricLabel(k)}</td>
                                <td className="py-2 pr-3 font-mono">{formatMetricValue(k, bVal)}</td>
                                <td className="py-2 pr-3 font-mono">{formatMetricValue(k, sVal)}</td>
                                <td className="py-2 pr-3 font-mono">{formatDeltaValue(delta)}</td>
                                <td className="py-2 font-mono">
                                  {netEval.percentage_changes[k] != null ? `${netEval.percentage_changes[k]}%` : "N/A"}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>

                    {netCmp ? (
                      <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs">
                        <div className="flex items-center justify-between">
                          <p className="font-semibold text-[#0f294a]">Multi-Scenario Pareto Comparison</p>
                          <StatusBadge status={netCmp.comparable ? "VALID" : "INCOMPARABLE"} />
                        </div>
                        {!netCmp.comparable && netCmp.incompatibility_reason ? (
                          <p className="mt-1 text-amber-800">{sanitizePlannerText(netCmp.incompatibility_reason)}</p>
                        ) : null}
                        <div className="mt-2 space-y-1.5">
                          {netCmp.scenarios.map((sc) => (
                            <div key={sc.scenario_id} className="flex items-center justify-between rounded bg-white px-2.5 py-1.5">
                              <div>
                                <span className="font-medium">{sc.scenario_name}</span>
                                {sc.pareto_explanation ? (
                                  <p className="text-[10px] text-slate-500">{sanitizePlannerText(sc.pareto_explanation)}</p>
                                ) : null}
                              </div>
                              <div className="flex items-center gap-2">
                                {sc.weighted_score != null ? (
                                  <span className="font-mono text-[11px]">Score: {sc.weighted_score.toFixed(4)}</span>
                                ) : null}
                                <StatusBadge status={sc.pareto_status || sc.status} />
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </>
                ) : (
                  <EmptyState
                    title="Ready to evaluate"
                    description="Click 'Evaluate vs Baseline' to compute coverage, connectivity, overlap, and schedule-derived VKT."
                  />
                )}
              </div>
            ) : (
              <EmptyState title="Select a network scenario" description="Create or select a network scenario on the left." />
            )}
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        {/* Create & List */}
        <div className="space-y-4">
          <form onSubmit={handleCreate} className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-[#0f294a]">Create Scenario</h2>
            <div>
              <label className="block text-xs font-medium text-slate-700">Scenario Name</label>
              <input
                type="text"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Pattern IDs (comma-separated)</label>
              <textarea
                rows={2}
                value={patternIdsText}
                onChange={(e) => setPatternIdsText(e.target.value)}
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono text-[11px]"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Max Detour Ratio</label>
              <input
                type="number"
                step={0.05}
                min={1.0}
                max={3.0}
                value={maxDetour}
                onChange={(e) => setMaxDetour(Number(e.target.value))}
                className="mt-1 w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
              />
            </div>
            <button
              type="submit"
              className="flex w-full items-center justify-center gap-1.5 rounded bg-[#0f294a] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1e3a5f]"
            >
              <Plus className="h-3.5 w-3.5" /> Create Scenario
            </button>
          </form>

          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-[#0f294a]">Saved Scenarios ({scenarios.length})</h2>
            {loading ? (
              <LoadingSkeleton rows={3} />
            ) : scenarios.length === 0 ? (
              <EmptyState title="No scenarios yet" description="Create a scenario above." />
            ) : (
              <div className="mt-3 max-h-72 space-y-1.5 overflow-y-auto">
                {scenarios.map((s) => (
                  <button
                    key={s.scenario_id}
                    type="button"
                    onClick={() => setSelectedId(s.scenario_id)}
                    className={`flex w-full items-center justify-between rounded border px-3 py-2 text-left text-xs ${
                      s.scenario_id === selectedId
                        ? "border-[#0f294a] bg-[#0f294a]/5 text-[#0f294a]"
                        : "border-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    <div className="min-w-0 flex-1 pr-2">
                      <p className="truncate font-semibold">{s.scenario_name}</p>
                      <p className="truncate text-[11px] text-slate-500">Corridor Alternative Plan</p>
                    </div>
                    <StatusBadge status={s.status} />
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Scenario Detail & Baseline Comparison */}
        <div className="min-w-0 space-y-4 lg:col-span-2">
          {detail ? (
            <div className="rounded-lg border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                <div>
                  <h2 className="text-base font-bold text-[#0f294a]">{detail.scenario_name}</h2>
                  <p className="text-xs text-slate-500">
                    Baseline: <span className="font-medium text-slate-700">{formatBaselineReference(detail.baseline_reference)}</span>
                  </p>
                  <details className="mt-1 text-[11px] text-slate-400">
                    <summary className="cursor-pointer hover:text-slate-600">Technical Reference</summary>
                    <span className="font-mono">Scenario Reference: {detail.scenario_id}</span>
                  </details>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={detail.status} />
                  <button
                    type="button"
                    disabled={evaluating}
                    onClick={handleEvaluate}
                    className="inline-flex items-center gap-1.5 rounded bg-[#0f294a] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1e3a5f] disabled:opacity-50"
                  >
                    <Play className="h-3.5 w-3.5" />
                    {evaluating ? "Evaluating..." : "Run Evaluation"}
                  </button>
                </div>
              </div>

              {comparison?.changes_from_baseline && Object.keys(comparison.changes_from_baseline).length > 0 ? (
                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {Object.entries(comparison.changes_from_baseline).map(([k, v]) => (
                    <div key={k} className="min-w-0 rounded border border-slate-200 bg-slate-50 p-3 text-xs">
                      <p className="text-[11px] text-slate-500">{formatMetricLabel(k)}</p>
                      <p className="mt-1 font-semibold text-[#0f294a]">{formatMetricValue(k, v)}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="mt-4">
                  <EmptyState
                    title="Scenario not evaluated yet"
                    description="Click 'Run Evaluation' to compute alternatives and baseline deltas."
                  />
                </div>
              )}

              {detail.limitations.length > 0 ? (
                <div className="mt-4 border-t border-slate-100 pt-3 text-xs text-slate-600">
                  <p className="font-semibold text-slate-800">Limitations</p>
                  <ul className="mt-1 list-disc pl-5">
                    {detail.limitations.map((l, i) => (
                      <li key={i}>{sanitizePlannerText(l)}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ) : (
            <EmptyState title="Select a scenario" description="Choose a saved scenario on the left to inspect." />
          )}
        </div>
        </div>
      )}
    </div>
  );
}

