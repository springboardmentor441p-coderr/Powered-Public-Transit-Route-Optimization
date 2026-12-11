"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Bus,
  Compass,
  FileBarChart2,
  GitBranch,
  Layers,
  LayoutDashboard,
  Menu,
  Route,
  Users,
  X,
} from "lucide-react";
import { apiClient } from "@/lib/api";
import type { HealthResponse } from "@/types/api";

const NAV_ITEMS = [
  { href: "/app/dashboard", label: "Executive Dashboard", icon: LayoutDashboard },
  { href: "/app/explorer", label: "Network Explorer", icon: Compass },
  { href: "/app/routes", label: "Route Analysis", icon: Route },
  { href: "/app/optimization", label: "Optimization Studio", icon: GitBranch },
  { href: "/app/traffic", label: "Traffic Intelligence", icon: Activity },
  { href: "/app/demand", label: "Passenger Demand", icon: Users },
  { href: "/app/vehicles", label: "Live Bus Tracking", icon: Bus },
  { href: "/app/scenarios", label: "Scenarios", icon: Layers },
  { href: "/app/reports", label: "Reports", icon: FileBarChart2 },
];

const SECTION_GUIDANCE: Record<string, string> = {
  "/app/dashboard":
    "Network-wide baseline overview: inspect active BMTC routes, served urban stops, scheduled vehicle-km, and route-quality readiness.",
  "/app/explorer":
    "Interactive spatial workspace: filter stops and corridors, select a route to inspect its physical road path, and open detailed pattern analysis.",
  "/app/routes":
    "Route & pattern inspector: select any route ID and direction to examine stop sequences, turn-restriction compliance, and reconstructed road geometry.",
  "/app/optimization":
    "Corridor alternative studio: enter origin and destination stop IDs to generate restriction-aware detours and compare distance, risk, and Pareto trade-offs.",
  "/app/traffic":
    "Road traffic intelligence: monitor live flow-provider connectivity, matched road segments, and horizon speed forecasts when a traffic feed is active.",
  "/app/demand":
    "Passenger demand forecasting: query route-level or stop-level boarding, alighting, and load forecasts when historical ridership data is available.",
  "/app/vehicles":
    "Fleet telemetry & arrival predictions: track active buses on the road network and inspect stop-level ETA estimates when an AVL feed is connected.",
  "/app/scenarios":
    "Scenario planning workspace: create corridor or network-wide route changes, validate hard constraints, and compare coverage and VKT against the baseline.",
  "/app/reports":
    "Network quality & compliance reports: review route validation gates, turn-restriction summaries, and export structured CSV reports for planning review.",
};

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState(false);

  useEffect(() => {
    const ac = new AbortController();
    apiClient
      .getHealth(ac.signal)
      .then((res) => {
        setHealth(res);
        setHealthError(false);
      })
      .catch(() => {
        if (!ac.signal.aborted) setHealthError(true);
      });
    return () => ac.abort();
  }, []);

  const currentNav = NAV_ITEMS.find((n) => n.href === pathname) || NAV_ITEMS[0];

  const navContent = (
    <div className="flex h-full flex-col bg-[#0f294a] text-slate-100">
      <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
        <div>
          <p className="text-base font-bold tracking-tight text-white">RouteRanker</p>
          <p className="text-[11px] text-slate-300">Bengaluru Transit Intelligence</p>
        </div>
        <button
          type="button"
          className="rounded p-1 text-slate-300 hover:bg-white/10 lg:hidden"
          onClick={() => setMobileOpen(false)}
          aria-label="Close menu"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <nav className="flex-1 space-y-1 px-3 py-4">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={() => setMobileOpen(false)}
              className={`flex items-center gap-3 rounded-md px-3 py-2.5 text-sm font-medium transition-colors ${
                active
                  ? "bg-white text-[#0f294a] shadow-xs"
                  : "text-slate-200 hover:bg-white/10 hover:text-white"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-white/10 p-4 text-[11px] text-slate-300">
        <p className="font-semibold text-white">Planning Scope</p>
        <p className="mt-0.5 text-slate-200">Schedule &amp; Network Analysis</p>
        <p className="mt-1 text-slate-400">
          Topological and turn-restriction evaluation only; live operations require active field feeds.
        </p>
        <Link
          href="/"
          className="mt-3 inline-block text-xs font-medium text-sky-300 hover:text-white hover:underline"
        >
          ← Public Product Site
        </Link>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#f8fafc] text-slate-900">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 lg:block">{navContent}</aside>

      {/* Mobile Drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="w-64 shrink-0">{navContent}</div>
          <div className="flex-1 bg-slate-900/40" onClick={() => setMobileOpen(false)} />
        </div>
      ) : null}

      {/* Main Workspace */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              className="rounded border border-slate-200 p-1.5 text-slate-700 hover:bg-slate-50 lg:hidden"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div>
              <h1 className="text-base font-semibold text-[#0f294a] sm:text-lg">{currentNav.label}</h1>
              <p className="text-xs text-slate-500">BMTC GTFS + Directed OSM Physical Road Network</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
                healthError
                  ? "border-rose-200 bg-rose-50 text-rose-800"
                  : health?.dataset_ready
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-slate-200 bg-slate-100 text-slate-700"
              }`}
            >
              <Activity className="h-3.5 w-3.5" />
              <span>
                {healthError
                  ? "Service Offline"
                  : health
                  ? `${health.status === "ok" ? "System Online" : "Service Degraded"} · ${
                      health.road_graph_ready ? "Routing Network Ready" : "On-Demand Routing"
                    }`
                  : "Connecting..."}
              </span>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6">
          {SECTION_GUIDANCE[pathname] ? (
            <div className="mb-4 rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-600">
              {SECTION_GUIDANCE[pathname]}
            </div>
          ) : null}
          {children}
        </main>
      </div>
    </div>
  );
}

