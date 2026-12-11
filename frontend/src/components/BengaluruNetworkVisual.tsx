"use client";

import React, { useState } from "react";
import { motion, useReducedMotion } from "framer-motion";

interface HubNode {
  id: string;
  name: string;
  role: string;
  x: number;
  y: number;
  major?: boolean;
}

// Geographically grounded relative positions across Bengaluru urban corridors
const HUBS: HubNode[] = [
  { id: "yelahanka", name: "Yelahanka", role: "North Terminal", x: 300, y: 54 },
  { id: "hebbal", name: "Hebbal", role: "ORR North Junction", x: 286, y: 112, major: true },
  { id: "yeshwanthpur", name: "Yeshwanthpur", role: "NW Transit Hub", x: 206, y: 156 },
  { id: "majestic", name: "Kempegowda (Majestic)", role: "Central Interchange", x: 254, y: 214, major: true },
  { id: "shivajinagar", name: "Shivajinagar", role: "CBD Bus Station", x: 312, y: 196, major: true },
  { id: "indiranagar", name: "Indiranagar", role: "East Corridor", x: 392, y: 212 },
  { id: "whitefield", name: "Whitefield", role: "ITPL East Terminal", x: 492, y: 204, major: true },
  { id: "vijayanagar", name: "Vijayanagar", role: "West Arterial", x: 156, y: 232 },
  { id: "jayanagar", name: "Jayanagar", role: "South Hub", x: 256, y: 294 },
  { id: "banashankari", name: "Banashankari", role: "South-West TTMC", x: 214, y: 344, major: true },
  { id: "koramangala", name: "Koramangala", role: "Inner Ring Hub", x: 346, y: 286 },
  { id: "silkboard", name: "Silk Board", role: "ORR South Junction", x: 368, y: 346, major: true },
  { id: "ecity", name: "Electronic City", role: "South Tech Corridor", x: 416, y: 418, major: true },
];

const SECONDARY_LINKS: Array<[string, string]> = [
  ["yelahanka", "hebbal"],
  ["hebbal", "yeshwanthpur"],
  ["yeshwanthpur", "majestic"],
  ["majestic", "vijayanagar"],
  ["vijayanagar", "banashankari"],
  ["majestic", "jayanagar"],
  ["jayanagar", "banashankari"],
  ["shivajinagar", "indiranagar"],
  ["indiranagar", "whitefield"],
  ["koramangala", "silkboard"],
  ["hebbal", "shivajinagar"],
  ["jayanagar", "koramangala"],
];

const HUB_MAP = Object.fromEntries(HUBS.map((h) => [h.id, h])) as Record<string, HubNode>;

export function BengaluruNetworkVisual() {
  const prefersReduced = useReducedMotion();
  const [activeHub, setActiveHub] = useState<HubNode>(HUB_MAP.majestic);
  const [activeCorridor, setActiveCorridor] = useState<"baseline" | "alt1" | "alt2">("baseline");

  return (
    <div className="relative overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      {/* Top Status Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/80 px-4 py-2.5 text-xs">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-[#0f294a]" />
          <span className="font-semibold text-[#0f294a]">Bengaluru Stylized Network Topology</span>
        </div>
        <div className="flex items-center gap-1.5">
          {(
            [
              { id: "baseline", label: "Baseline Corridor", color: "bg-[#0f294a] text-white" },
              { id: "alt1", label: "Diverse Alt #1", color: "bg-amber-600 text-white" },
              { id: "alt2", label: "Diverse Alt #2", color: "bg-emerald-600 text-white" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveCorridor(tab.id)}
              className={`rounded px-2 py-1 text-[11px] font-medium transition-colors ${
                activeCorridor === tab.id
                  ? tab.color
                  : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Layered Spatial Canvas */}
      <div className="relative bg-[radial-gradient(#cbd5e1_1px,transparent_1px)] [background-size:20px_20px] px-3 py-3">
        <svg
          viewBox="0 0 560 455"
          className="h-auto w-full select-none"
          role="img"
          aria-label="Stylized Bengaluru transit corridor and alternative route visualization"
        >
          {/* Subtle 3D-inspired base plate */}
          <g opacity="0.55">
            <ellipse cx="290" cy="245" rx="235" ry="175" fill="#f8fafc" stroke="#e2e8f0" strokeWidth="1.2" />
            <ellipse cx="290" cy="245" rx="160" ry="118" fill="none" stroke="#e2e8f0" strokeDasharray="4 4" strokeWidth="1" />
          </g>

          {/* Secondary Arterial Mesh */}
          <g>
            {SECONDARY_LINKS.map(([a, b]) => {
              const ha = HUB_MAP[a];
              const hb = HUB_MAP[b];
              return (
                <line
                  key={`${a}-${b}`}
                  x1={ha.x}
                  y1={ha.y}
                  x2={hb.x}
                  y2={hb.y}
                  stroke="#cbd5e1"
                  strokeWidth="1.6"
                />
              );
            })}
          </g>

          {/* Baseline Corridor: Banashankari -> Jayanagar -> Majestic -> Shivajinagar -> Indiranagar -> Whitefield */}
          <motion.path
            d="M 214 344 L 256 294 L 254 214 L 312 196 L 392 212 L 492 204"
            fill="none"
            stroke="#0f294a"
            strokeWidth={activeCorridor === "baseline" ? 4 : 2.2}
            strokeOpacity={activeCorridor === "baseline" ? 0.95 : 0.35}
            strokeLinecap="round"
            strokeLinejoin="round"
            initial={prefersReduced ? false : { pathLength: 0.2, opacity: 0.5 }}
            animate={{ pathLength: 1, opacity: activeCorridor === "baseline" ? 0.95 : 0.35 }}
            transition={{ duration: 1.1, ease: "easeOut" }}
          />

          {/* Alternative #1: Banashankari -> Koramangala -> Indiranagar -> Whitefield */}
          <motion.path
            d="M 214 344 Q 290 322 346 286 Q 382 252 392 212 L 492 204"
            fill="none"
            stroke="#d97706"
            strokeWidth={activeCorridor === "alt1" ? 4 : 2}
            strokeDasharray="6 4"
            strokeOpacity={activeCorridor === "alt1" ? 0.95 : 0.45}
            strokeLinecap="round"
            initial={prefersReduced ? false : { pathLength: 0 }}
            animate={{ pathLength: 1, opacity: activeCorridor === "alt1" ? 0.95 : 0.45 }}
            transition={{ duration: 1.2, delay: 0.15, ease: "easeOut" }}
          />

          {/* Alternative #2: Banashankari -> Silk Board -> Electronic City */}
          <motion.path
            d="M 214 344 Q 295 362 368 346 L 416 418"
            fill="none"
            stroke="#059669"
            strokeWidth={activeCorridor === "alt2" ? 4 : 2}
            strokeDasharray="4 4"
            strokeOpacity={activeCorridor === "alt2" ? 0.95 : 0.45}
            strokeLinecap="round"
            initial={prefersReduced ? false : { pathLength: 0 }}
            animate={{ pathLength: 1, opacity: activeCorridor === "alt2" ? 0.95 : 0.45 }}
            transition={{ duration: 1.2, delay: 0.25, ease: "easeOut" }}
          />

          {/* Animated Optimization Pulse Packet along Active Corridor */}
          {!prefersReduced ? (
            <motion.circle
              r="4.5"
              fill={
                activeCorridor === "baseline"
                  ? "#0f294a"
                  : activeCorridor === "alt1"
                    ? "#d97706"
                    : "#059669"
              }
              stroke="#ffffff"
              strokeWidth="1.5"
              animate={
                activeCorridor === "baseline"
                  ? { cx: [214, 256, 254, 312, 392, 492], cy: [344, 294, 214, 196, 212, 204] }
                  : activeCorridor === "alt1"
                    ? { cx: [214, 290, 346, 392, 492], cy: [344, 322, 286, 212, 204] }
                    : { cx: [214, 295, 368, 416], cy: [344, 362, 346, 418] }
              }
              transition={{ duration: 4.5, repeat: Infinity, ease: "linear" }}
            />
          ) : null}

          {/* Turn Restriction Indicator Badge near CBD */}
          <g transform="translate(278, 232)">
            <rect x="-10" y="-10" width="20" height="20" rx="5" fill="#ffffff" stroke="#cbd5e1" strokeWidth="1" />
            <text x="0" y="3.5" textAnchor="middle" fill="#0f294a" fontSize="10" fontWeight="700">
              ↺
            </text>
          </g>

          {/* Hub Nodes */}
          {HUBS.map((hub) => {
            const isSelected = activeHub.id === hub.id;
            return (
              <g
                key={hub.id}
                className="cursor-pointer"
                onMouseEnter={() => setActiveHub(hub)}
                onClick={() => setActiveHub(hub)}
              >
                {isSelected ? (
                  <circle cx={hub.x} cy={hub.y} r="13" fill="#0f294a" fillOpacity="0.1" />
                ) : null}
                <circle
                  cx={hub.x}
                  cy={hub.y}
                  r={hub.major ? 6 : 4.5}
                  fill={isSelected ? "#0f294a" : "#ffffff"}
                  stroke="#0f294a"
                  strokeWidth={hub.major ? 2.4 : 1.8}
                />
                <text
                  x={hub.x + (hub.id === "majestic" || hub.x > 380 ? -10 : 10)}
                  y={hub.y + (hub.id === "majestic" ? -8 : 3.5)}
                  textAnchor={hub.id === "majestic" || hub.x > 380 ? "end" : "start"}
                  fill={isSelected ? "#0f294a" : "#334155"}
                  fontSize={hub.major ? "11" : "10"}
                  fontWeight={isSelected || hub.major ? "700" : "500"}
                >
                  {hub.id === "majestic" ? "Majestic" : hub.name}
                </text>
              </g>
            );
          })}
        </svg>

        {/* Interactive Floating Node Inspector */}
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white/95 px-3.5 py-2 text-xs">
          <div>
            <span className="font-semibold text-[#0f294a]">{activeHub.name}</span>
            <span className="mx-2 text-slate-300">|</span>
            <span className="text-slate-600">{activeHub.role}</span>
          </div>
          <span className="text-[11px] text-slate-500">
            Conceptual decision-support view · Hover or click hubs
          </span>
        </div>
      </div>
    </div>
  );
}

