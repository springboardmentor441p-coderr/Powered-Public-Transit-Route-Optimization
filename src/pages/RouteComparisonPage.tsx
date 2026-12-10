import React, { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import { TransitMap } from '../components/map/TransitMap';
import {
  ErrorState,
  LoadingState,
  Panel,
  PanelHeader,
  Select,
} from '../components/ui/Primitives';

export function RouteComparisonPage() {
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  const { data: routesRes, isLoading } = useQuery({
    queryKey: ['compare-route-options'],
    queryFn: async () => (await api.get('/routes?limit=500')).data,
  });

  useEffect(() => {
    if (selectedIds.length === 0 && routesRes?.routes?.length >= 2) {
      const observed = routesRes.routes.filter((r: any) => r.eligible);
      const pool = observed.length >= 2 ? observed : routesRes.routes;
      setSelectedIds([pool[0].id, pool[1].id]);
    }
  }, [routesRes, selectedIds.length]);

  const { data: compRes, isLoading: compLoading, error } = useQuery({
    queryKey: ['route-comparison', selectedIds.join(',')],
    queryFn: async () =>
      (await api.get(`/analytics/route-comparison?routeIds=${encodeURIComponent(selectedIds.join(','))}`))
        .data,
    enabled: selectedIds.length >= 2,
  });

  if (isLoading) return <LoadingState message="Loading routes for comparison..." />;

  const routesList = routesRes?.routes || [];
  const updateSlot = (slotIdx: number, newId: string) => {
    setSelectedIds((prev) => {
      const next = [...prev];
      next[slotIdx] = newId;
      return [...new Set(next)];
    });
  };

  const addRouteSlot = () => {
    const unused = routesList.find((r: any) => !selectedIds.includes(r.id));
    if (unused && selectedIds.length < 4) {
      setSelectedIds((prev) => [...prev, unused.id]);
    }
  };

  const comparedRoutes = compRes?.routes || [];
  const pairwise = compRes?.pairwise || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Route Comparison & Corridor Overlap</h1>
          <p className="text-sm text-slate-400 mt-1">
            Compare demand intensity, service supply, geometry, and shared-stop merge considerations across corridors.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {selectedIds.map((rid, idx) => (
            <Select
              key={idx}
              value={rid}
              onChange={(e) => updateSlot(idx, e.target.value)}
            >
              {routesList.map((r: any) => (
                <option key={r.id} value={r.id}>
                  {r.route_short_name} {r.eligible ? '' : '(GTFS only)'}
                </option>
              ))}
            </Select>
          ))}
          {selectedIds.length < 4 && (
            <button
              type="button"
              onClick={addRouteSlot}
              className="px-3 py-2 text-xs rounded-lg bg-[#1E2D47] text-teal-300 border border-slate-400/20 hover:bg-[#263858] cursor-pointer"
            >
              + Add Route
            </button>
          )}
        </div>
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'SCHEDULED']}
        note="Shared stops alone do not imply merge feasibility without exclusive-coverage and transfer analysis."
      />

      {compLoading && <LoadingState message="Computing corridor comparison..." />}
      {error && <ErrorState message="Could not compare selected routes." />}

      {comparedRoutes.length >= 2 && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <Panel className="lg:col-span-6">
              <PanelHeader title="Corridor Geometry Overlay" />
              <TransitMap
                routes={comparedRoutes}
                compareRouteIds={comparedRoutes.map((r: any) => r.id)}
                height={360}
              />
            </Panel>

            <Panel className="lg:col-span-6">
              <PanelHeader
                title="Hourly Observed Demand Comparison"
                subtitle="Matched recent 72-hour passenger boardings across selected corridors."
              />
              <PlotlyChart
                height={360}
                data={comparedRoutes.map((r: any, idx: number) => ({
                  x: (r.hourly_series || []).map((p: any) => p.timestamp),
                  y: (r.hourly_series || []).map((p: any) => p.ridership),
                  type: 'scatter',
                  mode: 'lines',
                  name: r.route_short_name,
                  line: {
                    color: ['#14B8A6', '#38BDF8', '#F59E0B', '#A78BFA'][idx % 4],
                    width: 2.2,
                  },
                }))}
                layout={{ yaxis: { title: { text: 'Boardings / Hour' } } }}
              />
            </Panel>
          </div>

          {/* Comparison Metrics Table */}
          <Panel>
            <PanelHeader title="Side-by-Side Service & Demand Matrix" />
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                    <th className="py-2 pr-4 font-medium">Route</th>
                    <th className="py-2 pr-4 font-medium text-right">Weekday Trips</th>
                    <th className="py-2 pr-4 font-medium text-right">Service Hours</th>
                    <th className="py-2 pr-4 font-medium text-right">Length (km)</th>
                    <th className="py-2 pr-4 font-medium text-right">Stops</th>
                    <th className="py-2 pr-4 font-medium text-right">Demand / Trip</th>
                    <th className="py-2 pr-4 font-medium text-right">Demand / Hr</th>
                    <th className="py-2 font-medium text-right">Coverage</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-400/10">
                  {comparedRoutes.map((r: any) => (
                    <tr key={r.id}>
                      <td className="py-3 pr-4 font-mono font-semibold text-teal-400">
                        {r.route_short_name}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums">
                        {r.scheduled_trips_weekday}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums">
                        {r.scheduled_service_hours_weekday}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums">
                        {r.route_length_km}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums">
                        {r.stop_count}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums">
                        {r.profile?.demand_per_trip ?? 'N/A'}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums">
                        {r.profile?.demand_per_service_hour ?? 'N/A'}
                      </td>
                      <td className="py-3 text-right font-mono tabular-nums">
                        {r.profile?.coverage_pct ?? 0}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          {/* Pairwise Corridor Merge Review Considerations */}
          <Panel>
            <PanelHeader
              title="Corridor Overlap & Merge Review Considerations"
              subtitle="Evaluates shared stops, exclusive stop coverage, directions, and service-window alignment."
            />
            <div className="space-y-4">
              {pairwise.map((p: any, idx: number) => (
                <div
                  key={idx}
                  className="py-3 border-b border-slate-400/10 last:border-b-0 text-xs space-y-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-sm text-sky-400">
                      {p.route_a_short} ↔ {p.route_b_short}
                    </span>
                    <span className="font-mono text-slate-300">
                      {p.merge_review.shared_stop_count} shared stops · Jaccard{' '}
                      {(p.merge_review.jaccard_similarity * 100).toFixed(1)}% · Exclusive stops:{' '}
                      {p.merge_review.exclusive_stops_a} / {p.merge_review.exclusive_stops_b}
                    </span>
                  </div>
                  <div className="text-slate-400">
                    Corridor duplication candidate:{' '}
                    <span
                      className={
                        p.merge_review.corridor_duplication_candidate
                          ? 'text-amber-300 font-medium'
                          : 'text-slate-300'
                      }
                    >
                      {p.merge_review.corridor_duplication_candidate
                        ? 'Yes — warrants corridor coordination study'
                        : 'Low overlap'}
                    </span>{' '}
                    · Service span gap: {p.merge_review.service_span_gap_hours} hrs
                  </div>
                  <p className="text-slate-400">{p.merge_review.caution}</p>
                </div>
              ))}
            </div>
          </Panel>
        </>
      )}
    </div>
  );
}
