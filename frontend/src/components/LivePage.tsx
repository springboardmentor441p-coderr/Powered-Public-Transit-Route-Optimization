import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CircleMarker,
  MapContainer,
  Polyline,
  TileLayer,
  Tooltip as LeafletTooltip,
} from "react-leaflet";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  api,
  fmtInt,
  fmtNum,
  fmtPct,
  GroupsData,
  LiveEvaluationResponse,
  LiveForecastResponse,
  LiveScoreRunResponse,
  LiveStatus,
  LiveVehiclesResponse,
  NOT_AVAILABLE,
  SavedLiveForecast,
} from "../api";
import { PageHeader } from "./PageHeader";

interface LivePageProps {
  route: string;
  geometries: GroupsData["geometries"] | null;
  status: LiveStatus | null;
  statusError: string | null;
  isTabActive: boolean;
  onRefreshStatus: () => void;
}

const OCC_LABELS: Record<string, string> = {
  seatsAvailable: "Seats available",
  standingAvailable: "Standing available",
  full: "Full",
};

function formatOccupancy(occ: string | null | undefined): string {
  if (!occ) return NOT_AVAILABLE;
  return OCC_LABELS[occ] ?? occ;
}

export const LivePage: React.FC<LivePageProps> = ({
  route,
  geometries,
  status,
  statusError,
  isTabActive,
  onRefreshStatus,
}) => {
  const [targetKind, setTargetKind] = useState<"today" | "tomorrow">("today");
  const [activeForecast, setActiveForecast] = useState<LiveForecastResponse | null>(null);
  const [forecastBusy, setForecastBusy] = useState(false);
  const [forecastError, setForecastError] = useState<string | null>(null);

  const [savedForecasts, setSavedForecasts] = useState<SavedLiveForecast[]>([]);
  const [evaluation, setEvaluation] = useState<LiveEvaluationResponse | null>(null);
  const [scoreMsg, setScoreMsg] = useState<string | null>(null);
  const [scoreBusy, setScoreBusy] = useState(false);

  const [vehiclesData, setVehiclesData] = useState<LiveVehiclesResponse | null>(null);
  const [vehiclesError, setVehiclesError] = useState<string | null>(null);
  const [vehiclesBusy, setVehiclesBusy] = useState(false);

  const loadRegistryAndEval = useCallback(async () => {
    try {
      const [fcList, ev] = await Promise.all([
        api.listLiveForecasts({ route }),
        api.getLiveEvaluation(),
      ]);
      setSavedForecasts(fcList.rows);
      setEvaluation(ev);
    } catch {
      // ignore transient registry error; primary controls report specific errors
    }
  }, [route]);

  const loadVehicles = useCallback(async () => {
    if (!status?.bustime_configured) {
      setVehiclesData(null);
      setVehiclesError(null);
      return;
    }
    setVehiclesBusy(true);
    setVehiclesError(null);
    try {
      const v = await api.getLiveVehicles(route);
      setVehiclesData(v);
    } catch (err) {
      setVehiclesError(
        err instanceof Error ? err.message : "Could not load MTA Bus Time vehicles."
      );
      setVehiclesData(null);
    } finally {
      setVehiclesBusy(false);
    }
  }, [route, status?.bustime_configured]);

  useEffect(() => {
    void loadRegistryAndEval();
    setActiveForecast(null);
    setForecastError(null);
  }, [loadRegistryAndEval]);

  useEffect(() => {
    if (!isTabActive) return;
    void loadVehicles();
    if (!status?.bustime_configured) return;
    const timer = window.setInterval(() => {
      void loadVehicles();
    }, 30_000);
    return () => {
      window.clearInterval(timer);
    };
  }, [isTabActive, loadVehicles, status?.bustime_configured]);

  const targetDateValue = useMemo(() => {
    if (!status) return targetKind;
    return targetKind === "today" ? status.today_ny : status.tomorrow_ny;
  }, [status, targetKind]);

  const matchingSaved = useMemo(() => {
    return savedForecasts.find(
      (f) => f.route === route && f.target_date === targetDateValue
    ) ?? null;
  }, [savedForecasts, route, targetDateValue]);

  const displayForecast = useMemo(() => {
    if (
      activeForecast &&
      activeForecast.route === route &&
      activeForecast.target_date === targetDateValue
    ) {
      return {
        predicted_boardings: activeForecast.daily_totals.predicted_boardings,
        baseline_boardings: activeForecast.daily_totals.baseline_boardings,
        scheduled_departures: activeForecast.daily_totals.scheduled_departures,
        lags_summary: activeForecast.information_policy.lags_summary,
        status: activeForecast.status,
        published_through: activeForecast.information_policy.published_through,
        delay_days: activeForecast.information_policy.delay_days,
        hourly: activeForecast.hourly,
        issued_at_ny: activeForecast.issued_at_ny,
      };
    }
    if (matchingSaved) {
      return {
        predicted_boardings: matchingSaved.predicted_boardings,
        baseline_boardings: matchingSaved.baseline_boardings,
        scheduled_departures: matchingSaved.scheduled_departures,
        lags_summary: `${matchingSaved.lags_available_count} of 4 past weeks`,
        status: matchingSaved.status,
        published_through: matchingSaved.latest_ridership_date_used ?? NOT_AVAILABLE,
        delay_days: status?.delay_days ?? null,
        hourly: matchingSaved.hourly,
        issued_at_ny: matchingSaved.issued_at_ny,
      };
    }
    return null;
  }, [activeForecast, matchingSaved, route, targetDateValue, status?.delay_days]);

  const chartRows = useMemo(() => {
    const hrs = displayForecast?.hourly ?? [];
    return hrs.map((h) => ({
      hour: `${String(h.hour).padStart(2, "0")}:00`,
      predicted: h.pred_boardings,
      baseline: h.baseline_boardings,
      trips_running: h.trips_running,
    }));
  }, [displayForecast]);

  const handleIssueForecast = async () => {
    setForecastBusy(true);
    setForecastError(null);
    try {
      const res = await api.issueLiveForecast({ route, target_date: targetKind });
      setActiveForecast(res);
      await loadRegistryAndEval();
      onRefreshStatus();
    } catch (err) {
      setForecastError(err instanceof Error ? err.message : "Could not issue live forecast.");
    } finally {
      setForecastBusy(false);
    }
  };

  const handleScore = async () => {
    setScoreBusy(true);
    setScoreMsg(null);
    try {
      const res: LiveScoreRunResponse = await api.scoreLiveForecasts();
      if (res.scored_route_days === 0) {
        setScoreMsg(
          `Checked through ${res.published_through}. No newly published route-days are ready to score yet.`
        );
      } else {
        setScoreMsg(
          `Scored ${res.scored_route_days} route-day(s) (${res.scored_hours} route-hours) using data published through ${res.published_through}.`
        );
      }
      await loadRegistryAndEval();
      onRefreshStatus();
    } catch (err) {
      setScoreMsg(err instanceof Error ? err.message : "Could not run scoring.");
    } finally {
      setScoreBusy(false);
    }
  };

  const routeGeom = geometries?.routes?.[route];

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Live Predictions & Vehicle Monitoring (${route})`}
        subtitle="Issue hourly boarding forecasts for today and tomorrow in New York using published ridership lags and the current Manhattan GTFS feed, view current MTA Bus Time vehicles, and score forecasts once real ridership is published."
        period={
          status
            ? `Today in New York: ${status.today_ny} | Ridership published through ${status.published_through}`
            : "Live New York feeds"
        }
        source="data.ny.gov (gxb3-akrn) + current MTA GTFS + MTA Bus Time + frozen final_forecaster.joblib"
        rightSlot={
          <button
            type="button"
            onClick={onRefreshStatus}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Refresh live status
          </button>
        }
      />

      {statusError ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950">
          <strong>Live status notice:</strong> {statusError}
        </div>
      ) : null}

      {/* 1. Forecast card */}
      <section
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        data-testid="live-forecast-card"
      >
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              Live forecast for {route} ({targetDateValue})
            </h2>
            <p className="text-xs text-slate-600">
              Uses the frozen Step 5 model read-only with scheduled trips and published boardings lags
              available at issue time.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div
              className="inline-flex rounded-lg border border-slate-300 bg-slate-50 p-0.5"
              role="group"
              aria-label="Target day"
            >
              {(["today", "tomorrow"] as const).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  aria-pressed={targetKind === kind}
                  onClick={() => setTargetKind(kind)}
                  className={`rounded-md px-3 py-1 text-xs font-semibold transition ${
                    targetKind === kind
                      ? "bg-slate-900 text-white"
                      : "text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {kind === "today"
                    ? `Today (${status?.today_ny ?? "..."})`
                    : `Tomorrow (${status?.tomorrow_ny ?? "..."})`}
                </button>
              ))}
            </div>
            <button
              type="button"
              disabled={forecastBusy}
              onClick={handleIssueForecast}
              className="rounded-lg bg-blue-700 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
            >
              {forecastBusy ? "Issuing..." : "Issue forecast"}
            </button>
          </div>
        </div>

        {forecastError ? (
          <div className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">
            {forecastError}
          </div>
        ) : null}

        {displayForecast ? (
          <>
            <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Predicted daily boardings
                </div>
                <div className="mt-1 text-2xl font-bold text-emerald-700">
                  {displayForecast.predicted_boardings !== null
                    ? fmtInt(displayForecast.predicted_boardings)
                    : NOT_AVAILABLE}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  Live forecast (experimental), both directions
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Simple baseline (past weeks average)
                </div>
                <div className="mt-1 text-2xl font-bold text-slate-800">
                  {displayForecast.baseline_boardings !== null
                    ? fmtInt(displayForecast.baseline_boardings)
                    : NOT_AVAILABLE}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  Requires at least 2 of 4 past weeks
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Scheduled departures
                </div>
                <div className="mt-1 text-2xl font-bold text-slate-900">
                  {displayForecast.scheduled_departures !== null
                    ? fmtInt(displayForecast.scheduled_departures)
                    : NOT_AVAILABLE}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  From current Manhattan GTFS
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Lags used & status
                </div>
                <div className="mt-1 text-sm font-bold text-slate-900">
                  {displayForecast.lags_summary}
                </div>
                <div className="mt-1">
                  <span
                    className={`inline-block rounded px-2 py-0.5 text-[11px] font-semibold ${
                      displayForecast.status === "normal"
                        ? "bg-emerald-50 text-emerald-700"
                        : displayForecast.status === "fewer past weeks"
                        ? "bg-amber-50 text-amber-800"
                        : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {displayForecast.status}
                  </span>
                </div>
              </div>
            </div>

            {displayForecast.status === "baseline not available" ? (
              <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">
                Low confidence: fewer than 2 past weekly lags were available on or before{" "}
                {displayForecast.published_through}, so the simple baseline is not available and
                model accuracy is lower.
              </p>
            ) : null}

            <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
              <strong>Delay note:</strong> MTA hourly ridership is currently published through{" "}
              <strong>{displayForecast.published_through}</strong>
              {displayForecast.delay_days !== null
                ? ` (${displayForecast.delay_days} days behind today)`
                : ""}
              , so recent weekly lags are missing. In our historical replay with a 21-day delay,
              the frozen model had higher error than the simple average (17.6% vs 12.55% WAPE).
              Both numbers are shown side by side here and scored once actual data arrives. Live
              storm flags are not available (the storm flag is set to false), and boardings count
              people getting on a bus rather than how full it is.
            </p>
          </>
        ) : (
          <div className="mt-4 rounded-lg bg-slate-50 p-4 text-xs text-slate-600">
            No live forecast saved yet for {route} on {targetDateValue}. Click{" "}
            <strong>Issue forecast</strong> to generate and save hourly boardings predictions.
          </div>
        )}
      </section>

      {/* 2. Hourly chart */}
      {chartRows.length > 0 ? (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-base font-bold text-slate-900">
            Hourly forecast vs simple baseline ({route}, {targetDateValue})
          </h2>
          <p className="text-xs text-slate-600">
            Predicted hourly boardings and simple weekly baseline overlaid on scheduled trips running.
          </p>
          <div className="mt-3 h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={chartRows}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="hour" tick={{ fontSize: 11 }} />
                <YAxis yAxisId="left" tick={{ fontSize: 11 }} />
                <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar
                  yAxisId="right"
                  dataKey="trips_running"
                  name="Scheduled trips running"
                  fill="#cbd5e1"
                />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="predicted"
                  name="Live forecast (experimental)"
                  stroke="#059669"
                  strokeWidth={2.5}
                  dot={false}
                  connectNulls={false}
                />
                <Line
                  yAxisId="left"
                  type="monotone"
                  dataKey="baseline"
                  name="Simple baseline (past weeks)"
                  stroke="#64748b"
                  strokeDasharray="4 4"
                  strokeWidth={2}
                  dot={false}
                  connectNulls={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </section>
      ) : null}

      {/* 3. Buses now */}
      <section
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        data-testid="live-vehicles-section"
      >
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              Buses now on {route} (MTA Bus Time)
            </h2>
            <p className="text-xs text-slate-600">
              Refreshes every 30 seconds while the Live tab is open. Occupancy labels are
              MTA-reported where available and do not provide passenger counts.
            </p>
          </div>
          {status?.bustime_configured ? (
            <div className="flex items-center gap-3 text-xs text-slate-600">
              {vehiclesData ? (
                <span>Updated {vehiclesData.updated_seconds_ago} seconds ago</span>
              ) : null}
              <button
                type="button"
                disabled={vehiclesBusy}
                onClick={loadVehicles}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                {vehiclesBusy ? "Refreshing..." : "Refresh buses"}
              </button>
            </div>
          ) : null}
        </div>

        {!status?.bustime_configured ? (
          <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950">
            <div className="font-bold">MTA Bus Time is not configured</div>
            <p className="mt-1">
              Add your free key from{" "}
              <a
                href="https://register.developer.obanyc.com"
                target="_blank"
                rel="noreferrer"
                className="font-semibold underline"
              >
                register.developer.obanyc.com
              </a>{" "}
              to <code>.env</code> as <code>MTA_BUSTIME_API_KEY=...</code> (or run{" "}
              <code>$env:MTA_BUSTIME_API_KEY = &quot;your-key&quot;</code> in PowerShell) and
              restart the FastAPI backend to view current vehicles.
            </p>
          </div>
        ) : vehiclesError ? (
          <div className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">
            {vehiclesError}
          </div>
        ) : vehiclesData ? (
          <div className="mt-4 space-y-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">Buses reported now</div>
                <div className="mt-1 text-2xl font-bold text-sky-700">
                  {fmtInt(vehiclesData.vehicle_count)}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">{vehiclesData.line_ref}</div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Trips scheduled this hour
                </div>
                <div className="mt-1 text-2xl font-bold text-slate-900">
                  {vehiclesData.scheduled_trips_running !== null
                    ? fmtInt(vehiclesData.scheduled_trips_running)
                    : NOT_AVAILABLE}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  {vehiclesData.schedule_note ??
                    `New York hour ${String(vehiclesData.ny_hour).padStart(2, "0")}:00 (${vehiclesData.ny_date})`}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  MTA-reported occupancy count
                </div>
                <div className="mt-1 text-2xl font-bold text-slate-900">
                  {fmtInt(vehiclesData.vehicles.filter((v) => v.occupancy !== null).length)}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  Of {fmtInt(vehiclesData.vehicle_count)} reported buses (many omit occupancy)
                </div>
              </div>
            </div>

            <div className="h-72 overflow-hidden rounded-lg border border-slate-200">
              <MapContainer
                center={geometries?.center ?? [40.763, -73.972]}
                zoom={12}
                style={{ height: "100%", width: "100%" }}
                scrollWheelZoom={false}
              >
                <TileLayer
                  attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                {routeGeom
                  ? routeGeom.polylines.map((pl) => (
                      <Polyline
                        key={`live-line-${pl.direction_id}`}
                        positions={pl.coords}
                        pathOptions={{ color: "#2563eb", weight: 4, opacity: 0.7 }}
                      />
                    ))
                  : null}
                {vehiclesData.vehicles.map((v) => (
                  <CircleMarker
                    key={v.vehicle_id}
                    center={[v.latitude, v.longitude]}
                    radius={7}
                    pathOptions={{
                      color: "#0369a1",
                      fillColor: "#0ea5e9",
                      fillOpacity: 0.9,
                      weight: 2,
                    }}
                  >
                    <LeafletTooltip>
                      <div className="text-xs">
                        <strong>Bus {v.vehicle_id}</strong> ({v.route})
                        <br />
                        Direction: {v.direction}
                        <br />
                        MTA-reported occupancy: {formatOccupancy(v.occupancy)}
                      </div>
                    </LeafletTooltip>
                  </CircleMarker>
                ))}
              </MapContainer>
            </div>

            {vehiclesData.vehicles.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Vehicle</th>
                      <th className="py-2 pr-3 font-medium">Direction</th>
                      <th className="py-2 pr-3 font-medium">Bearing</th>
                      <th className="py-2 pr-3 font-medium">MTA-reported occupancy</th>
                      <th className="py-2 font-medium">Recorded timestamp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {vehiclesData.vehicles.map((v) => (
                      <tr key={v.vehicle_id}>
                        <td className="py-1.5 pr-3 font-mono font-semibold text-slate-900">
                          {v.vehicle_id}
                        </td>
                        <td className="py-1.5 pr-3 text-slate-700">{v.direction}</td>
                        <td className="py-1.5 pr-3 font-mono text-slate-600">
                          {v.bearing !== null ? `${fmtNum(v.bearing, 0)} deg` : NOT_AVAILABLE}
                        </td>
                        <td className="py-1.5 pr-3 text-slate-700">
                          {formatOccupancy(v.occupancy)}
                        </td>
                        <td className="py-1.5 font-mono text-[11px] text-slate-500">
                          {v.recorded_at ?? NOT_AVAILABLE}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-xs text-slate-500">
                No active vehicles reported for {route} right now.
              </p>
            )}
          </div>
        ) : (
          <p className="mt-4 text-xs text-slate-500">Loading current MTA Bus Time vehicles...</p>
        )}
      </section>

      {/* 4. Forecast registry */}
      <section
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        data-testid="live-registry-section"
      >
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              Forecast registry ({route})
            </h2>
            <p className="text-xs text-slate-600">
              Every issued forecast is saved once. Only the earliest forecast issued before the
              target date starts in New York is scored once actual ridership is published.
            </p>
          </div>
          <button
            type="button"
            disabled={scoreBusy}
            onClick={handleScore}
            className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {scoreBusy ? "Checking..." : "Check for newly published data"}
          </button>
        </div>

        {scoreMsg ? (
          <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50 p-3 text-xs text-blue-950">
            {scoreMsg}
          </div>
        ) : null}

        {savedForecasts.length > 0 ? (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3 font-medium">Issued (New York)</th>
                  <th className="py-2 pr-3 font-medium">Target date</th>
                  <th className="py-2 pr-3 font-medium text-right">Predicted</th>
                  <th className="py-2 pr-3 font-medium text-right">Baseline</th>
                  <th className="py-2 pr-3 font-medium">Status</th>
                  <th className="py-2 pr-3 font-medium text-right">Actual</th>
                  <th className="py-2 pr-3 font-medium text-right">Model abs error</th>
                  <th className="py-2 font-medium text-right">Baseline abs error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {savedForecasts.map((f) => (
                  <tr key={f.forecast_id}>
                    <td className="py-2 pr-3 font-mono text-[11px] text-slate-700">
                      {f.issued_at_ny.slice(0, 19).replace("T", " ")}
                    </td>
                    <td className="py-2 pr-3 font-mono font-semibold text-slate-900">
                      {f.target_date}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono">
                      {f.predicted_boardings !== null
                        ? fmtInt(f.predicted_boardings)
                        : NOT_AVAILABLE}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono text-slate-600">
                      {f.baseline_boardings !== null
                        ? fmtInt(f.baseline_boardings)
                        : NOT_AVAILABLE}
                    </td>
                    <td className="py-2 pr-3 text-slate-700">
                      {f.status}
                      {!f.eligible_for_official_scoring ? (
                        <span className="ml-1 text-[10px] text-slate-500">
                          (same-day issue)
                        </span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono">
                      {f.score ? fmtInt(f.score.actual_boardings) : "waiting for published data"}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono">
                      {f.score ? fmtNum(f.score.model_abs_error, 1) : NOT_AVAILABLE}
                    </td>
                    <td className="py-2 text-right font-mono">
                      {f.score && f.score.baseline_abs_error !== null
                        ? fmtNum(f.score.baseline_abs_error, 1)
                        : NOT_AVAILABLE}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-4 text-xs text-slate-500">
            No saved live forecasts for {route} yet.
          </p>
        )}
      </section>

      {/* 5. Live evaluation */}
      <section
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        data-testid="live-evaluation-section"
      >
        <h2 className="text-base font-bold text-slate-900">
          Live evaluation across scored forecasts
        </h2>
        <p className="text-xs text-slate-600">
          Retrospective hourly error (WAPE) comparing the earliest pre-target forecast against the
          simple weekly baseline once actual ridership is published.
        </p>

        {evaluation ? (
          <>
            <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">Scored route-days</div>
                <div className="mt-1 text-2xl font-bold text-slate-900">
                  {fmtInt(evaluation.scored_route_days)}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  {fmtInt(evaluation.scored_hours)} scored route-hours
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">Model WAPE</div>
                <div className="mt-1 text-2xl font-bold text-blue-700">
                  {evaluation.model_wape_pct !== null
                    ? fmtPct(evaluation.model_wape_pct, 2)
                    : NOT_AVAILABLE}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">Lower is better</div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Simple baseline WAPE
                </div>
                <div className="mt-1 text-2xl font-bold text-slate-700">
                  {evaluation.baseline_wape_pct !== null
                    ? fmtPct(evaluation.baseline_wape_pct, 2)
                    : NOT_AVAILABLE}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  {fmtInt(evaluation.baseline_scored_hours)} hours with 2+ past weeks
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Waiting for published data
                </div>
                <div className="mt-1 text-2xl font-bold text-slate-900">
                  {fmtInt(evaluation.waiting_for_published_data)}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  Eligible route-day forecasts pending scoring
                </div>
              </div>
            </div>

            {evaluation.by_route.length > 0 ? (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Route</th>
                      <th className="py-2 pr-3 font-medium text-right">Scored days</th>
                      <th className="py-2 pr-3 font-medium text-right">Actual boardings</th>
                      <th className="py-2 pr-3 font-medium text-right">Model WAPE</th>
                      <th className="py-2 font-medium text-right">Baseline WAPE</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {evaluation.by_route.map((r) => (
                      <tr key={r.route}>
                        <td className="py-1.5 pr-3 font-semibold text-slate-900">{r.route}</td>
                        <td className="py-1.5 pr-3 text-right font-mono">{r.scored_days}</td>
                        <td className="py-1.5 pr-3 text-right font-mono">
                          {fmtInt(r.actual_boardings)}
                        </td>
                        <td className="py-1.5 pr-3 text-right font-mono">
                          {r.model_wape_pct !== null ? fmtPct(r.model_wape_pct, 2) : NOT_AVAILABLE}
                        </td>
                        <td className="py-1.5 text-right font-mono">
                          {r.baseline_wape_pct !== null
                            ? fmtPct(r.baseline_wape_pct, 2)
                            : NOT_AVAILABLE}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="mt-4 text-xs text-slate-500">
                No scored route-days yet. Once a forecast issued before its target date passes the
                MTA publication delay, click Check for newly published data above.
              </p>
            )}
          </>
        ) : (
          <p className="mt-4 text-xs text-slate-500">Loading live evaluation...</p>
        )}
      </section>
    </div>
  );
};
