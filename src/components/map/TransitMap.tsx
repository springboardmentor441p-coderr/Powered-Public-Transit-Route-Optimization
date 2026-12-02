
import React, { useEffect, useRef } from 'react';
import {
  MapContainer,
  TileLayer,
  Polyline,
  CircleMarker,
  Marker,
  Popup,
  useMap,
} from 'react-leaflet';
import L from 'leaflet';

// CARTO API key from .env.local
const CARTO_API_KEY = import.meta.env.VITE_CARTO_API_KEY;

if (!CARTO_API_KEY) {
  console.warn(
    'CARTO API key is missing. Add VITE_CARTO_API_KEY to your .env.local file.'
  );
}

export interface MapRouteLine {
  id: string;
  route_short_name: string;
  route_long_name?: string;
  geometry: [number, number][];
  color?: string;
  scheduled_trips_weekday?: number;
  shared_stop_pct?: number;
}

export interface MapStopPoint {
  stop_id: string;
  stop_name: string;
  lat: number;
  lon: number;
  route_count?: number;
}

export interface MapLiveVehicle {
  vehicleId: string;
  vehicleLabel?: string | null;
  routeId?: string | null;
  scopedRouteId?: string | null;
  routeShortName?: string | null;
  tripId?: string | null;
  tripHeadsign?: string | null;
  latitude: number;
  longitude: number;
  bearing?: number | null;
  speedKmh?: number | null;
  currentStatus?: string | null;
  stopName?: string | null;
  freshness: 'Fresh' | 'Delayed' | 'Stale' | 'Unavailable';
  timestamp?: string | null;
  matchedStaticTrip?: boolean;
}

function getFreshnessColor(
  freshness: MapLiveVehicle['freshness']
): string {
  if (freshness === 'Fresh') return '#10B981';
  if (freshness === 'Delayed') return '#F59E0B';
  return '#FB7185';
}

function createVehicleIcon(
  vehicle: MapLiveVehicle,
  isSelected: boolean
): L.DivIcon {
  const color = getFreshnessColor(vehicle.freshness);
  const size = isSelected ? 22 : 16;
  const rotation =
    typeof vehicle.bearing === 'number' ? vehicle.bearing : 0;
  const hasBearing = typeof vehicle.bearing === 'number';
  const ring = isSelected
    ? '2px solid #FFFFFF'
    : '1.5px solid #0B1220';

  const html = hasBearing
    ? `<div style="width:${size}px;height:${size}px;display:flex;align-items:center;justify-content:center;transform:rotate(${rotation}deg);">
         <svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none">
           <path d="M12 2L20 20L12 16L4 20L12 2Z" fill="${color}" stroke="${isSelected ? '#FFFFFF' : '#0B1220'}" stroke-width="2" />
         </svg>
       </div>`
    : `<div style="width:${size - 4}px;height:${size - 4}px;border-radius:9999px;background:${color};border:${ring};"></div>`;

  return L.divIcon({
    html,
    className: 'routeranker-vehicle-marker',
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
}

function FitMapBounds({
  routes,
  vehicles,
  selectedRouteId,
}: {
  routes: MapRouteLine[];
  vehicles: MapLiveVehicle[];
  selectedRouteId?: string | null;
}) {
  const map = useMap();
  const lastFitKeyRef = useRef<string>('');

  useEffect(() => {
    const key = `${selectedRouteId || 'ALL'}:${
      routes.length > 0 ? routes[0]?.id : 'NOROUTES'
    }`;

    if (lastFitKeyRef.current === key) return;

    const target = selectedRouteId
      ? routes.filter((r) => r.id === selectedRouteId)
      : routes.slice(0, 25);

    const pts: [number, number][] = [];

    for (const r of target) {
      for (const p of r.geometry || []) {
        if (Array.isArray(p) && p.length === 2) {
          pts.push([p[0], p[1]]);
        }
      }
    }

    if (pts.length < 2 && vehicles.length > 0) {
      for (const v of vehicles.slice(0, 50)) {
        pts.push([v.latitude, v.longitude]);
      }
    }

    if (pts.length >= 2) {
      const bounds = L.latLngBounds(pts);
      map.fitBounds(bounds, {
        padding: [28, 28],
        maxZoom: 15,
      });
      lastFitKeyRef.current = key;
    }
  }, [map, routes, vehicles, selectedRouteId]);

  return null;
}

export function TransitMap({
  routes,
  stops = [],
  vehicles = [],
  alertRouteIds = [],
  selectedRouteId,
  selectedVehicleId,
  compareRouteIds = [],
  onSelectRoute,
  onSelectVehicle,
  showRoutes = true,
  height = 420,
}: {
  routes: MapRouteLine[];
  stops?: MapStopPoint[];
  vehicles?: MapLiveVehicle[];
  alertRouteIds?: string[];
  selectedRouteId?: string | null;
  selectedVehicleId?: string | null;
  compareRouteIds?: string[];
  onSelectRoute?: (routeId: string) => void;
  onSelectVehicle?: (vehicleId: string) => void;
  showRoutes?: boolean;
  height?: number;
}) {
  const compareSet = new Set(compareRouteIds);
  const alertSet = new Set(alertRouteIds);

  return (
    <div
      className="w-full rounded-xl overflow-hidden border border-slate-400/15 bg-[#0B1220]"
      style={{ height }}
    >
      <MapContainer
        center={[40.768, -73.981]}
        zoom={12}
        className="w-full h-full"
        scrollWheelZoom={true}
      >
        {/* CARTO Dark Matter map with API key */}
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>'
          url={`https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png?key=${encodeURIComponent(CARTO_API_KEY || '')}`}
          subdomains="abcd"
          maxZoom={20}
          minZoom={0}
        />

        <FitMapBounds
          routes={routes}
          vehicles={vehicles}
          selectedRouteId={selectedRouteId}
        />

        {/* Route paths */}
        {showRoutes &&
          routes.map((route, idx) => {
            if (!route.geometry || route.geometry.length < 2) {
              return null;
            }

            const isSelected = route.id === selectedRouteId;
            const isCompared = compareSet.has(route.id);
            const hasAlert = alertSet.has(route.id);

            const palette = [
              '#14B8A6',
              '#38BDF8',
              '#F59E0B',
              '#A78BFA',
              '#FB7185',
            ];

            const lineColor = isSelected
              ? '#14B8A6'
              : hasAlert
              ? '#F59E0B'
              : isCompared
              ? palette[idx % palette.length]
              : selectedRouteId
              ? '#334155'
              : '#38BDF8';

            const weight =
              isSelected || isCompared || hasAlert
                ? isSelected
                  ? 5
                  : 3.5
                : selectedRouteId
                ? 2
                : 2.5;

            const opacity =
              isSelected || isCompared || hasAlert
                ? 0.92
                : selectedRouteId
                ? 0.35
                : 0.6;

            return (
              <Polyline
                key={route.id}
                positions={route.geometry}
                pathOptions={{
                  color: lineColor,
                  weight,
                  opacity,
                }}
                eventHandlers={{
                  click: () => onSelectRoute?.(route.id),
                }}
              >
                <Popup>
                  <div className="text-xs space-y-1">
                    <div className="font-semibold text-teal-400">
                      {route.route_short_name}
                    </div>

                    {route.route_long_name && (
                      <div className="text-slate-300">
                        {route.route_long_name}
                      </div>
                    )}

                    {hasAlert && (
                      <div className="text-amber-300 font-medium">
                        Active MTA Service Alert
                      </div>
                    )}

                    {route.scheduled_trips_weekday !== undefined && (
                      <div className="font-mono text-slate-400">
                        {route.scheduled_trips_weekday} weekday trips ·{' '}
                        {route.shared_stop_pct ?? 0}% shared stops
                      </div>
                    )}
                  </div>
                </Popup>
              </Polyline>
            );
          })}

        {/* Transit stops */}
        {stops.map((stop) => (
          <CircleMarker
            key={stop.stop_id}
            center={[stop.lat, stop.lon]}
            radius={
              stop.route_count && stop.route_count > 1 ? 4.5 : 3
            }
            pathOptions={{
              color:
                stop.route_count && stop.route_count > 1
                  ? '#F59E0B'
                  : '#38BDF8',
              fillColor:
                stop.route_count && stop.route_count > 1
                  ? '#F59E0B'
                  : '#38BDF8',
              fillOpacity: 0.85,
              weight: 1,
            }}
          >
            <Popup>
              <div className="text-xs space-y-0.5">
                <div className="font-semibold text-slate-100">
                  {stop.stop_name}
                </div>

                <div className="font-mono text-slate-400">
                  Stop ID: {stop.stop_id}
                </div>

                {stop.route_count !== undefined && (
                  <div className="text-teal-400">
                    Serves {stop.route_count} route(s)
                  </div>
                )}
              </div>
            </Popup>
          </CircleMarker>
        ))}

        {/* Live vehicles */}
        {vehicles.map((v) => {
          const isSelected = v.vehicleId === selectedVehicleId;

          return (
            <Marker
              key={v.vehicleId}
              position={[v.latitude, v.longitude]}
              icon={createVehicleIcon(v, isSelected)}
              eventHandlers={{
                click: () => onSelectVehicle?.(v.vehicleId),
              }}
            >
              <Popup>
                <div className="text-xs space-y-1 min-w-[180px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-bold text-emerald-400">
                      {v.routeShortName || v.routeId || 'Bus'} · #
                      {v.vehicleId}
                    </span>

                    <span className="font-mono text-[11px] text-slate-400">
                      {v.freshness}
                    </span>
                  </div>

                  {v.tripHeadsign && (
                    <div className="text-slate-200">
                      {v.tripHeadsign}
                    </div>
                  )}

                  {v.stopName && (
                    <div className="text-slate-300">
                      {v.currentStatus
                        ? `${v.currentStatus.replace(/_/g, ' ')}: `
                        : 'Near '}
                      {v.stopName}
                    </div>
                  )}

                  <div className="font-mono text-[11px] text-slate-400">
                    {v.speedKmh !== null && v.speedKmh !== undefined
                      ? `${v.speedKmh} km/h`
                      : 'Speed N/A'}

                    {v.bearing !== null && v.bearing !== undefined
                      ? ` · ${Math.round(v.bearing)}°`
                      : ''}
                  </div>

                  {v.timestamp && (
                    <div className="font-mono text-[10px] text-slate-500">
                      {v.timestamp.slice(11, 19)} UTC
                    </div>
                  )}
                </div>
              </Popup>
            </Marker>
          );
        })}
      </MapContainer>
    </div>
  );
}
