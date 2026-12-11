"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { LocateFixed, Maximize2 } from "lucide-react";
import type { GeoJSONFeatureCollection } from "@/types/api";

interface MapLibreViewProps {
  routeGeoJSON?: GeoJSONFeatureCollection | null;
  stopsGeoJSON?: GeoJSONFeatureCollection | null;
  alternativeGeoJSON?: GeoJSONFeatureCollection | null;
  showRoutes?: boolean;
  showStops?: boolean;
  showAlternatives?: boolean;
  heightClass?: string;
  onBoundsChange?: (bboxStr: string) => void;
}

const BENGALURU_CENTER: [number, number] = [77.5946, 12.9716];
const BENGALURU_ZOOM = 11.2;
const MAP_STYLE_URL = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json";

function collectCoords(fc: GeoJSONFeatureCollection | null | undefined, out: [number, number][]) {
  if (!fc || !Array.isArray(fc.features)) return;
  for (const f of fc.features) {
    if (!f.geometry) continue;
    const { type, coordinates } = f.geometry;
    if (type === "Point" && Array.isArray(coordinates) && coordinates.length >= 2) {
      out.push([Number(coordinates[0]), Number(coordinates[1])]);
    } else if (type === "LineString" && Array.isArray(coordinates)) {
      for (const c of coordinates as number[][]) {
        if (c.length >= 2) out.push([Number(c[0]), Number(c[1])]);
      }
    } else if (type === "MultiLineString" && Array.isArray(coordinates)) {
      for (const line of coordinates as number[][][]) {
        for (const c of line) {
          if (c.length >= 2) out.push([Number(c[0]), Number(c[1])]);
        }
      }
    }
  }
}

export function MapLibreView({
  routeGeoJSON,
  stopsGeoJSON,
  alternativeGeoJSON,
  showRoutes = true,
  showStops = true,
  showAlternatives = true,
  heightClass = "h-[520px]",
  onBoundsChange,
}: MapLibreViewProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const loadedRef = useRef(false);
  const [mapReady, setMapReady] = useState(false);
  const [mapError, setMapError] = useState<string | null>(null);

  const latestPropsRef = useRef({
    routeGeoJSON,
    stopsGeoJSON,
    alternativeGeoJSON,
    showRoutes,
    showStops,
    showAlternatives,
  });

  const syncDataAndFit = useCallback((fitFeatures: boolean) => {
    const map = mapRef.current;
    if (!map || !loadedRef.current) return;

    const {
      routeGeoJSON: rGeo,
      stopsGeoJSON: sGeo,
      alternativeGeoJSON: aGeo,
      showRoutes: sRoutes,
      showStops: sStops,
      showAlternatives: sAlts,
    } = latestPropsRef.current;

    const empty: GeoJSONFeatureCollection = { type: "FeatureCollection", features: [], metadata: {} };
    const rSrc = map.getSource("rr-routes") as maplibregl.GeoJSONSource | undefined;
    const sSrc = map.getSource("rr-stops") as maplibregl.GeoJSONSource | undefined;
    const aSrc = map.getSource("rr-alternatives") as maplibregl.GeoJSONSource | undefined;

    if (rSrc) rSrc.setData((sRoutes && rGeo ? rGeo : empty) as GeoJSON.FeatureCollection);
    if (sSrc) sSrc.setData((sStops && sGeo ? sGeo : empty) as GeoJSON.FeatureCollection);
    if (aSrc) aSrc.setData((sAlts && aGeo ? aGeo : empty) as GeoJSON.FeatureCollection);

    if (fitFeatures) {
      const pts: [number, number][] = [];
      if (sRoutes) collectCoords(rGeo, pts);
      if (sAlts) collectCoords(aGeo, pts);
      if (pts.length >= 2) {
        const bounds = new maplibregl.LngLatBounds(pts[0], pts[0]);
        for (const p of pts) bounds.extend(p);
        map.fitBounds(bounds, { padding: 52, maxZoom: 14.5, duration: 500 });
      }
    }
  }, []);

  const handleFitRoute = useCallback(() => {
    const map = mapRef.current;
    if (!map) return;
    const pts: [number, number][] = [];
    collectCoords(latestPropsRef.current.routeGeoJSON, pts);
    collectCoords(latestPropsRef.current.alternativeGeoJSON, pts);
    if (pts.length >= 2) {
      const bounds = new maplibregl.LngLatBounds(pts[0], pts[0]);
      for (const p of pts) bounds.extend(p);
      map.fitBounds(bounds, { padding: 52, maxZoom: 14.5, duration: 450 });
    }
  }, []);

  const handleResetView = useCallback(() => {
    const map = mapRef.current;
    if (!map) return;
    map.flyTo({ center: BENGALURU_CENTER, zoom: BENGALURU_ZOOM, duration: 450 });
  }, []);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    // Ensure container has measurable dimensions before initializing WebGL/MapLibre
    const rect = container.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) {
      console.warn("MapLibre container mounted with zero dimensions; waiting for layout.");
    }

    // MapLibre GL v6.20.0 resolves worker relative to import.meta.url, which breaks under
    // Next.js Turbopack chunking. Serve the exact v6.20.0 ESM worker from /maplibre-gl-worker.mjs.
    if (typeof window !== "undefined") {
      maplibregl.setWorkerUrl(`${window.location.origin}/maplibre-gl-worker.mjs`);
    }

    let map: maplibregl.Map;
    try {
      map = new maplibregl.Map({
        container,
        style: MAP_STYLE_URL,
        center: BENGALURU_CENTER,
        zoom: BENGALURU_ZOOM,
        attributionControl: { compact: true },
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to initialize MapLibre map.";
      console.error("MapLibre initialization error:", err);
      queueMicrotask(() => setMapError(msg));
      return;
    }

    map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: "metric" }), "bottom-left");

    const onError = (e: maplibregl.ErrorEvent) => {
      const msg = e?.error?.message || "MapLibre rendering error";
      console.error("MapLibre error event:", e?.error || e);
      if (msg.toLowerCase().includes("worker")) {
        setMapError(msg);
      }
    };
    map.on("error", onError);

    const onLoad = () => {
      loadedRef.current = true;
      setMapReady(true);
      setMapError(null);

      map.addSource("rr-routes", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "rr-routes-line",
        type: "line",
        source: "rr-routes",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#0f294a",
          "line-width": 4.2,
          "line-opacity": 0.92,
        },
      });

      map.addSource("rr-alternatives", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "rr-alternatives-line",
        type: "line",
        source: "rr-alternatives",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": [
            "case",
            ["==", ["get", "rank"], 1],
            "#0f294a",
            ["==", ["get", "rank"], 2],
            "#d97706",
            "#059669",
          ],
          "line-width": ["case", ["==", ["get", "rank"], 1], 4.5, 3.5],
          "line-dasharray": ["case", ["==", ["get", "rank"], 1], ["literal", [1]], ["literal", [2, 1]]],
          "line-opacity": 0.88,
        },
      });

      map.addSource("rr-stops", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      map.addLayer({
        id: "rr-stops-circle",
        type: "circle",
        source: "rr-stops",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 3.5, 14, 6],
          "circle-color": ["case", ["==", ["get", "routable"], true], "#1e3a5f", "#dc2626"],
          "circle-stroke-width": 1.3,
          "circle-stroke-color": "#ffffff",
        },
      });

      map.on("click", "rr-stops-circle", (e) => {
        const feat = e.features?.[0];
        if (!feat || feat.geometry.type !== "Point") return;
        const coords = feat.geometry.coordinates as [number, number];
        const p = feat.properties || {};
        new maplibregl.Popup({ offset: 10 })
          .setLngLat(coords)
          .setHTML(
            `<div style="font-size:12px;line-height:1.45;color:#0f172a;min-width:160px;">
              <strong style="color:#0f294a;">${p.stop_name || "Stop"}</strong><br/>
              <span style="color:#64748b;">ID:</span> <code>${p.stop_id ?? "-"}</code><br/>
              <span style="color:#64748b;">Snap:</span> ${p.snap_status || "-"}<br/>
              <span style="color:#64748b;">Routable:</span> <strong>${p.routable ? "Yes" : "No"}</strong>
            </div>`
          )
          .addTo(map);
      });

      map.on("mouseenter", "rr-stops-circle", () => {
        map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "rr-stops-circle", () => {
        map.getCanvas().style.cursor = "";
      });

      // Immediately sync any GeoJSON data that arrived before map load completed
      syncDataAndFit(true);
    };
    map.on("load", onLoad);

    const onMoveEnd = () => {
      if (!onBoundsChange) return;
      const b = map.getBounds();
      onBoundsChange(
        `${b.getWest().toFixed(5)},${b.getSouth().toFixed(5)},${b.getEast().toFixed(5)},${b.getNorth().toFixed(5)}`
      );
    };
    if (onBoundsChange) {
      map.on("moveend", onMoveEnd);
    }

    const ro = new ResizeObserver(() => {
      map.resize();
    });
    ro.observe(container);

    mapRef.current = map;
    return () => {
      ro.disconnect();
      loadedRef.current = false;
      setMapReady(false);
      map.off("error", onError);
      map.off("load", onLoad);
      if (onBoundsChange) map.off("moveend", onMoveEnd);
      map.remove();
      mapRef.current = null;
    };
  }, [onBoundsChange, syncDataAndFit]);

  useEffect(() => {
    latestPropsRef.current = {
      routeGeoJSON,
      stopsGeoJSON,
      alternativeGeoJSON,
      showRoutes,
      showStops,
      showAlternatives,
    };
    syncDataAndFit(true);
  }, [routeGeoJSON, stopsGeoJSON, alternativeGeoJSON, showRoutes, showStops, showAlternatives, syncDataAndFit]);

  const hasRouteGeometry =
    (routeGeoJSON?.features?.length ?? 0) > 0 || (alternativeGeoJSON?.features?.length ?? 0) > 0;

  return (
    <div className="relative flex w-full flex-col overflow-hidden rounded-lg border border-slate-200 bg-white shadow-2xs">
      <div className="relative w-full">
        <div ref={containerRef} className={`w-full min-h-[380px] bg-slate-100 ${heightClass}`} />

        {/* Map Top-Left Action Controls */}
        <div className="pointer-events-auto absolute left-3 top-3 z-10 flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={handleResetView}
            title="Fit to Bengaluru Network"
            className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white/95 px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-xs transition-colors hover:bg-slate-50 hover:text-[#0f294a]"
          >
            <LocateFixed className="h-3.5 w-3.5 text-[#0f294a]" />
            Bengaluru View
          </button>
          {hasRouteGeometry ? (
            <button
              type="button"
              onClick={handleFitRoute}
              title="Fit to Selected Route"
              className="inline-flex items-center gap-1.5 rounded border border-[#0f294a] bg-[#0f294a] px-2.5 py-1.5 text-xs font-medium text-white shadow-xs transition-colors hover:bg-[#173a66]"
            >
              <Maximize2 className="h-3.5 w-3.5" />
              Fit Route
            </button>
          ) : null}
        </div>

        {!mapReady && !mapError ? (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-slate-50/60 text-xs font-medium text-slate-600">
            Initializing Bengaluru vector map...
          </div>
        ) : null}

        {mapError ? (
          <div className="absolute inset-x-3 bottom-3 z-20 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 shadow-xs">
            <strong>Map Error:</strong> {mapError}
          </div>
        ) : null}
      </div>

      {/* Cartographic Legend */}
      <div className="flex flex-wrap items-center gap-4 border-t border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-600">
        <span className="inline-flex items-center gap-1.5 font-medium text-slate-700">
          <span className="h-1 w-4 rounded-full bg-[#0f294a]" /> Selected / Baseline Route
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-1 w-4 rounded-full bg-amber-600" /> Alternative #2
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-1 w-4 rounded-full bg-emerald-600" /> Alternative #3
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full border border-white bg-[#1e3a5f] ring-1 ring-slate-300" /> Routable Stop
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full border border-white bg-rose-600 ring-1 ring-slate-300" /> Non-Routable Stop
        </span>
      </div>
    </div>
  );
}
