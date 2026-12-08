import React, { useCallback, useEffect, useState } from 'react';
import { api, RankingItem } from '../api/client';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Award,
  CheckCircle2,
  Layers,
  Search,
} from 'lucide-react';
import {
  PageHeader,
  KpiCard,
  SurfaceCard,
  LoadingPanel,
  ErrorPanel,
  EmptyPanel,
} from '../components/ui';

export const ReviewPrioritiesPage: React.FC = () => {
  const [daytype, setDaytype] = useState<string>('W');
  const [sortBy, setSortBy] = useState<string>('service_productivity_metric_rank');
  const [order, setOrder] = useState<string>('asc');
  const [eligibleOnly, setEligibleOnly] = useState<boolean>(true);
  const [search, setSearch] = useState<string>('');
  const [rankings, setRankings] = useState<RankingItem[]>([]);
  const [eligibleCount, setEligibleCount] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchRankings = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .getRankings(daytype, sortBy, order, eligibleOnly)
      .then((res) => {
        setRankings(res.rankings);
        setEligibleCount(res.eligible_routes_count);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load productivity rankings'))
      .finally(() => setLoading(false));
  }, [daytype, sortBy, order, eligibleOnly]);

  useEffect(() => {
    fetchRankings();
  }, [fetchRankings]);

  const toggleSort = (field: string) => {
    if (sortBy === field) {
      setOrder(order === 'asc' ? 'desc' : 'asc');
    } else {
      setSortBy(field);
      setOrder(field === 'service_productivity_metric_rank' || field === 'route' ? 'asc' : 'desc');
    }
  };

  const renderSortIcon = (field: string) => {
    if (sortBy !== field) return <ArrowUpDown className="w-3.5 h-3.5 text-slate-500" />;
    return order === 'asc' ? (
      <ArrowUp className="w-3.5 h-3.5 text-cyan-400" />
    ) : (
      <ArrowDown className="w-3.5 h-3.5 text-cyan-400" />
    );
  };

  const filtered = rankings.filter((r) => {
    if (!search.trim()) return true;
    const q = search.trim().toLowerCase();
    return (
      r.route.toLowerCase().includes(q) ||
      r.planner_review_reasons.some((reason) => reason.toLowerCase().includes(q))
    );
  });

  const topProdHour =
    rankings.length > 0
      ? Math.max(...rankings.map((r) => r.boardings_per_scheduled_service_hour)).toFixed(2)
      : '—';
  const overlapFlaggedCount = rankings.filter((r) => r.overlap_review_flag).length;

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        title="Review Priorities & Productivity"
        subtitle="Ratio-of-sums efficiency indicators, KMeans structural volume archetypes, and explainable planner review triggers."
        provenance={['Observed', 'Scheduled']}
        actions={
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter route or diagnostic..."
                className="bg-slate-900 border border-slate-700 text-slate-100 placeholder-slate-500 rounded-xl pl-8 pr-3 py-1.5 text-xs focus:outline-none focus:border-cyan-400 w-48"
              />
            </div>

            <div className="flex bg-slate-900 border border-slate-800 p-1 rounded-xl">
              {['W', 'A', 'U'].map((dt) => (
                <button
                  key={dt}
                  onClick={() => setDaytype(dt)}
                  className={`px-3 py-1 text-xs font-semibold rounded-lg transition ${
                    daytype === dt
                      ? 'bg-cyan-500 text-white shadow'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {dt === 'W' ? 'Weekday (W)' : dt === 'A' ? 'Saturday (A)' : 'Sunday (U)'}
                </button>
              ))}
            </div>

            <button
              onClick={() => setEligibleOnly(!eligibleOnly)}
              className={`px-3 py-1.5 text-xs font-semibold rounded-xl border transition ${
                eligibleOnly
                  ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                  : 'bg-slate-900 border-slate-700 text-slate-400 hover:text-white'
              }`}
            >
              {eligibleOnly ? 'Eligible Only (≥20 obs)' : 'All Routes'}
            </button>
          </div>
        }
      />

      {error && (
        <ErrorPanel title="Rankings unavailable" message={error} onRetry={fetchRankings} />
      )}

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <KpiCard
          label="Displayed Routes"
          value={loading ? '—' : filtered.length}
          caption={`${eligibleCount} eligible (≥20 obs) in daytype ${daytype}`}
          provenance="Observed"
          icon={<CheckCircle2 className="w-5 h-5 text-emerald-400" />}
          accent="emerald"
        />
        <KpiCard
          label="Peak Boardings / Service Hour"
          value={loading ? '—' : topProdHour}
          caption="Ratio-of-sums leader"
          provenance="Scheduled"
          icon={<Award className="w-5 h-5 text-cyan-400" />}
          accent="cyan"
        />
        <KpiCard
          label="Overlap Review Flags"
          value={loading ? '—' : overlapFlaggedCount}
          caption="Routes sharing ≥50% stops with a partner"
          provenance="Scheduled"
          icon={<Layers className="w-5 h-5 text-amber-400" />}
          accent="amber"
        />
      </div>

      <SurfaceCard noPadding>
        {loading ? (
          <LoadingPanel message="Computing ratio-of-sums productivity ranks..." />
        ) : filtered.length === 0 ? (
          <EmptyPanel message="No route rankings match your current filter criteria." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm text-slate-300">
              <thead className="bg-slate-800/80 text-xs uppercase text-slate-400 border-b border-slate-700/60">
                <tr>
                  <th
                    className="px-5 py-3.5 cursor-pointer hover:text-white select-none"
                    onClick={() => toggleSort('service_productivity_metric_rank')}
                  >
                    <div className="flex items-center gap-1.5">
                      <span>Rank</span>
                      {renderSortIcon('service_productivity_metric_rank')}
                    </div>
                  </th>
                  <th
                    className="px-5 py-3.5 cursor-pointer hover:text-white select-none"
                    onClick={() => toggleSort('route')}
                  >
                    <div className="flex items-center gap-1.5">
                      <span>Route</span>
                      {renderSortIcon('route')}
                    </div>
                  </th>
                  <th
                    className="px-5 py-3.5 cursor-pointer hover:text-white text-right select-none"
                    onClick={() => toggleSort('observed_demand')}
                  >
                    <div className="flex items-center justify-end gap-1.5">
                      <span>Observed Demand</span>
                      {renderSortIcon('observed_demand')}
                    </div>
                  </th>
                  <th
                    className="px-5 py-3.5 cursor-pointer hover:text-white text-right select-none"
                    onClick={() => toggleSort('boardings_per_scheduled_trip')}
                  >
                    <div className="flex items-center justify-end gap-1.5">
                      <span>Boardings / Trip</span>
                      {renderSortIcon('boardings_per_scheduled_trip')}
                    </div>
                  </th>
                  <th
                    className="px-5 py-3.5 cursor-pointer hover:text-white text-right select-none"
                    onClick={() => toggleSort('boardings_per_scheduled_service_hour')}
                  >
                    <div className="flex items-center justify-end gap-1.5">
                      <span>Boardings / Hour</span>
                      {renderSortIcon('boardings_per_scheduled_service_hour')}
                    </div>
                  </th>
                  <th className="px-5 py-3.5">Structural Archetype</th>
                  <th className="px-5 py-3.5">Review Diagnostics</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80 tabular-nums">
                {filtered.map((r) => (
                  <tr key={r.route} className="hover:bg-slate-800/40 transition">
                    <td className="px-5 py-3.5 font-mono font-bold text-cyan-400">
                      {r.service_productivity_metric_rank ? `#${r.service_productivity_metric_rank}` : '—'}
                    </td>
                    <td className="px-5 py-3.5">
                      <span className="font-bold text-white font-mono bg-slate-800 px-2.5 py-1 rounded-lg border border-slate-700">
                        {r.route}
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-right font-medium text-slate-200">
                      {r.observed_demand.toLocaleString()}
                      <span className="text-[11px] text-slate-400 block">({r.n_obs} obs)</span>
                    </td>
                    <td className="px-5 py-3.5 text-right font-mono font-semibold text-emerald-400">
                      {r.boardings_per_scheduled_trip.toFixed(2)}
                    </td>
                    <td className="px-5 py-3.5 text-right font-mono font-semibold text-indigo-400">
                      {r.boardings_per_scheduled_service_hour.toFixed(2)}
                    </td>
                    <td className="px-5 py-3.5">
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold bg-slate-800 text-slate-300 border border-slate-700">
                        <Layers className="w-3.5 h-3.5 text-cyan-400" />
                        Archetype #{r.cluster_id ?? 0}
                      </span>
                    </td>
                    <td className="px-5 py-3.5">
                      {r.planner_review_reasons.length === 0 ? (
                        <span className="text-xs text-slate-500">Within normal operating band</span>
                      ) : (
                        <div className="flex flex-wrap gap-1.5">
                          {r.planner_review_reasons.map((reason, idx) => (
                            <span
                              key={idx}
                              className={`text-[11px] px-2.5 py-0.5 rounded-full font-medium border ${
                                reason.includes('redundancy')
                                  ? 'bg-amber-500/10 text-amber-300 border-amber-500/25'
                                  : reason.includes('Top-tier')
                                  ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/25'
                                  : 'bg-rose-500/10 text-rose-300 border-rose-500/25'
                              }`}
                            >
                              {reason}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SurfaceCard>
    </div>
  );
};
