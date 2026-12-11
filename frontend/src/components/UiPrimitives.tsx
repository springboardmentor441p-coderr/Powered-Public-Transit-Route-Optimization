"use client";

import React from "react";
import { AlertTriangle, Info, Loader2 } from "lucide-react";

export function KpiCard({
  title,
  value,
  subtitle,
  badge,
}: {
  title: string;
  value: string | number;
  subtitle?: string;
  badge?: string;
}) {
  return (
    <div className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-white p-4 shadow-2xs transition-colors hover:border-slate-300">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{title}</p>
        {badge ? (
          <span className="shrink-0 rounded bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
            {badge}
          </span>
        ) : null}
      </div>
      <p className="mt-2 break-all text-xl font-bold tracking-tight text-[#0f294a] sm:text-2xl">{value}</p>
      {subtitle ? <p className="mt-1 break-words text-xs text-slate-600">{subtitle}</p> : null}
    </div>
  );
}

const STATUS_LABELS: Record<string, string> = {
  ACCEPT_FOR_NETWORK_EVALUATION: "Ready for Evaluation",
  ACCEPT_WITH_REVIEW_FLAG: "Ready (Review Flagged)",
  HOLD_FOR_REMEDIATION: "Needs Remediation",
  REJECT_INVALID_SOURCE_DATA: "Invalid Source Data",
  COMPLETE_TOPOLOGY: "Complete Topology",
  INCOMPLETE_TOPOLOGY: "Incomplete Topology",
  COMPLIANT_WITH_DOCUMENTED_LIMITATIONS: "Compliant (With Noted Limits)",
  NOT_OPERATIONALLY_VALIDATED: "Schedule & Network Check Only",
  RESTRICTION_COMPLIANT: "Restriction Compliant",
  RESTRICTION_REVIEW_REQUIRED: "Restriction Review Required",
  SUSPECTED_RECONSTRUCTION_ERROR: "Possible Alignment Issue",
  INVALID_SOURCE_GEOMETRY: "Invalid Source Geometry",
  STATIC_EVALUATION: "Schedule & Topology Baseline",
  PREDICTIVE_EVIDENCE_BACKED: "Predictive Evidence Active",
  DEGRADED_FALLBACK: "Limited Evidence Mode",
  NON_DOMINATED: "Optimal Trade-off",
  DOMINATED: "Suboptimal Trade-off",
  INCOMPARABLE: "Incompatible Comparison",
  INSUFFICIENT_TRAINING_DATA: "Historical data unavailable",
  DISABLED: "Feed Not Connected",
  UNAVAILABLE: "Unavailable",
  FORECAST: "Forecast Active",
  EVALUATED: "Evaluated",
  VALIDATED: "Validated",
  REJECTED: "Rejected",
  FAILED: "Failed",
  PASS: "Pass",
  PASS_WITH_REVIEW: "Pass (Review)",
  UNKNOWN: "Unknown",
};

export function formatStatusLabel(status?: string | null): string {
  const s = status || "UNKNOWN";
  return STATUS_LABELS[s] || s;
}

export function StatusBadge({ status }: { status?: string | null }) {
  const s = status || "UNKNOWN";
  const label = formatStatusLabel(s);
  let cls = "bg-slate-100 text-slate-700 border-slate-200";
  if (s === "ACCEPT_FOR_NETWORK_EVALUATION" || s === "RESTRICTION_COMPLIANT" || s === "PASS" || s === "COMPLETE_TOPOLOGY" || s === "EVALUATED") {
    cls = "bg-emerald-50 text-emerald-800 border-emerald-200";
  } else if (s === "ACCEPT_WITH_REVIEW_FLAG" || s === "PASS_WITH_REVIEW" || s === "COMPLIANT_WITH_DOCUMENTED_LIMITATIONS" || s === "RESTRICTION_REVIEW_REQUIRED") {
    cls = "bg-amber-50 text-amber-800 border-amber-200";
  } else if (s === "HOLD_FOR_REMEDIATION" || s === "INCOMPLETE_TOPOLOGY" || s === "SUSPECTED_RECONSTRUCTION_ERROR") {
    cls = "bg-orange-50 text-orange-800 border-orange-200";
  } else if (s === "REJECT_INVALID_SOURCE_DATA" || s === "INVALID_SOURCE_GEOMETRY" || s === "FAILED") {
    cls = "bg-rose-50 text-rose-800 border-rose-200";
  } else if (s === "NOT_OPERATIONALLY_VALIDATED") {
    cls = "bg-slate-100 text-slate-800 border-slate-300";
  }

  return (
    <span className={`inline-flex max-w-full items-center break-all rounded border px-2 py-0.5 text-[11px] font-medium ${cls}`}>
      {label}
    </span>
  );
}

export function LoadingSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
      <div className="flex items-center gap-2 text-sm text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin text-[#0f294a]" />
        <span>Loading transit network data...</span>
      </div>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-6 w-full animate-pulse rounded bg-slate-100" />
      ))}
    </div>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900">
      <div className="flex items-center gap-2.5">
        <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
        <span>{message}</span>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="rounded border border-rose-300 bg-white px-3 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100"
        >
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function EmptyState({ title, description }: { title: string; description: string }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-slate-300 bg-slate-50/60 p-8 text-center">
      <Info className="h-6 w-6 text-slate-400" />
      <p className="mt-2 text-sm font-semibold text-slate-800">{title}</p>
      <p className="mt-1 max-w-md text-xs text-slate-500">{description}</p>
    </div>
  );
}

