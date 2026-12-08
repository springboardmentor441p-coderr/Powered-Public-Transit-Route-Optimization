import React, { useCallback, useEffect, useState } from 'react';
import { api, DataCoverage } from '../api/client';
import {
  Database,
  ShieldCheck,
  Calendar,
  CheckCircle2,
  AlertTriangle,
  Layers,
} from 'lucide-react';
import {
  PageHeader,
  KpiCard,
  SurfaceCard,
  LoadingPanel,
  ErrorPanel,
} from '../components/ui';

export const DataCoveragePage: React.FC = () => {
  const [data, setData] = useState<DataCoverage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadCoverage = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .getCoverage()
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to fetch data coverage'))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    loadCoverage();
  }, [loadCoverage]);

  if (loading) {
    return <LoadingPanel message="Auditing source register & GTFS snapshot windows..." />;
  }

  if (error || !data) {
    return (
      <div className="space-y-6 animate-fadeIn">
        <PageHeader
          title="Data Integrity & Source Register"
          subtitle="Audit trail, SHA-256 cryptographic provenance, and GTFS snapshot validity windows."
        />
        <ErrorPanel
          title="Coverage audit unavailable"
          message={error || 'No coverage payload received from backend.'}
          onRetry={loadCoverage}
        />
      </div>
    );
  }

  const missingSources = data.sources.filter((s) => s.status !== 'OK').length;

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        title="Data Integrity & Source Register"
        subtitle="Audit trail, SHA-256 cryptographic provenance, and GTFS snapshot validity windows for the Chicago Transit Authority (CTA) dataset."
        badge={`${data.snapshot_windows.length} GTFS Snapshots`}
        provenance={['Observed', 'Scheduled']}
      />

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <KpiCard
          label="Matched Rows"
          value={data.matched_rows_count.toLocaleString()}
          caption="Target: 28,374 rows"
          provenance="Observed"
          icon={<CheckCircle2 className="w-5 h-5 text-emerald-400" />}
          accent="emerald"
        />
        <KpiCard
          label="Service Dates"
          value={data.total_service_dates}
          caption="2025-11-23 → 2026-07-31"
          provenance="Scheduled"
          icon={<Calendar className="w-5 h-5 text-cyan-400" />}
          accent="cyan"
        />
        <KpiCard
          label="Unique Routes"
          value={data.total_routes}
          caption="String IDs (N/X/J intact)"
          provenance="Scheduled"
          icon={<Layers className="w-5 h-5 text-indigo-400" />}
          accent="indigo"
        />
        <KpiCard
          label="Zero-Boardings"
          value={data.zero_rides_count}
          caption="Genuine 0-count preserved"
          provenance="Observed"
          icon={<ShieldCheck className="w-5 h-5 text-cyan-400" />}
          accent="cyan"
        />
        <KpiCard
          label="Unmatched Sched"
          value={data.unmatched_schedule_rows_count}
          caption="Quarantined (not filled)"
          provenance="Scheduled"
          icon={<AlertTriangle className="w-5 h-5 text-amber-400" />}
          accent="amber"
        />
      </div>

      {/* Quality Contracts Card */}
      <SurfaceCard
        title="Data Contracts & Integrity Enforcement"
        subtitle="Verified invariants across CTA ridership ingestion and GTFS calendar expansion."
        icon={<ShieldCheck className="w-5 h-5 text-cyan-400" />}
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          {Object.entries(data.quality_checks).map(([key, val]) => (
            <div
              key={key}
              className="flex items-start gap-3 bg-slate-800/45 p-3.5 rounded-xl border border-slate-700/50"
            >
              <CheckCircle2 className="w-4 h-4 text-emerald-400 mt-0.5 flex-shrink-0" />
              <div className="min-w-0">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block">
                  {key.replace(/_/g, ' ')}
                </span>
                <p className="text-sm font-medium text-slate-200 mt-0.5">{val}</p>
              </div>
            </div>
          ))}
        </div>
      </SurfaceCard>

      {/* Source Register Provenance Table */}
      {data.sources.length > 0 && (
        <SurfaceCard
          title="Registered Raw Data Sources"
          subtitle="SHA-256 verification status for CTA ridership CSV and Mobility Database mdb-389 archives."
          icon={<Database className="w-5 h-5 text-cyan-400" />}
          rightSlot={
            <span
              className={`text-xs font-mono px-2.5 py-1 rounded-lg border ${
                missingSources === 0
                  ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/25'
                  : 'bg-amber-500/10 text-amber-300 border-amber-500/25'
              }`}
            >
              {missingSources === 0
                ? 'All Sources Verified'
                : `${missingSources}/${data.sources.length} Raw Files Absent (Reference Mode)`}
            </span>
          }
          noPadding
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-300">
              <thead className="bg-slate-800/70 uppercase text-slate-400">
                <tr>
                  <th className="px-5 py-3">Dataset ID</th>
                  <th className="px-5 py-3">Catalog Date</th>
                  <th className="px-5 py-3 text-right">Bytes</th>
                  <th className="px-5 py-3">SHA-256</th>
                  <th className="px-5 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80 font-mono tabular-nums">
                {data.sources.map((src) => {
                  const isOk = src.status === 'OK';
                  return (
                    <tr key={src.dataset_id} className="hover:bg-slate-800/35 transition">
                      <td className="px-5 py-3 text-cyan-300 font-semibold">{src.dataset_id}</td>
                      <td className="px-5 py-3 text-slate-300">{src.catalog_retrieved_date || '—'}</td>
                      <td className="px-5 py-3 text-right text-slate-400">
                        {src.byte_size > 0 ? src.byte_size.toLocaleString() : '—'}
                      </td>
                      <td className="px-5 py-3 text-slate-400">
                        {src.sha256 ? `${src.sha256.slice(0, 16)}…` : '—'}
                      </td>
                      <td className="px-5 py-3">
                        <span
                          className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
                            isOk
                              ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/25'
                              : 'bg-amber-500/10 text-amber-300 border-amber-500/25'
                          }`}
                        >
                          {src.status}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </SurfaceCard>
      )}

      {/* Snapshot Windows */}
      <SurfaceCard
        title="Mobility Database (mdb-389) 8 GTFS Snapshots & Validity Intervals"
        subtitle="Strict monotonic snapshot assignment: latest catalog_retrieved_date <= service_date."
        icon={<Calendar className="w-5 h-5 text-indigo-400" />}
        rightSlot={
          <span className="text-xs font-medium px-2.5 py-1 rounded-lg bg-indigo-500/10 text-indigo-300 border border-indigo-500/25">
            No Stale Fallback
          </span>
        }
        noPadding
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm text-slate-300">
            <thead className="bg-slate-800/70 text-xs uppercase text-slate-400">
              <tr>
                <th className="px-6 py-3">Snapshot ID</th>
                <th className="px-6 py-3">Catalog Retrieved Date</th>
                <th className="px-6 py-3">Service Date Window</th>
                <th className="px-6 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80 tabular-nums">
              {data.snapshot_windows.map((w, idx) => (
                <tr key={w.snapshot_id} className="hover:bg-slate-800/35 transition">
                  <td className="px-6 py-3.5 font-mono text-cyan-400 font-medium text-xs sm:text-sm">
                    {w.snapshot_id}
                  </td>
                  <td className="px-6 py-3.5 font-mono text-xs sm:text-sm text-slate-300">
                    {w.catalog_retrieved_date}
                  </td>
                  <td className="px-6 py-3.5 font-mono text-xs sm:text-sm font-medium text-white">
                    {w.service_date_from} → {w.service_date_to}
                  </td>
                  <td className="px-6 py-3.5">
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                      Window {idx + 1}/8
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </SurfaceCard>
    </div>
  );
};
