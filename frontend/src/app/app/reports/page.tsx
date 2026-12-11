"use client";

import React, { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { apiClient } from "@/lib/api";
import type { DashboardSummaryResponse, MetricEntry, NetworkEvaluationSummary } from "@/types/api";
import { ErrorBanner, LoadingSkeleton, StatusBadge } from "@/components/UiPrimitives";
import { formatMetricLabel } from "@/lib/displayMapping";

export default function ReportsPage() {
  const [metrics, setMetrics] = useState<NetworkEvaluationSummary | null>(null);
  const [summary, setSummary] = useState<DashboardSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ac = new AbortController();
    Promise.all([apiClient.getNetworkMetrics(ac.signal), apiClient.getDashboardSummary(ac.signal)])
      .then(([m, s]) => {
        setMetrics(m);
        setSummary(s);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (!ac.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load evaluation report.");
          setLoading(false);
        }
      });
    return () => ac.abort();
  }, []);

  if (loading) return <LoadingSkeleton rows={6} />;
  if (error || !metrics || !summary) {
    return <ErrorBanner message={error || "Report data unavailable."} />;
  }

  const allGroups: Array<{ group: string; entries: Record<string, MetricEntry> }> = [
    { group: "Network Structure", entries: metrics.network_structure },
    { group: "Service & Coverage", entries: metrics.service_and_coverage },
    { group: "Geometry & Efficiency", entries: metrics.geometry_and_efficiency },
    { group: "Operational Indicators", entries: metrics.operational_indicators },
  ];

  const exportCsv = () => {
    const rows: string[][] = [
      ["Group", "Metric", "Value", "Unit", "Status", "Calculation Method", "Source", "Limitations"],
    ];
    for (const g of allGroups) {
      for (const m of Object.values(g.entries)) {
        rows.push([
          g.group,
          m.name,
          typeof m.value === "object" ? JSON.stringify(m.value) : String(m.value),
          m.unit,
          m.confidence_status,
          m.calculation_method,
          m.source,
          m.limitations,
        ]);
      }
    }
    const csv = rows
      .map((r) => r.map((cell) => `"${String(cell).replaceAll('"', '""')}"`).join(","))
      .join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "routeranker_network_evaluation_report.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-4">
        <div>
          <h2 className="text-base font-bold text-[#0f294a]">Network Evaluation &amp; Quality Report</h2>
          <p className="text-xs text-slate-500">
            Compiled from BMTC GTFS schedule and physical road-network evaluation ·{" "}
            <StatusBadge status={summary.quality_distribution.operational_status} />
          </p>
        </div>
        <button
          type="button"
          onClick={exportCsv}
          className="inline-flex items-center gap-2 rounded bg-[#0f294a] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1e3a5f]"
        >
          <Download className="h-4 w-4" /> Export CSV Report
        </button>
      </div>

      {allGroups.map((g) => (
        <div key={g.group} className="rounded-lg border border-slate-200 bg-white p-5">
          <h3 className="mb-3 text-sm font-semibold text-[#0f294a]">{g.group}</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Metric</th>
                  <th className="py-2 pr-3">Value</th>
                  <th className="py-2 pr-3">Unit</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Limitations</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {Object.values(g.entries).map((m) => (
                  <tr key={m.name}>
                    <td className="py-2.5 pr-3 font-medium text-slate-800">{formatMetricLabel(m.name)}</td>
                    <td className="py-2.5 pr-3 font-mono text-[#0f294a]">
                      {typeof m.value === "object" ? JSON.stringify(m.value) : String(m.value)}
                    </td>
                    <td className="py-2.5 pr-3 text-slate-600">{m.unit}</td>
                    <td className="py-2.5 pr-3">
                      <StatusBadge status={m.confidence_status} />
                    </td>
                    <td className="py-2.5 text-slate-500">{m.limitations}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}

