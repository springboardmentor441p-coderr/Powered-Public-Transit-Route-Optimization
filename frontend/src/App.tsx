import React, { useEffect, useState } from 'react';
import {
  Database,
  MapPin,
  Bus,
  Award,
  GitCompare,
  Sliders,
  Cpu,
  ChevronRight,
  Menu,
  X,
} from 'lucide-react';

import { api } from './api/client';
import { PageBackdrop } from './components/PageBackdrop';
import { DataCoveragePage } from './pages/DataCoveragePage';
import { NetworkOverviewPage } from './pages/NetworkOverviewPage';
import { RouteDetailPage } from './pages/RouteDetailPage';
import { ReviewPrioritiesPage } from './pages/ReviewPrioritiesPage';
import { RouteComparisonPage } from './pages/RouteComparisonPage';
import { ScenariosPage } from './pages/ScenariosPage';
import { ModelEvaluationPage } from './pages/ModelEvaluationPage';

type TabId =
  | 'coverage'
  | 'network'
  | 'route-detail'
  | 'rankings'
  | 'compare'
  | 'scenarios'
  | 'models';

interface TabItem {
  id: TabId;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  tag?: string;
}

const TABS: TabItem[] = [
  { id: 'coverage', label: 'Data & Coverage', icon: Database, tag: 'Provenance' },
  { id: 'network', label: 'Network Overview', icon: MapPin, tag: 'CTA GIS' },
  { id: 'route-detail', label: 'Route Detail', icon: Bus, tag: 'Time Series' },
  { id: 'rankings', label: 'Review Priorities', icon: Award, tag: 'KPI Ranks' },
  { id: 'compare', label: 'Route Comparison', icon: GitCompare, tag: 'Jaccard' },
  { id: 'scenarios', label: 'Scenarios', icon: Sliders, tag: 'Sensitivity' },
  { id: 'models', label: 'Model Evaluation', icon: Cpu, tag: 'WAPE' },
];

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<TabId>('coverage');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [apiStatus, setApiStatus] = useState<'checking' | 'online' | 'offline'>('checking');

  useEffect(() => {
    let mounted = true;
    api
      .getHealth()
      .then((res) => {
        if (mounted) setApiStatus(res.status === 'healthy' ? 'online' : 'offline');
      })
      .catch(() => {
        if (mounted) setApiStatus('offline');
      });
    return () => {
      mounted = false;
    };
  }, []);

  const handleSelectTab = (tabId: TabId) => {
    setActiveTab(tabId);
    setMobileNavOpen(false);
  };

  const renderSidebarContent = () => (
    <div className="flex flex-col justify-between h-full">
      <div>
        {/* Logo & Platform Info */}
        <div className="p-5 border-b border-slate-800/80 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-cyan-600 to-blue-500 flex items-center justify-center text-white shadow-lg shadow-cyan-500/20">
              <Bus className="w-5 h-5" />
            </div>
            <div>
              <span className="font-extrabold text-lg tracking-tight text-white block leading-none">
                RouteRanker
              </span>
              <span className="text-[10px] uppercase font-bold tracking-wider text-cyan-400 mt-1 block">
                v2.0 CTA Telemetry
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
            aria-label="Close navigation menu"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Navigation Items */}
        <nav className="p-3 space-y-1">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                onClick={() => handleSelectTab(tab.id)}
                className={`w-full flex items-center justify-between px-3.5 py-2.5 rounded-xl text-xs font-semibold transition group ${
                  isActive
                    ? 'bg-gradient-to-r from-cyan-500/20 to-blue-500/10 text-cyan-300 border border-cyan-500/30 shadow-md shadow-cyan-950/40'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/60 border border-transparent'
                }`}
              >
                <div className="flex items-center gap-3">
                  <Icon
                    className={`w-4 h-4 transition ${
                      isActive ? 'text-cyan-400' : 'text-slate-400 group-hover:text-slate-200'
                    }`}
                  />
                  <span>{tab.label}</span>
                </div>
                {tab.tag && (
                  <span
                    className={`text-[10px] px-2 py-0.5 rounded-md font-mono font-medium transition ${
                      isActive
                        ? 'bg-cyan-500/20 text-cyan-300'
                        : 'bg-slate-800/80 text-slate-400'
                    }`}
                  >
                    {tab.tag}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Footer / System Status */}
      <div className="p-4 border-t border-slate-800/80 bg-slate-950/40 text-xs text-slate-400 space-y-2">
        <div className="flex items-center justify-between">
          <span
            className={`flex items-center gap-1.5 font-medium ${
              apiStatus === 'online'
                ? 'text-emerald-400'
                : apiStatus === 'offline'
                ? 'text-rose-400'
                : 'text-amber-400'
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full ${
                apiStatus === 'online'
                  ? 'bg-emerald-400 animate-pulse'
                  : apiStatus === 'offline'
                  ? 'bg-rose-400'
                  : 'bg-amber-400 animate-pulse'
              }`}
            />
            {apiStatus === 'online'
              ? 'FastAPI Engine Active'
              : apiStatus === 'offline'
              ? 'API Unreachable'
              : 'Checking API...'}
          </span>
          <span className="font-mono text-[11px] text-slate-400 tabular-nums">v2.0</span>
        </div>
        <p className="text-[11px] text-slate-400 leading-relaxed">
          CTA Bus Ridership &amp; mdb-389 GTFS Analytical Layer.
        </p>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#0b1120] text-slate-100">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex w-64 bg-slate-900/90 border-r border-slate-800 flex-col flex-shrink-0 sticky top-0 h-screen">
        {renderSidebarContent()}
      </aside>

      {/* Mobile / Tablet Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-slate-950/80 backdrop-blur-sm"
            onClick={() => setMobileNavOpen(false)}
          />
          <aside className="relative w-72 max-w-[85vw] bg-slate-900 border-r border-slate-800 h-full z-10 shadow-2xl">
            {renderSidebarContent()}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <main className="flex-1 flex flex-col min-w-0 relative isolate">
        <PageBackdrop tab={activeTab} />

        <header className="h-14 border-b border-slate-800/80 px-4 sm:px-8 flex items-center justify-between bg-slate-900/65 backdrop-blur-md sticky top-0 z-30 shadow-sm shadow-slate-950/40">
          <div className="flex items-center gap-2.5 text-xs text-slate-400 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="lg:hidden p-1.5 rounded-lg text-slate-300 hover:text-white hover:bg-slate-800 border border-slate-800"
              aria-label="Open navigation menu"
            >
              <Menu className="w-4 h-4" />
            </button>
            <span className="hidden sm:inline">RouteRanker Platform</span>
            <ChevronRight className="hidden sm:inline w-3.5 h-3.5 text-slate-500" />
            <span className="text-white font-semibold truncate">
              {TABS.find((t) => t.id === activeTab)?.label}
            </span>
          </div>
          <div className="flex items-center gap-2 text-[11px]">
            <span className="hidden md:inline px-2.5 py-1 rounded-lg bg-slate-800/90 text-slate-300 font-mono border border-slate-700/70">
              DuckDB Parquet
            </span>
            <span className="px-2.5 py-1 rounded-lg bg-cyan-950/80 text-cyan-300 font-mono border border-cyan-800/70">
              Regression: rides
            </span>
          </div>
        </header>

        <div className="relative z-10 p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto w-full flex-1">
          {activeTab === 'coverage' && <DataCoveragePage />}
          {activeTab === 'network' && <NetworkOverviewPage />}
          {activeTab === 'route-detail' && <RouteDetailPage />}
          {activeTab === 'rankings' && <ReviewPrioritiesPage />}
          {activeTab === 'compare' && <RouteComparisonPage />}
          {activeTab === 'scenarios' && <ScenariosPage />}
          {activeTab === 'models' && <ModelEvaluationPage />}
        </div>
      </main>
    </div>
  );
};

export default App;
