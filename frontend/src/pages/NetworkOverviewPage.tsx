import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api, RouteSummary } from '../api/client';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts';
import { MapPin, Filter, Activity, Bus, TrendingUp } from 'lucide-react';
import L from 'leaflet';
import {
  PageHeader,
  KpiCard,
  SurfaceCard,
  LoadingPanel,
  ErrorPanel,
  EmptyPanel,
} from '../components/ui';

export const NetworkOverviewPage: React.FC = () => {
  const [routes, setRoutes] = useState<RouteSummary[]>([]);
  const [daytype, setDaytype] = useState<string>('All');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const mapRef = useRef<HTMLDivElement>(null);
  const leafletMap = useRef<L.Map | null>(null);

  const fetchRoutes = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .getRoutes(daytype === 'All' ? undefined : daytype)
      .then((res) => setRoutes(res.routes))
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load network routes'))
      .finally(() => setLoading(false));
  }, [daytype]);

  useEffect(() => {
    fetchRoutes();
  }, [fetchRoutes]);

  // Leaflet Schematic Corridor Map Initialization
  useEffect(() => {
    if (!mapRef.current) return;
    if (leafletMap.current) {
      leafletMap.current.remove();
    }

    const map = L.map(mapRef.current).setView([41.8781, -87.6298], 11);
    leafletMap.current = map;

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors · Schematic CTA Trunk Overlay',
      maxZoom: 19,
    }).addTo(map);

    const corridors = [
      { name: 'Route 22 / N22 (Clark)', coords: [[41.99, -87.67], [41.94, -87.65], [41.88, -87.63], [41.83, -87.62]], color: '#00a1de' },
      { name: 'Route 49 / X49 (Western)', coords: [[42.01, -87.69], [41.92, -87.69], [41.85, -87.69], [41.75, -87.69]], color: '#c60c30' },
      { name: 'Route 79 (79th St)', coords: [[41.75, -87.75], [41.75, -87.69], [41.75, -87.62], [41.75, -87.56]], color: '#10b981' },
      { name: 'Route 66 (Chicago Ave)', coords: [[41.896, -87.77], [41.896, -87.71], [41.896, -87.65], [41.896, -87.61]], color: '#f59e0b' },
      { name: 'Route 20 (Madison)', coords: [[41.881, -87.77], [41.881, -87.71], [41.881, -87.65], [41.881, -87.62]], color: '#8b5cf6' },
      { name: 'Route J14 (Jeffery Jump)', coords: [[41.88, -87.62], [41.83, -87.61], [41.76, -87.58], [41.71, -87.56]], color: '#ec4899' },
    ];

    corridors.forEach((c) => {
      L.polyline(c.coords as L.LatLngExpression[], {
        color: c.color,
        weight: 4,
        opacity: 0.85,
      })
        .addTo(map)
        .bindPopup(`<b>${c.name}</b><br/>Indicative Trunk Corridor`);
    });

    const hubs = [
      { name: 'Loop / Downtown Intermodal Hub', lat: 41.882, lng: -87.630 },
      { name: '95th / Dan Ryan Transit Center', lat: 41.722, lng: -87.624 },
      { name: 'Jefferson Park Transit Center', lat: 41.970, lng: -87.763 },
      { name: 'Howard Terminal (North Hub)', lat: 42.019, lng: -87.672 },
    ];

    hubs.forEach((h) => {
      L.circleMarker([h.lat, h.lng], {
        radius: 7,
        fillColor: '#38bdf8',
        color: '#ffffff',
        weight: 2,
        opacity: 1,
        fillOpacity: 0.9,
      })
        .addTo(map)
        .bindPopup(`<b>${h.name}</b><br/>CTA Rail-Bus Hub`);
    });

    return () => {
      map.remove();
      leafletMap.current = null;
    };
  }, []);

  const totalBoardings = routes.reduce((acc, r) => acc + r.total_boardings, 0);
  const avgDailyPerRoute =
    routes.length > 0
      ? Math.round(routes.reduce((acc, r) => acc + r.avg_daily_boardings, 0) / routes.length)
      : 0;
  const topRoute = routes[0];

  const chartData = routes.slice(0, 15).map((r) => ({
    route: `Rt ${r.route}`,
    boardings: r.total_boardings,
    avgDaily: r.avg_daily_boardings,
  }));

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        title="CTA Network Demand Overview"
        subtitle="System-wide bus ridership observations across matched service routes and daytype schedules."
        provenance={['Observed', 'Scheduled']}
        actions={
          <div className="flex flex-wrap items-center gap-1.5 bg-slate-900 border border-slate-800 p-1.5 rounded-xl">
            <Filter className="w-3.5 h-3.5 text-slate-400 ml-1.5" />
            <span className="text-xs text-slate-400 font-semibold mr-1">Daytype:</span>
            {['All', 'W', 'A', 'U'].map((dt) => (
              <button
                key={dt}
                onClick={() => setDaytype(dt)}
                className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition ${
                  daytype === dt
                    ? 'bg-cyan-500 text-white shadow'
                    : 'text-slate-400 hover:text-white hover:bg-slate-800'
                }`}
              >
                {dt === 'All'
                  ? 'All Days'
                  : dt === 'W'
                  ? 'Weekday (W)'
                  : dt === 'A'
                  ? 'Saturday (A)'
                  : 'Sunday (U)'}
              </button>
            ))}
          </div>
        }
      />

      {error && (
        <ErrorPanel title="Network routes failed to load" message={error} onRetry={fetchRoutes} />
      )}

      {/* KPI Stats */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard
          label="Total Passenger Rides"
          value={loading ? '—' : totalBoardings.toLocaleString()}
          caption={daytype === 'All' ? 'Full matched observation window' : `Filtered to daytype ${daytype}`}
          provenance="Observed"
          icon={<Activity className="w-5 h-5 text-cyan-400" />}
          accent="cyan"
        />
        <KpiCard
          label="Mean Daily Route Volume"
          value={loading ? '—' : avgDailyPerRoute.toLocaleString()}
          caption="Average daily boardings per route"
          provenance="Observed"
          icon={<TrendingUp className="w-5 h-5 text-indigo-400" />}
          accent="indigo"
        />
        <KpiCard
          label="Active Transit Routes"
          value={loading ? '—' : routes.length}
          caption="String route IDs preserved"
          provenance="Scheduled"
          icon={<Bus className="w-5 h-5 text-emerald-400" />}
          accent="emerald"
        />
        <KpiCard
          label="Highest-Volume Route"
          value={loading ? '—' : topRoute ? `Route ${topRoute.route}` : '—'}
          caption={topRoute ? `${topRoute.total_boardings.toLocaleString()} total rides` : 'No data'}
          provenance="Observed"
          icon={<MapPin className="w-5 h-5 text-amber-400" />}
          accent="amber"
        />
      </div>

      {/* Map + Chart Split */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-stretch">
        <SurfaceCard
          title="Chicago Metropolitan Corridor Schematic"
          subtitle="Indicative trunk alignment overlay (schematic reference — not raw GTFS shapes.txt geometry)."
          icon={<MapPin className="w-4 h-4 text-cyan-400" />}
          provenance="Scheduled"
          rightSlot={
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] px-2.5 py-1 rounded-lg font-mono bg-amber-500/10 text-amber-300 border border-amber-500/25">
                Indicative Schematic
              </span>
              <span className="text-[11px] px-2.5 py-1 rounded-lg font-mono bg-slate-800 text-slate-300 border border-slate-700/70">
                mdb-389-202607110020
              </span>
            </div>
          }
        >
          <div ref={mapRef} className="w-full h-[380px] rounded-xl border border-slate-800" />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
            <span>Highlighted Trunks: 22/N22, 49/X49, 79, 66, 20, J14</span>
            <span className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full bg-cyan-400" /> Key Intermodal Hub
            </span>
          </div>
        </SurfaceCard>

        <SurfaceCard
          title="Top 15 Routes by Total Passenger Boardings"
          subtitle={`Ordered descending for ${daytype === 'All' ? 'all daytypes' : `daytype ${daytype}`}.`}
          icon={<Activity className="w-4 h-4 text-emerald-400" />}
          provenance="Observed"
          rightSlot={
            <span className="text-xs font-mono text-slate-300 px-2.5 py-1 rounded-lg bg-slate-800 border border-slate-700/70">
              {daytype === 'All' ? 'All Days' : `Daytype ${daytype}`}
            </span>
          }
        >
          {loading ? (
            <LoadingPanel message="Loading route demand distribution..." />
          ) : chartData.length === 0 ? (
            <EmptyPanel message="No routes matched the selected daytype filter." />
          ) : (
            <div className="w-full h-[380px]">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData} margin={{ top: 10, right: 20, left: 10, bottom: 45 }}>
                  <defs>
                    <linearGradient id="boardingsGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#06b6d4" stopOpacity={0.75} />
                      <stop offset="95%" stopColor="#06b6d4" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis
                    dataKey="route"
                    stroke="#64748b"
                    tick={{ fill: '#94a3b8', fontSize: 11 }}
                    angle={-35}
                    textAnchor="end"
                  />
                  <YAxis
                    stroke="#64748b"
                    tick={{ fill: '#94a3b8', fontSize: 11 }}
                    tickFormatter={(val) => `${(val / 1000).toFixed(0)}k`}
                    label={{
                      value: 'Total Boardings',
                      angle: -90,
                      position: 'insideLeft',
                      fill: '#94a3b8',
                      fontSize: 11,
                    }}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: '#334155',
                      borderRadius: '0.75rem',
                      color: '#f8fafc',
                      fontSize: '12px',
                    }}
                    formatter={(val: number, name: string) => [
                      val.toLocaleString(),
                      name === 'boardings' ? 'Total Boardings' : 'Avg Daily',
                    ]}
                  />
                  <Area
                    type="monotone"
                    dataKey="boardings"
                    stroke="#06b6d4"
                    strokeWidth={2.5}
                    fillOpacity={1}
                    fill="url(#boardingsGrad)"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </SurfaceCard>
      </div>
    </div>
  );
};
