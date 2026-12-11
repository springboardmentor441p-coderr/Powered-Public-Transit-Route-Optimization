"use client";

import React, { useState } from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";

const PREVIEWS = [
  {
    id: "dashboard",
    label: "Executive Dashboard",
    route: "/app/dashboard",
    image: "/previews/dashboard.png",
    summary:
      "Baseline Bengaluru KPIs, topological completeness breakdown, and 7,263-pattern quality-control distribution.",
  },
  {
    id: "explorer",
    label: "Bengaluru Network Explorer",
    route: "/app/explorer",
    image: "/previews/explorer.png",
    summary:
      "Interactive MapLibre GL JS cartography displaying urban bus stops, routability status, and navy route geometries.",
  },
  {
    id: "routes",
    label: "Route Analysis",
    route: "/app/routes",
    image: "/previews/routes.png",
    summary:
      "Pattern-level inspection of reconstructed distances, geometry quality classifications, and turn-restriction impacts.",
  },
  {
    id: "optimization",
    label: "Optimization Studio",
    route: "/app/optimization",
    image: "/previews/optimization.png",
    summary:
      "Asynchronous O-D optimization generating Yen K-shortest and Jaccard-diverse corridor alternatives.",
  },
  {
    id: "scenarios",
    label: "Scenario Comparison",
    route: "/app/scenarios",
    image: "/previews/scenarios.png",
    summary:
      "Create, evaluate, and compare persisted candidate network scenarios against the audited baseline.",
  },
] as const;

export function PublicPlatformPreview() {
  const [activeId, setActiveId] = useState<(typeof PREVIEWS)[number]["id"]>("explorer");
  const current = PREVIEWS.find((p) => p.id === activeId) || PREVIEWS[0];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        {PREVIEWS.map((item) => {
          const active = item.id === activeId;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveId(item.id)}
              className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                active
                  ? "bg-[#0f294a] text-white shadow-2xs"
                  : "border border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50"
              }`}
            >
              {item.label}
            </button>
          );
        })}
      </div>

      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-3">
          <div>
            <p className="text-sm font-bold text-[#0f172a]">{current.label}</p>
            <p className="text-xs text-slate-600">{current.summary}</p>
          </div>
          <Link
            href={current.route}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#0f294a] bg-white px-3 py-1.5 text-xs font-semibold text-[#0f294a] transition-colors hover:bg-[#0f294a] hover:text-white"
          >
            Open Module
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        <div className="bg-slate-100 p-2 sm:p-4">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={current.image}
            alt={`RouteRanker ${current.label} application preview`}
            className="w-full rounded-lg border border-slate-200 bg-white object-cover shadow-2xs"
          />
        </div>
      </div>
    </div>
  );
}

