"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ArrowRight } from "lucide-react";
import { apiClient } from "@/lib/api";
import type { DashboardSummaryResponse, NetworkEvaluationSummary } from "@/types/api";
import { ErrorBanner, KpiCard, LoadingSkeleton, StatusBadge } from "@/components/UiPrimitives";

export default function ExecutiveDashboardPage() {
  const [summary, setSummary] = useState<DashboardSummaryResponse | null>(null);
  const [metrics, setMetrics] = useState<NetworkEvaluationSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [reloadTick, setReloadTick] = useState(0);

  const retryLoad = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadTick((t) => t + 1);
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    Promise.all([apiClient.getDashboardSummary(ac.signal), apiClient.getNetworkMetrics(ac.signal)])
      .then(([s, m]) => {
        setSummary(s);
        setMetrics(m);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ac.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load dashboard summary.");
        setLoading(false);
      });
    return () => ac.abort();
  }, [reloadTick]);

  if (loading) return <LoadingSkeleton rows={6} />;
  if (error || !summary) return <ErrorBanner message={error || "No dashboard data."} onRetry={retryLoad} />;

  const qd = summary.quality_distribution;
  const incompletePatterns = Number(
    metrics?.network_structure?.routes_with_incomplete_reconstruction?.value ?? qd.HOLD_INCOMPLETE_SUBSET
  );
  const completePatterns =
    qd.ACCEPT_FOR_NETWORK_EVALUATION + qd.ACCEPT_WITH_REVIEW_FLAG + qd.HOLD_COMPLETE_SUBSET;
  const costProxy = metrics?.operational_indicators?.aggregate_operating_cost_proxy?.value;

  const qcChartData = [
    { name: "Accept", count: qd.ACCEPT_FOR_NETWORK_EVALUATION, fill: "#059669" },
    { name: "Accept w/ Review", count: qd.ACCEPT_WITH_REVIEW_FLAG, fill: "#0f294a" },
    { name: "Hold (Complete)", count: qd.HOLD_COMPLETE_SUBSET, fill: "#d97706" },
    { name: "Hold (Incomplete)", count: qd.HOLD_INCOMPLETE_SUBSET, fill: "#ea580c" },
    { name: "Reject Source", count: qd.REJECT_INVALID_SOURCE_DATA, fill: "#dc2626" },
  ];

  const completenessData = [
    { name: "Complete Topology", value: completePatterns, fill: "#0f294a" },
    { name: "Incomplete Topology", value: incompletePatterns, fill: "#cbd5e1" },
  ];

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      className="space-y-6"
    >
      {/* Operational Notice Banner */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3">
        <div>
          <p className="text-sm font-semibold text-[#0f294a]">
            Bengaluru BMTC Network Evaluation Baseline
          </p>
          <p className="text-xs text-slate-600">{summary.vkt_note}</p>
        </div>
        <StatusBadge status={qd.operational_status} />
      </div>

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Active Routes"
          value={summary.active_route_count.toLocaleString()}
          subtitle={`${summary.route_coverage_pct}% route coverage`}
          badge="GTFS"
        />
        <KpiCard
          title="Urban Stops"
          value={summary.stop_count.toLocaleString()}
          subtitle={`${summary.stop_coverage_pct}% stop coverage`}
          badge="Urban Area"
        />
        <KpiCard
          title="Scheduled Trips / Day"
          value={summary.scheduled_trips_per_day.toLocaleString()}
          subtitle={`Overlap: ${summary.route_overlap_patterns_per_edge} patterns/edge`}
          badge="SCHEDULED"
        />
        <KpiCard
          title="Scheduled VKT / Day"
          value={`${summary.scheduled_vehicle_kilometres_per_day.toLocaleString()} km`}
          subtitle={
            typeof costProxy === "number"
              ? `Cost Proxy: ₹${(costProxy / 1e7).toFixed(2)} Cr/day (83.05/km)`
              : "Operating cost proxy unavailable"
          }
          badge="NOT OPERATED VKT"
        />
      </div>

      {/* Secondary Structure & Connectivity KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Complete Patterns"
          value={completePatterns.toLocaleString()}
          subtitle="Topologically connected (includes 926 held)"
        />
        <KpiCard
          title="Incomplete Patterns"
          value={incompletePatterns.toLocaleString()}
          subtitle="Blocked by terminal or snap gaps"
        />
        <KpiCard
          title="Corridor Redundancy"
          value={`${summary.corridor_redundancy_pct}%`}
          subtitle="Used directed edges shared by >=2 patterns"
        />
        <KpiCard
          title="Road Giant SCC Ratio"
          value={summary.network_connectivity.road_largest_scc_node_ratio ?? "N/A"}
          subtitle={`Transit WCC ratio: ${summary.network_connectivity.transit_giant_wcc_ratio ?? "N/A"}`}
        />
      </div>

      {/* Network Quality Panel & Charts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-5 lg:col-span-2">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-[#0f294a]">
                Pattern Quality-Control Distribution (7,263 VALID Patterns)
              </h2>
              <p className="text-xs text-slate-500">
                Complete topology does not guarantee acceptable geometry or operational approval.
              </p>
            </div>
            <StatusBadge status={qd.operational_status} />
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={qcChartData} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#475569" }} />
                <YAxis tick={{ fontSize: 11, fill: "#475569" }} />
                <Tooltip />
                <Bar dataKey="count" radius={[4, 4, 0, 0]}>
                  {qcChartData.map((entry) => (
                    <Cell key={entry.name} fill={entry.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-4 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 text-xs sm:grid-cols-4">
            <div>
              <span className="text-slate-500">Accept:</span>{" "}
              <strong className="text-emerald-700">{qd.ACCEPT_FOR_NETWORK_EVALUATION}</strong>
            </div>
            <div>
              <span className="text-slate-500">Review Flag:</span>{" "}
              <strong className="text-[#0f294a]">{qd.ACCEPT_WITH_REVIEW_FLAG.toLocaleString()}</strong>
            </div>
            <div>
              <span className="text-slate-500">Hold Total:</span>{" "}
              <strong className="text-amber-700">{qd.HOLD_FOR_REMEDIATION.toLocaleString()}</strong>
            </div>
            <div>
              <span className="text-slate-500">Reject:</span>{" "}
              <strong className="text-rose-700">{qd.REJECT_INVALID_SOURCE_DATA}</strong>
            </div>
          </div>
        </div>

        <div className="flex flex-col justify-between rounded-lg border border-slate-200 bg-white p-5">
          <div>
            <h2 className="text-sm font-semibold text-[#0f294a]">Topological Completeness</h2>
            <p className="text-xs text-slate-500">7,263 VALID pattern road-network reconstructions</p>
            <div className="mt-4 h-48 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={completenessData}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={45}
                    outerRadius={72}
                  >
                    {completenessData.map((entry) => (
                      <Cell key={entry.name} fill={entry.fill} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="space-y-2 border-t border-slate-100 pt-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-slate-600">Complete Topology</span>
              <strong className="text-[#0f294a]">{completePatterns.toLocaleString()}</strong>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600">Incomplete Topology</span>
              <strong className="text-slate-700">{incompletePatterns.toLocaleString()}</strong>
            </div>
            <div className="flex items-center gap-3 pt-2">
              <Link
                href="/app/explorer"
                className="inline-flex items-center gap-1 font-semibold text-[#0f294a] hover:underline"
              >
                Explore Map <ArrowRight className="h-3 w-3" />
              </Link>
              <Link
                href="/app/optimization"
                className="inline-flex items-center gap-1 font-semibold text-[#0f294a] hover:underline"
              >
                Optimize O-D <ArrowRight className="h-3 w-3" />
              </Link>
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  );
}

