import React from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Compass,
  Database,
  GitBranch,
  Layers,
  MapPin,
  Network,
  Route,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react";
import { PublicHeader } from "@/components/PublicHeader";
import { BengaluruNetworkVisual } from "@/components/BengaluruNetworkVisual";
import { PublicPlatformPreview } from "@/components/PublicPlatformPreview";
import { PublicFaqAccordion } from "@/components/PublicFaqAccordion";

const PROBLEM_ITEMS = [
  {
    num: "01",
    title: "Fragmented transit and road-network information",
    body: "Transit schedule feeds and physical street networks live in separate data models with no shared topological alignment.",
  },
  {
    num: "02",
    title: "Difficulty understanding physical road connectivity",
    body: "Disconnected street islands, service roads, and unverified stop locations obscure whether scheduled stops are truly routable.",
  },
  {
    num: "03",
    title: "Road direction and turn restrictions",
    body: "One-way streets, bus-access limits, and intersection turn bans make naive shortest-path reconstruction inaccurate.",
  },
  {
    num: "04",
    title: "Limited visibility into alternative corridors",
    body: "Planners lack systematic tools to generate corridor-distinct route alternatives without manual GIS trial and error.",
  },
  {
    num: "05",
    title: "Difficulty comparing network scenarios",
    body: "Without reproducible baseline KPIs and delta reporting, evaluating route changes across a city-scale network is slow and error-prone.",
  },
];

const FEATURES = [
  {
    title: "Transit Network Analysis",
    description:
      "Ingest GTFS feeds, apply strict urban boundary filtering, and extract ordered stop patterns with daily trip frequencies.",
    tag: "4,364 Active Routes",
    icon: Compass,
  },
  {
    title: "Geospatial Road Network Modeling",
    description:
      "Construct a directed physical road graph with explicit bus-access classification and strongly connected component auditing.",
    tag: "1.52M Nodes · 3.15M Edges",
    icon: Network,
  },
  {
    title: "Stop Snapping and Terminal Access",
    description:
      "Snap urban bus stops onto bus-accessible road edges and validate terminal access to flag unreachable endpoints.",
    tag: "9,669 Urban Stops",
    icon: MapPin,
  },
  {
    title: "Turn-Restriction-Aware Routing",
    description:
      "Enforce edge-aware routing state across supported via-node and graph-validated via-way intersection restrictions.",
    tag: "415 Active Restrictions",
    icon: ShieldAlert,
  },
  {
    title: "Diverse Alternative Route Generation",
    description:
      "Combine Yen's K-shortest paths, loop/detour filtering, and Jaccard edge-overlap thresholds for distinct corridors.",
    tag: "Yen + Jaccard Diversity",
    icon: GitBranch,
  },
  {
    title: "Network Quality Assessment",
    description:
      "Classify every reconstructed pattern into explicit quality gates and quality reviews before evaluation.",
    tag: "7,263 VALID Patterns",
    icon: ShieldCheck,
  },
  {
    title: "Network Performance Evaluation",
    description:
      "Measure scheduled vehicle-km/day, stop and route coverage, corridor redundancy, and CPKM operating cost proxies.",
    tag: "Reproducible KPIs",
    icon: BarChart3,
  },
  {
    title: "Scenario-Based Optimization",
    description:
      "Create candidate network scenarios, persist modifications, re-evaluate metrics, and inspect baseline deltas.",
    tag: "Scenario Deltas",
    icon: Layers,
  },
];

const BENEFITS = [
  "Centralized network analysis combining GTFS schedules and directed OSM road geometry.",
  "Better visibility into physical road connectivity, stop snapping confidence, and terminal access.",
  "Transparent alternative route comparisons with explicit detour ratios and edge-overlap metrics.",
  "Explicit treatment of supported via-node and via-way turn restrictions.",
  "Reproducible evaluation metrics with clearly documented denominators and calculation methods.",
  "Scenario-based decision support comparing candidate changes against an audited baseline.",
  "Clear identification of incomplete, held, or operationally unvalidated data.",
];

const WORKFLOW_STAGES = [
  {
    stage: "Step 1",
    title: "Data Ingestion",
    detail: "GTFS, OpenStreetMap and available BMTC operational datasets.",
    icon: Database,
  },
  {
    stage: "Step 2",
    title: "Network Construction",
    detail: "Transit patterns, directed physical road graph, stop snapping and terminal access.",
    icon: Network,
  },
  {
    stage: "Step 3",
    title: "Analysis and Optimization",
    detail: "Restriction-aware routing, diverse alternatives and network evaluation.",
    icon: SlidersHorizontal,
  },
  {
    stage: "Step 4",
    title: "Scenario Evaluation",
    detail: "Compare alternatives, inspect metrics and evaluate network scenarios.",
    icon: BarChart3,
  },
];

export default function PublicHomePage() {
  return (
    <div className="min-h-screen bg-white text-[#0f172a]">
      {/* SECTION 1 — HEADER */}
      <PublicHeader />

      <main>
        {/* SECTION 2 — HERO */}
        <section id="home" className="border-b border-slate-200/80 bg-[#f8fafc]">
          <div className="mx-auto max-w-7xl px-4 py-14 sm:px-6 sm:py-20 lg:px-8">
            <div className="grid grid-cols-1 items-center gap-12 lg:grid-cols-12">
              <div className="space-y-6 lg:col-span-6">
                <div className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3.5 py-1 text-xs font-semibold text-[#0f294a] shadow-2xs">
                  <Activity className="h-3.5 w-3.5" />
                  AI-Powered Public Transit Network Optimization
                </div>

                <h1 className="font-[family-name:var(--font-jakarta)] text-3xl font-bold tracking-tight text-[#0f172a] sm:text-4xl lg:text-[46px] lg:leading-[1.12]">
                  Transforming the Way Cities Understand and Optimize Transit Networks.
                </h1>

                <p className="max-w-xl text-base leading-relaxed text-slate-600">
                  RouteRanker brings public transit data, geospatial road networks and intelligent
                  route optimization together in one platform—helping transportation planners
                  analyze connectivity, explore alternative routes and evaluate network scenarios.
                </p>

                <div className="flex flex-wrap items-center gap-3.5 pt-2">
                  <Link
                    href="/app/dashboard"
                    className="inline-flex items-center gap-2 rounded-lg bg-[#0f294a] px-6 py-3 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#173a66]"
                  >
                    Explore the Platform
                    <ArrowRight className="h-4 w-4" />
                  </Link>
                  <a
                    href="#how-it-works"
                    className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-6 py-3 text-sm font-semibold text-[#0f294a] transition-colors hover:border-[#0f294a] hover:bg-slate-50"
                  >
                    Discover How It Works
                  </a>
                </div>

                <div className="grid grid-cols-3 gap-4 border-t border-slate-200 pt-6 text-xs">
                  <div>
                    <p className="font-bold text-[#0f294a]">Bengaluru Study</p>
                    <p className="mt-0.5 text-slate-500">4,364 BMTC routes modeled</p>
                  </div>
                  <div>
                    <p className="font-bold text-[#0f294a]">Directed Road Graph</p>
                    <p className="mt-0.5 text-slate-500">3.15M physical road edges</p>
                  </div>
                  <div>
                    <p className="font-bold text-[#0f294a]">Decision Support</p>
                    <p className="mt-0.5 text-slate-500">For planners &amp; analysts</p>
                  </div>
                </div>
              </div>

              <div className="lg:col-span-6">
                <BengaluruNetworkVisual />
              </div>
            </div>
          </div>
        </section>

        {/* SECTION 3 — THE PROBLEM */}
        <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="grid grid-cols-1 gap-10 lg:grid-cols-12">
            <div className="lg:col-span-4">
              <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">
                The Problem
              </p>
              <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
                Urban Transit Networks Are Complex. Understanding Them Shouldn&apos;t Be.
              </h2>
              <p className="mt-3 text-sm leading-relaxed text-slate-600">
                Planning agencies often work with disconnected schedule files and road maps,
                making it difficult to verify street-level feasibility or compare corridor options.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:col-span-8">
              {PROBLEM_ITEMS.map((item) => (
                <div
                  key={item.num}
                  className="rounded-xl border border-slate-200 bg-slate-50/60 p-5 transition-colors hover:border-slate-300 hover:bg-white"
                >
                  <span className="text-xs font-bold text-[#0f294a]">{item.num}</span>
                  <h3 className="mt-2 text-sm font-bold text-[#0f172a]">{item.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{item.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* SECTION 4 — THE SOLUTION */}
        <section className="border-y border-slate-200 bg-[#f8fafc]">
          <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
            <div className="mx-auto max-w-2xl text-center">
              <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">
                The Solution
              </p>
              <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
                A Unified Approach to Transit Network Intelligence.
              </h2>
              <p className="mt-3 text-sm leading-relaxed text-slate-600 sm:text-base">
                RouteRanker unifies GTFS transit schedules, OpenStreetMap road networks, geospatial
                processing, restriction-aware routing, alternative path generation, network
                evaluation, and scenario optimization inside one coherent architecture.
              </p>
            </div>

            {/* Architecture-Inspired Unified Pipeline Visual */}
            <div className="mt-10 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
              <div className="grid grid-cols-1 items-stretch gap-4 md:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-[#0f294a]">
                    01 · Data &amp; Geospatial Foundation
                  </p>
                  <h3 className="mt-2 text-base font-bold text-[#0f172a]">
                    GTFS + OSM Road Graph
                  </h3>
                  <p className="mt-2 text-xs leading-relaxed text-slate-600">
                    Aligns BMTC transit patterns and urban stops with a directed, bus-accessible
                    physical road network and terminal access rules.
                  </p>
                </div>

                <div className="rounded-xl border border-[#0f294a]/25 bg-[#0f294a]/[0.03] p-5">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-[#0f294a]">
                    02 · Core Routing Intelligence
                  </p>
                  <h3 className="mt-2 text-base font-bold text-[#0f172a]">
                    Restriction-Aware Optimization
                  </h3>
                  <p className="mt-2 text-xs leading-relaxed text-slate-600">
                    Reconstructs routes under via-node and via-way turn restrictions while
                    generating corridor-diverse alternative paths.
                  </p>
                </div>

                <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
                  <p className="text-[11px] font-bold uppercase tracking-wider text-[#0f294a]">
                    03 · Evaluation &amp; Scenarios
                  </p>
                  <h3 className="mt-2 text-base font-bold text-[#0f172a]">
                    Audited Decision Support
                  </h3>
                  <p className="mt-2 text-xs leading-relaxed text-slate-600">
                    Applies pattern quality gates, computes baseline network metrics, and compares
                    persisted scenarios side by side.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* SECTION 5 — FEATURES */}
        <section id="features" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="max-w-2xl">
            <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">
              Platform Features
            </p>
            <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
              Everything Needed to Analyze and Evaluate Transit Networks.
            </h2>
          </div>

          <div className="mt-10 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map((feat) => {
              const Icon = feat.icon;
              return (
                <div
                  key={feat.title}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-2xs transition-all hover:-translate-y-0.5 hover:border-[#0f294a]/40 hover:shadow-sm"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-[#0f294a] text-white">
                        <Icon className="h-4 w-4" />
                      </span>
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                        {feat.tag}
                      </span>
                    </div>
                    <h3 className="mt-4 text-sm font-bold text-[#0f172a]">{feat.title}</h3>
                    <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                      {feat.description}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* SECTION 6 — BENEFITS */}
        <section id="benefits" className="border-y border-slate-200 bg-[#f8fafc]">
          <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
            <div className="grid grid-cols-1 items-start gap-10 lg:grid-cols-12">
              <div className="lg:col-span-5">
                <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">
                  Planning Value
                </p>
                <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
                  From Complex Network Data to Clearer Planning Decisions.
                </h2>
                <p className="mt-3 text-sm leading-relaxed text-slate-600">
                  RouteRanker focuses on transparent, auditable structural analysis so teams know
                  exactly what is verified, what is held for remediation, and where operational
                  validation is still required.
                </p>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:col-span-7">
                {BENEFITS.map((benefit) => (
                  <div
                    key={benefit}
                    className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4"
                  >
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#0f294a]" />
                    <p className="text-xs leading-relaxed text-slate-700 sm:text-sm">{benefit}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>

        {/* SECTION 7 — HOW IT WORKS */}
        <section id="how-it-works" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="max-w-2xl">
            <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">
              How It Works
            </p>
            <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
              From Transit Data to Network Insights.
            </h2>
          </div>

          <div className="relative mt-10 grid grid-cols-1 gap-5 md:grid-cols-4">
            <div
              className="pointer-events-none absolute left-10 right-10 top-7 hidden h-0.5 bg-slate-200 md:block"
              aria-hidden="true"
            />
            {WORKFLOW_STAGES.map((item) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.stage}
                  className="relative rounded-xl border border-slate-200 bg-white p-5 shadow-2xs"
                >
                  <div className="relative z-10 inline-flex h-10 w-10 items-center justify-center rounded-full bg-[#0f294a] text-white">
                    <Icon className="h-4 w-4" />
                  </div>
                  <p className="mt-4 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    {item.stage}
                  </p>
                  <h3 className="mt-1 text-base font-bold text-[#0f172a]">{item.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{item.detail}</p>
                </div>
              );
            })}
          </div>
        </section>

        {/* SECTION 8 — PLATFORM PREVIEW */}
        <section className="border-y border-slate-200 bg-[#f8fafc]">
          <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
            <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">
                  Platform Preview
                </p>
                <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
                  See RouteRanker in Action.
                </h2>
              </div>
              <Link
                href="/app/dashboard"
                className="inline-flex items-center gap-2 rounded-lg bg-[#0f294a] px-4 py-2.5 text-xs font-semibold text-white transition-colors hover:bg-[#173a66]"
              >
                Launch Application
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>

            <PublicPlatformPreview />
          </div>
        </section>

        {/* SECTION 9 — ABOUT ROUTERANKER */}
        <section id="about" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs sm:p-10">
            <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
              <div className="lg:col-span-5">
                <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">
                  About RouteRanker
                </p>
                <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a]">
                  Built for Rigorous Transit Network Analysis.
                </h2>
              </div>
              <div className="space-y-4 text-sm leading-relaxed text-slate-600 lg:col-span-7">
                <p>
                  RouteRanker (AI-Powered Public Transit Network Optimization) was developed as a
                  decision-support platform for transportation planners and network engineers who
                  need reproducible, street-level insight into bus networks.
                </p>
                <p>
                  Its initial study area models the Bengaluru Metropolitan Transport Corporation
                  (BMTC) network—combining 4,364 active routes, 9,669 urban stops, and 57,256 daily
                  scheduled trips with a 1.52M-node, 3.15M-edge directed OpenStreetMap road graph.
                </p>
                <p>
                  Every metric and route reconstruction is explicitly tagged with its quality gate
                  and operational validation status (`NOT_OPERATIONALLY_VALIDATED` without
                  ridership or AVL feeds).
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* SECTION 10 — FAQ */}
        <section id="faq" className="border-t border-slate-200 bg-[#f8fafc]">
          <div className="mx-auto max-w-4xl px-4 py-16 sm:px-6 sm:py-20 lg:px-8">
            <div className="mb-8 text-center">
              <p className="text-xs font-semibold uppercase tracking-wider text-[#0f294a]">FAQ</p>
              <h2 className="mt-2 font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
                Frequently Asked Questions
              </h2>
            </div>

            <PublicFaqAccordion />
          </div>
        </section>

        {/* SECTION 11 — FINAL CALL TO ACTION */}
        <section className="border-t border-slate-200 bg-white">
          <div className="mx-auto max-w-5xl px-4 py-16 text-center sm:px-6 sm:py-20 lg:px-8">
            <h2 className="font-[family-name:var(--font-jakarta)] text-2xl font-bold tracking-tight text-[#0f172a] sm:text-3xl">
              Build a Clearer Understanding of Your Transit Network.
            </h2>
            <p className="mx-auto mt-3 max-w-xl text-sm leading-relaxed text-slate-600 sm:text-base">
              Explore the tools that bring transit data, road connectivity and network optimization
              together.
            </p>
            <div className="mt-7">
              <Link
                href="/app/dashboard"
                className="inline-flex items-center gap-2 rounded-lg bg-[#0f294a] px-7 py-3.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#173a66]"
              >
                Launch RouteRanker
                <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </div>
        </section>
      </main>

      {/* SECTION 12 — FOOTER */}
      <footer className="border-t border-slate-200 bg-[#0f172a] text-slate-300">
        <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 gap-8 md:grid-cols-4">
            <div className="space-y-3">
              <div className="flex items-center gap-2.5">
                <span className="flex h-7 w-7 items-center justify-center rounded-md bg-white text-xs font-bold text-[#0f294a]">
                  RR
                </span>
                <span className="text-base font-bold text-white">RouteRanker</span>
              </div>
              <p className="text-xs leading-relaxed text-slate-400">
                AI-Powered Public Transit Network Optimization. Transportation intelligence and
                decision-support platform for Bengaluru/BMTC.
              </p>
            </div>

            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-white">
                Product Navigation
              </p>
              <ul className="mt-3 space-y-2 text-xs">
                <li><a href="#home" className="hover:text-white">Home</a></li>
                <li><a href="#features" className="hover:text-white">Features</a></li>
                <li><a href="#benefits" className="hover:text-white">Benefits</a></li>
                <li><a href="#how-it-works" className="hover:text-white">How It Works</a></li>
                <li><a href="#about" className="hover:text-white">About</a></li>
                <li><a href="#faq" className="hover:text-white">FAQ</a></li>
              </ul>
            </div>

            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-white">
                Platform Modules
              </p>
              <ul className="mt-3 space-y-2 text-xs">
                <li><Link href="/app/dashboard" className="hover:text-white">Executive Dashboard</Link></li>
                <li><Link href="/app/explorer" className="hover:text-white">Network Explorer</Link></li>
                <li><Link href="/app/routes" className="hover:text-white">Route Analysis</Link></li>
                <li><Link href="/app/optimization" className="hover:text-white">Optimization Studio</Link></li>
                <li><Link href="/app/scenarios" className="hover:text-white">Scenarios</Link></li>
                <li><Link href="/app/reports" className="hover:text-white">Reports &amp; Audits</Link></li>
              </ul>
            </div>

            <div className="space-y-3 text-xs">
              <p className="font-semibold uppercase tracking-wider text-white">
                Technology &amp; Scope
              </p>
              <p className="text-slate-400">
                Next.js, TypeScript, MapLibre GL JS, FastAPI, NetworkX, Shapely, and pyosmium.
              </p>
              <p className="text-slate-400">
                Initial Study Area: Bengaluru / BMTC (50 km urban filter · NOT_OPERATIONALLY_VALIDATED).
              </p>
              <Link
                href="/app/reports"
                className="inline-flex items-center gap-1 font-semibold text-sky-300 hover:text-white"
              >
                <Route className="h-3.5 w-3.5" />
                View Evaluation Reports
              </Link>
            </div>
          </div>

          <div className="mt-10 flex flex-wrap items-center justify-between gap-4 border-t border-slate-800 pt-6 text-xs text-slate-500">
            <p>© 2026 RouteRanker. Bengaluru Public Transit Network Optimization Project.</p>
            <p>Decision-support platform for transit planners · Not a passenger navigation app.</p>
          </div>
        </div>
      </footer>
    </div>
  );
}
