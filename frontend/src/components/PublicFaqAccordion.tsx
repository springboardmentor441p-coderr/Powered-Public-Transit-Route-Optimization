"use client";

import React, { useState } from "react";
import { ChevronDown } from "lucide-react";

const FAQ_ITEMS = [
  {
    q: "What is RouteRanker?",
    a: "RouteRanker is an AI-powered public transit network evaluation and route optimization platform designed for transportation planners and network analysts. It integrates GTFS transit schedules with a directed OpenStreetMap road graph to analyze connectivity, reconstruct routes under turn restrictions, and compare optimization scenarios.",
  },
  {
    q: "Who is RouteRanker designed for?",
    a: "It is built for transit planners, transportation network engineers, GIS analysts, and technical reviewers evaluating bus network structure and corridor alternatives.",
  },
  {
    q: "Does RouteRanker support passenger navigation?",
    a: "No. RouteRanker is a network planning and decision-support platform, not a consumer trip planner or real-time passenger navigation application.",
  },
  {
    q: "What data sources does it use?",
    a: "The current implementation uses Bengaluru Metropolitan Transport Corporation (BMTC) GTFS schedule feeds and a directed OpenStreetMap physical road extract for Bengaluru (1,521,822 nodes and 3,152,206 directed edges, including 443 OSM turn-restriction relations).",
  },
  {
    q: "How does route optimization work?",
    a: "RouteRanker snaps origin and destination stops to bus-accessible road edges, runs edge-aware turn-restricted Dijkstra and Yen's K-shortest path search, filters out loops and excessive detours, and selects corridor-diverse alternatives using a Jaccard edge-overlap threshold.",
  },
  {
    q: "What are alternative route candidates?",
    a: "Alternative candidates are distinct physical road corridors between an origin-destination pair (or route terminals) that satisfy road directionality, bus-access rules, and supported turn restrictions while maintaining controlled detour ratios and low edge overlap with the baseline path.",
  },
  {
    q: "Does the system use real passenger-demand data?",
    a: "No. Automated Fare Collection (AFC), ridership counts, and origin-destination passenger demand matrices are not present in the current dataset. Evaluations measure structural topology, scheduled service supply, and geometric properties.",
  },
  {
    q: "Are reconstructed routes operationally validated?",
    a: "No. All baseline metrics, reconstructed patterns, and scenario comparisons carry explicit NOT_OPERATIONALLY_VALIDATED status because field dispatch logs, AVL telemetry, and ridership demand feeds are not included.",
  },
  {
    q: "Can RouteRanker support other cities?",
    a: "The pipeline architecture is modular, but the current datasets, urban boundary configuration (50 km Bengaluru filter), and precomputed artifacts are scoped to Bengaluru/BMTC. Onboarding other cities requires supplying their GTFS and OSM feeds and re-running the ingestion pipeline.",
  },
  {
    q: "How can someone access the platform?",
    a: "Use the Launch Application button in the header or Hero section to open the internal RouteRanker workspace at /app/dashboard, where you can explore the Bengaluru map, inspect routes, run O-D optimizations, and compare scenarios.",
  },
];

export function PublicFaqAccordion() {
  const [openIndex, setOpenIndex] = useState<number | null>(0);

  return (
    <div className="divide-y divide-slate-200 rounded-2xl border border-slate-200 bg-white">
      {FAQ_ITEMS.map((item, idx) => {
        const isOpen = openIndex === idx;
        return (
          <div key={item.q} className="px-5 py-4 sm:px-6">
            <button
              type="button"
              onClick={() => setOpenIndex(isOpen ? null : idx)}
              aria-expanded={isOpen}
              className="flex w-full items-center justify-between gap-4 text-left"
            >
              <span className="text-sm font-semibold text-[#0f172a] sm:text-base">{item.q}</span>
              <ChevronDown
                className={`h-4 w-4 shrink-0 text-slate-500 transition-transform ${
                  isOpen ? "rotate-180 text-[#0f294a]" : ""
                }`}
              />
            </button>
            {isOpen ? (
              <p className="mt-2.5 pr-6 text-sm leading-relaxed text-slate-600">{item.a}</p>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

