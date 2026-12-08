import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api, RouteCompareResponse, RouteSummary } from '../api/client';
import { GitCompare, MapPin, Search, X } from 'lucide-react';
import L from 'leaflet';
import {
  PageHeader,
  SurfaceCard,
  LoadingPanel,
  ErrorPanel,
  EmptyPanel,
} from '../components/ui';

const QUICK_PAIRS: Array<{ label: string; routes: string[] }> = [
  { label: 'Western: 49 vs X49', routes: ['49', 'X49'] },
  { label: 'Clark: 22 vs N22', routes: ['22', 'N22'] },
  { label: 'East-West: 20 vs 66', routes: ['20', '66'] },
  { label: 'South Lakefront: 79 vs J14', routes: ['79', 'J14'] },
];

export const RouteComparisonPage: React.FC = () => {
  const [availableRoutes, setAvailableRoutes] = useState<RouteSummary[]>([]);
  const [selected, setSelected] = useState<string[]>(['49', 'X49']);
  const [routeFilter, setRouteFilter] = useState<string>('');
  const [compareData, setCompareData] = useState<RouteCompareResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const mapRef = useRef<HTMLDivElement>(null);
  const leafletMap = useRef<L.Map | null>(null);

  useEffect(() => {
    api
      .getRoutes()
      .then((res) => setAvailableRoutes(res.routes))
      .catch(() => {
        // Non-fatal: quick pairs still work if route list fails
      });
  }, []);

  const runComparison = useCallback(() => {
    if (selected.length < 2) return;
    setLoading(true);
    setError(null);
    api
      .compareRoutes(selected)
      .then(setCompareData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to compare routes'))
      .finally(() => setLoading(false));
  }, [selected]);

  useEffect(() => {
    runComparison();
  }, [runComparison]);

  // Leaflet Schematic Corridor Alignment
  useEffect(() => {
    if (!mapRef.current) return;
    if (leafletMap.current) {
      leafletMap.current.remove();
    }

    const map = L.map(mapRef.current).setView([41.8781, -87.68], 11);
    leafletMap.current = map;

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors · Indicative Schematic Alignment',
      maxZoom: 19,
    }).addTo(map);

    const colors = ['#00a1de', '#f43f5e', '#10b981', '#f59e0b'];
    selected.forEach((r, idx) => {
      const color = colors[idx % colors.length];
      const lon = -87.67 - idx * 0.015;
      const coords: L.LatLngExpression[] = [
        [42.01, lon],
        [41.95, lon],
        [41.88, lon],
        [41.80, lon],
        [41.74, lon],
      ];
      L.polyline(coords, { color, weight: 4, opacity: 0.85 })
        .addTo(map)
        .bindPopup(`<b>Route ${r}</b><br/>Indicative Schematic Trace`);
    });

    return () => {
      map.remove();
      leafletMap.current = null;
    };
  }, [selected]);

  const toggleRoute = (route: string) => {
    if (selected.includes(route)) {
      if (selected.length > 2) {
        setSelected(selected.filter((r) => r !== route));
      }
    } else if (selected.length < 4) {
      setSelected([...selected, route]);
    }
  };

  const filteredRoutes = availableRoutes
    .filter((r) => {
      if (!routeFilter.trim()) return true;
      return r.route.toLowerCase().includes(routeFilter.trim().toLowerCase());
    })
    .slice(0, 36);

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        title="Corridor Overlap & Route Comparison"
        subtitle="Compare any 2 to 4 routes side-by-side on demand, service productivity, exclusive stops, and Jaccard overlap."
        badge={compareData ? `Snapshot: ${compareData.geometry_snapshot_version}` : undefined}
        provenance={['Observed', 'Scheduled']}
      />

      {/* Route Selector Panel */}
      <SurfaceCard
        title="Route Selection (2 to 4 Routes)"
        subtitle="Pick from all 125 network routes or jump to an express/local trunk pair."
        rightSlot={
          <div className="flex flex-wrap gap-1.5">
            {QUICK_PAIRS.map((pair) => (
              <button
                key={pair.label}
                onClick={() => setSelected(pair.routes)}
                className="text-[11px] font-medium px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 transition"
              >
                {pair.label}
              </button>
            ))}
          </div>
        }
      >
        <div className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold text-slate-400">Active:</span>
              {selected.map((r) => (
                <button
                  key={r}
                  onClick={() => toggleRoute(r)}
                  disabled={selected.length <= 2}
                  title={selected.length <= 2 ? 'At least 2 routes required' : `Remove Route ${r}`}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-mono font-bold bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 disabled:opacity-80"
                >
                  Route {r}
                  {selected.length > 2 && <X className="w-3 h-3" />}
                </button>
              ))}
            </div>

            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={routeFilter}
                onChange={(e) => setRouteFilter(e.target.value)}
                placeholder="Search any route ID..."
                className="bg-slate-950/70 border border-slate-700 text-slate-100 placeholder-slate-500 rounded-xl pl-8 pr-3 py-1.5 text-xs focus:outline-none focus:border-cyan-400 w-full sm:w-52"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto pr-1">
            {(filteredRoutes.length > 0
              ? filteredRoutes.map((r) => r.route)
              : ['49', 'X49', '22', 'N22', '20', '66', '79', '8', '9', 'J14', '147']
            ).map((r) => {
              const isSelected = selected.includes(r);
              const disabled = !isSelected && selected.length >= 4;
              return (
                <button
                  key={r}
                  onClick={() => toggleRoute(r)}
                  disabled={disabled}
                  className={`px-2.5 py-1 text-xs font-mono font-semibold rounded-lg border transition ${
                    isSelected
                      ? 'bg-cyan-500 text-white border-cyan-400 shadow'
                      : disabled
                      ? 'bg-slate-900/40 text-slate-600 border-slate-800 cursor-not-allowed'
                      : 'bg-slate-800/80 text-slate-300 border-slate-700 hover:text-white hover:bg-slate-700'
                  }`}
                >
                  {r}
                </button>
              );
            })}
          </div>
        </div>
      </SurfaceCard>

      {error && (
        <ErrorPanel title="Route comparison failed" message={error} onRetry={runComparison} />
      )}

      {/* Side-by-Side KPI Cards */}
      {loading && !compareData ? (
        <LoadingPanel message="Computing stop overlap & route metrics..." />
      ) : compareData ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {compareData.routes.map((r) => (
            <div
              key={r.route}
              className="bg-slate-900/75 border border-slate-800/90 p-5 rounded-2xl shadow-lg space-y-3"
            >
              <div className="flex items-center justify-between">
                <span className="text-sm font-bold font-mono text-cyan-400">Route {r.route}</span>
                <span className="text-xs px-2 py-0.5 rounded-md bg-slate-800 text-slate-300 font-mono tabular-nums">
                  {r.served_stops_count} Stops
                </span>
              </div>
              <div className="space-y-2 text-xs tabular-nums">
                <div className="flex justify-between">
                  <span className="text-slate-400">Total Boardings:</span>
                  <span className="font-semibold text-white">
                    {r.total_boardings.toLocaleString()}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Scheduled Trips:</span>
                  <span className="font-semibold text-white">
                    {r.total_scheduled_trips.toLocaleString()}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Boardings / Hour:</span>
                  <span className="font-semibold text-indigo-400 font-mono">
                    {r.boardings_per_scheduled_service_hour.toFixed(2)}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Exclusive Stops:</span>
                  <span className="font-semibold text-emerald-400 font-mono">
                    {r.exclusive_stops_count} stops
                  </span>
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {/* Map & Overlap Metrics Table Split */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-stretch">
        <SurfaceCard
          title="Indicative Corridor Alignment Schematic"
          subtitle="Visual placeholder traces only — stop overlap counts below use exact route_overlap.parquet stop sets."
          icon={<MapPin className="w-4 h-4 text-cyan-400" />}
          provenance="Scheduled"
          rightSlot={
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] px-2.5 py-1 rounded-lg font-mono bg-amber-500/10 text-amber-300 border border-amber-500/25">
                Schematic Trace
              </span>
              {compareData && (
                <span className="text-[11px] px-2.5 py-1 rounded-lg font-mono bg-slate-800 text-slate-300 border border-slate-700/70">
                  {compareData.geometry_snapshot_version}
                </span>
              )}
            </div>
          }
        >
          <div ref={mapRef} className="w-full h-[360px] rounded-xl border border-slate-800" />
        </SurfaceCard>

        <SurfaceCard
          title="Pairwise Stop Overlap & Jaccard Containment"
          subtitle="Computed over stop sets S_A and S_B for the selected snapshot."
          icon={<GitCompare className="w-4 h-4 text-rose-400" />}
          provenance="Scheduled"
        >
          {!compareData || compareData.pairwise_overlaps.length === 0 ? (
            <EmptyPanel message="No pairwise overlap rows available for these routes." />
          ) : (
            <div className="space-y-4">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs text-slate-300">
                  <thead className="bg-slate-800/80 uppercase text-slate-400">
                    <tr>
                      <th className="px-3 py-2.5">Pair</th>
                      <th className="px-3 py-2.5 text-right">Shared Stops</th>
                      <th className="px-3 py-2.5 text-right">Jaccard</th>
                      <th className="px-3 py-2.5 text-right">Smaller-Route Overlap</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80 tabular-nums">
                    {compareData.pairwise_overlaps.map((ov, idx) => (
                      <tr key={idx} className="hover:bg-slate-800/40">
                        <td className="px-3 py-3 font-mono font-semibold text-white">
                          {ov.route_a} ↔ {ov.route_b}
                        </td>
                        <td className="px-3 py-3 text-right font-mono text-cyan-400 font-bold">
                          {ov.shared_stops_count}
                        </td>
                        <td className="px-3 py-3 text-right font-mono text-slate-300">
                          {(ov.jaccard_similarity * 100).toFixed(1)}%
                        </td>
                        <td className="px-3 py-3 text-right font-mono font-bold text-amber-400">
                          {(ov.smaller_route_overlap * 100).toFixed(1)}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="text-xs text-slate-400 bg-slate-800/40 p-3 rounded-xl border border-slate-800">
                Smaller-route overlap = |S_A ∩ S_B| / min(|S_A|, |S_B|). Identifies express/local pairs and corridor redundancy.
              </p>
            </div>
          )}
        </SurfaceCard>
      </div>
    </div>
  );
};
