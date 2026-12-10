import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import {
  ErrorState,
  LoadingState,
  Panel,
  PanelHeader,
} from '../components/ui/Primitives';

export function ReviewPrioritiesPage() {
  const [indicator, setIndicator] = useState('composite_priority');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['review-priorities', indicator],
    queryFn: async () =>
      (await api.get(`/ml/review-priorities?indicator=${encodeURIComponent(indicator)}`)).data,
  });

  if (isLoading) return <LoadingState message="Computing explainable review priorities..." />;
  if (error || !data) {
    return (
      <ErrorState
        message={(error as any)?.response?.data?.error || 'Could not load review priorities.'}
        onRetry={() => void refetch()}
      />
    );
  }

  const ranking = data.ranking;
  const rankedList = ranking?.ranked || [];
  const unrankedList = ranking?.unranked || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Review Priorities</h1>
          <p className="text-sm text-slate-400 mt-1">{data.methodologyNote}</p>
        </div>

        <div className="flex flex-wrap items-center gap-1 p-1 bg-[#111B2D] border border-slate-400/15 rounded-lg">
          {(data.availableIndicators || []).map((ind: any) => (
            <button
              key={ind.key}
              type="button"
              onClick={() => setIndicator(ind.key)}
              className={`px-3 py-1.5 text-xs rounded-md transition-colors whitespace-nowrap cursor-pointer ${
                indicator === ind.key
                  ? 'bg-teal-500 text-slate-950 font-semibold'
                  : 'text-slate-300 hover:text-slate-100'
              }`}
            >
              {ind.name}
            </button>
          ))}
        </div>
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'SCHEDULED']}
        observationPeriod={data.observationPeriod}
        note={`Formula: ${ranking?.indicator?.formula} · Eligible: ${ranking?.eligible_count} · Unranked: ${ranking?.unranked_count}`}
      />

      <div className="bg-[#111B2D] border border-amber-400/20 rounded-xl px-4 py-3 text-xs text-slate-300">
        <span className="font-semibold text-amber-300 mr-2">Decision-Support Notice:</span>
        Priority scores triage corridors for planner inspection using matched-period boardings and GTFS supply ratios. Rankings do not confirm onboard crowding, vehicle capacity breaches, or automated service cuts without field passenger-load verification.
      </div>

      <Panel>
        <PanelHeader
          title={ranking?.indicator?.name || 'Ranked Routes'}
          subtitle={`Direction: ${ranking?.indicator?.direction} · Denominator: ${ranking?.indicator?.denominator}`}
        />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                <th className="py-2.5 pr-4 font-medium">Rank</th>
                <th className="py-2.5 pr-4 font-medium">Route</th>
                <th className="py-2.5 pr-4 font-medium">Peer Group</th>
                <th className="py-2.5 pr-4 font-medium text-right">Score / Value</th>
                <th className="py-2.5 pr-4 font-medium text-right">Coverage</th>
                <th className="py-2.5 pr-4 font-medium">Contributing Factors & Peak Hours</th>
                <th className="py-2.5 font-medium">Recommended Investigation</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {rankedList.map((r: any) => (
                <tr key={r.route_id} className="hover:bg-slate-800/40 align-top">
                  <td className="py-3 pr-4 font-mono font-bold text-teal-400 tabular-nums">
                    #{r.rank}
                  </td>
                  <td className="py-3 pr-4">
                    <Link
                      to={`/intelligence?route=${encodeURIComponent(r.route_id)}`}
                      className="font-semibold text-slate-100 hover:text-teal-400"
                    >
                      {r.route_short_name}
                    </Link>
                    <div className="text-xs text-slate-400 truncate max-w-[160px]">
                      {r.route_long_name}
                    </div>
                  </td>
                  <td className="py-3 pr-4 text-xs text-sky-400 whitespace-nowrap">
                    {r.peer_group}
                  </td>
                  <td className="py-3 pr-4 text-right font-mono font-semibold text-slate-100 tabular-nums">
                    {r.value}
                  </td>
                  <td className="py-3 pr-4 text-right font-mono text-xs text-slate-300 tabular-nums whitespace-nowrap">
                    {r.coverage_pct}% ({r.eligible_observations}h)
                  </td>
                  <td className="py-3 pr-4 text-xs text-slate-300 max-w-sm space-y-1">
                    <div>{r.ranking_reason}</div>
                    {(r.contributing_factors || []).length > 0 && (
                      <div className="font-mono text-[11px] text-slate-400">
                        {r.contributing_factors.join(' · ')}
                      </div>
                    )}
                    {(r.peak_hours || []).length > 0 && (
                      <div className="text-[11px] text-sky-300">
                        Peak hours:{' '}
                        {r.peak_hours
                          .slice(0, 3)
                          .map((p: any) => `${p.label} (${p.mean_ridership})`)
                          .join(', ')}
                      </div>
                    )}
                  </td>
                  <td className="py-3 text-xs text-slate-300 max-w-xs space-y-1">
                    <div className="text-teal-300">
                      {r.recommended_investigation || 'Inspect route intelligence breakdown.'}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Missing info: {r.missing_information}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {/* Explicitly Disclosed Unranked Routes */}
      <Panel>
        <PanelHeader
          title={`Unranked Routes (${unrankedList.length})`}
          subtitle="Routes failing minimum observation or schedule eligibility criteria are never assigned artificial rankings."
        />
        <div className="overflow-x-auto max-h-96 overflow-y-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                <th className="py-2 pr-4 font-medium">Route</th>
                <th className="py-2 pr-4 font-medium text-right">Observed Hrs</th>
                <th className="py-2 font-medium">Exclusion Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {unrankedList.slice(0, 60).map((u: any) => (
                <tr key={u.route_id} className="hover:bg-slate-800/30">
                  <td className="py-2.5 pr-4">
                    <span className="font-mono text-slate-200">{u.route_short_name}</span>
                    <span className="text-xs text-slate-500 ml-2">{u.route_long_name}</span>
                  </td>
                  <td className="py-2.5 pr-4 text-right font-mono text-xs text-slate-400 tabular-nums">
                    {u.observed_hours}
                  </td>
                  <td className="py-2.5 text-xs text-amber-300">
                    {(u.reasons || []).join('; ')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
