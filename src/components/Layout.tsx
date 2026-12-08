import React, { useMemo, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  BarChart3,
  Bell,
  ChevronLeft,
  ChevronRight,
  Clock,
  Compass,
  Database,
  FileText,
  GitCompare,
  Layers,
  LayoutDashboard,
  ListOrdered,
  LogOut,
  Map as MapIcon,
  Menu,
  Radio,
  Search,
  Sliders,
  TrendingUp,
  User as UserIcon,
} from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { AuthModal } from './AuthModal';

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/live', label: 'Live Transit Intelligence', icon: Radio },
  { to: '/network', label: 'Network Explorer', icon: MapIcon },
  { to: '/intelligence', label: 'Route Intelligence', icon: Compass },
  { to: '/forecasting', label: 'Demand Forecasting', icon: TrendingUp },
  { to: '/clustering', label: 'Route Clustering', icon: Layers },
  { to: '/priorities', label: 'Review Priorities', icon: ListOrdered },
  { to: '/comparison', label: 'Route Comparison', icon: GitCompare },
  { to: '/optimization', label: 'Optimization Studio', icon: Sliders },
  { to: '/replay', label: 'Historical Replay', icon: Clock },
  { to: '/models', label: 'Model Performance', icon: BarChart3 },
  { to: '/data', label: 'Data Management', icon: Database },
  { to: '/reports', label: 'Reports & Settings', icon: FileText },
];

export function Layout() {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchFocused, setSearchFocused] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { user, setAuthModalOpen, logout } = useAuth();

  const currentNav =
    NAV_ITEMS.find((item) =>
      item.to === '/' ? location.pathname === '/' : location.pathname.startsWith(item.to)
    ) || NAV_ITEMS[0];

  const { data: routesData } = useQuery({
    queryKey: ['routes-search-index'],
    queryFn: async () => (await api.get('/routes?limit=500')).data,
    staleTime: 60_000,
  });

  const { data: qualityData } = useQuery({
    queryKey: ['quality-alerts'],
    queryFn: async () => (await api.get('/data/quality')).data,
    staleTime: 60_000,
    retry: false,
  });

  const searchMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q || !routesData?.routes) return [];
    return routesData.routes
      .filter(
        (r: any) =>
          r.route_short_name.toLowerCase().includes(q) ||
          r.route_long_name.toLowerCase().includes(q)
      )
      .slice(0, 8);
  }, [searchQuery, routesData]);

  const notifications = useMemo(() => {
    const list: { title: string; detail: string; kind: 'info' | 'warn' }[] = [];
    if (qualityData?.ridership_quality?.unmatched_bus_routes?.length > 0) {
      list.push({
        title: `${qualityData.ridership_quality.unmatched_bus_routes.length} Unmatched Ridership Routes`,
        detail: qualityData.ridership_quality.unmatched_bus_routes
          .slice(0, 4)
          .map((u: any) => u.bus_route)
          .join(', '),
        kind: 'warn',
      });
    }
    if (qualityData?.ridership_quality?.total_missing_route_hour_gaps > 0) {
      list.push({
        title: `${qualityData.ridership_quality.total_missing_route_hour_gaps} Missing Hourly Gaps Preserved`,
        detail: 'Missing observations are kept as null rather than imputed as zero.',
        kind: 'info',
      });
    }
    if (qualityData?.gtfs_quality?.gtfs_post_midnight_stop_times > 0) {
      list.push({
        title: `${qualityData.gtfs_quality.gtfs_post_midnight_stop_times.toLocaleString()} Post-24:00 GTFS Stop Times`,
        detail: 'Overnight service trips parsed in America/New_York agency time.',
        kind: 'info',
      });
    }
    return list;
  }, [qualityData]);

  return (
    <div className="min-h-screen bg-[#0B1220] text-[#F1F5F9] flex">
      {/* Mobile Sidebar Backdrop */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed lg:sticky top-0 left-0 z-40 h-screen bg-[#111B2D] border-r border-slate-400/15 flex flex-col transition-all duration-200 ${
          collapsed ? 'w-[68px]' : 'w-[248px]'
        } ${mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'}`}
      >
        <div className="h-14 px-4 flex items-center justify-between border-b border-slate-400/15 shrink-0">
          <NavLink to="/" className="flex items-center gap-2.5 overflow-hidden">
            <Activity className="w-5 h-5 text-teal-400 shrink-0" />
            {!collapsed && (
              <span className="font-display font-bold text-base tracking-tight text-slate-100 whitespace-nowrap">
                RouteRanker
              </span>
            )}
          </NavLink>
          <button
            onClick={() => setCollapsed((c) => !c)}
            className="hidden lg:flex p-1.5 rounded-md text-slate-400 hover:text-slate-100 hover:bg-slate-800/60 cursor-pointer"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto py-3 px-2.5 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                onClick={() => setMobileOpen(false)}
                title={collapsed ? item.label : undefined}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors whitespace-nowrap ${
                    isActive
                      ? 'bg-teal-500/15 text-teal-300 font-medium'
                      : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/50'
                  }`
                }
              >
                <Icon className="w-4 h-4 shrink-0" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </NavLink>
            );
          })}
        </nav>

        {!collapsed && (
          <div className="p-3.5 border-t border-slate-400/15 text-xs text-slate-500">
            <div>Public Transit Optimization</div>
            <div className="font-mono text-slate-400 mt-0.5 truncate">
              {qualityData?.dataset_version || 'MTA Manhattan'}
            </div>
          </div>
        )}
      </aside>

      {/* Main Column */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 h-14 bg-[#0B1220]/95 backdrop-blur border-b border-slate-400/15 px-4 lg:px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-1.5 rounded-md text-slate-400 hover:text-slate-100 cursor-pointer"
              aria-label="Open navigation menu"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-2 text-xs text-slate-400 truncate">
              <NavLink to="/" className="hover:text-slate-200 whitespace-nowrap">
                RouteRanker
              </NavLink>
              <span aria-hidden="true">/</span>
              <span className="text-slate-100 font-medium truncate">{currentNav.label}</span>
            </div>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            {/* Global Route Search */}
            <div className="relative hidden sm:block w-56 md:w-72">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onFocus={() => setSearchFocused(true)}
                onBlur={() => setTimeout(() => setSearchFocused(false), 180)}
                placeholder="Search route (e.g. M15, M104)..."
                className="w-full bg-[#111B2D] border border-slate-400/20 rounded-lg pl-9 pr-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-teal-400"
              />
              {searchFocused && searchMatches.length > 0 && (
                <div className="absolute left-0 right-0 mt-1.5 bg-[#172338] border border-slate-400/20 rounded-lg shadow-xl overflow-hidden z-50">
                  {searchMatches.map((r: any) => (
                    <button
                      key={r.id}
                      type="button"
                      onMouseDown={() => {
                        setSearchQuery('');
                        navigate(`/intelligence?route=${encodeURIComponent(r.id)}`);
                      }}
                      className="w-full text-left px-3 py-2 text-xs hover:bg-slate-800/70 flex items-center justify-between gap-2 cursor-pointer"
                    >
                      <span className="font-mono font-semibold text-teal-400 shrink-0">
                        {r.route_short_name}
                      </span>
                      <span className="text-slate-300 truncate">{r.route_long_name}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Notification Drawer */}
            <div className="relative">
              <button
                type="button"
                onClick={() => setNotifOpen((o) => !o)}
                className="relative p-2 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-[#172338] cursor-pointer"
                aria-label="Data quality notifications"
              >
                <Bell className="w-4 h-4" />
                {notifications.length > 0 && (
                  <span className="absolute top-1 right-1 text-[10px] font-mono text-amber-400 font-bold">
                    {notifications.length}
                  </span>
                )}
              </button>
              {notifOpen && (
                <div className="absolute right-0 mt-2 w-80 bg-[#172338] border border-slate-400/20 rounded-xl shadow-2xl p-4 z-50">
                  <div className="flex items-center justify-between mb-3">
                    <span className="text-xs font-semibold text-slate-100">
                      Data Quality & System Notices
                    </span>
                    <button
                      type="button"
                      onClick={() => setNotifOpen(false)}
                      className="text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
                    >
                      Close
                    </button>
                  </div>
                  {notifications.length === 0 ? (
                    <p className="text-xs text-slate-400">No active data quality notices.</p>
                  ) : (
                    <div className="space-y-3">
                      {notifications.map((n, i) => (
                        <div key={i} className="border-t border-slate-400/10 pt-2 first:border-t-0 first:pt-0">
                          <div
                            className={`text-xs font-medium ${
                              n.kind === 'warn' ? 'text-amber-300' : 'text-sky-300'
                            }`}
                          >
                            {n.title}
                          </div>
                          <div className="text-xs text-slate-400 mt-0.5">{n.detail}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Profile / Sign In */}
            {user ? (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => navigate('/reports')}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-[#172338] border border-slate-400/20 text-xs text-slate-200 hover:border-teal-400/50 cursor-pointer whitespace-nowrap"
                >
                  <UserIcon className="w-3.5 h-3.5 text-teal-400" />
                  <span className="max-w-[120px] truncate">{user.displayName}</span>
                </button>
                <button
                  type="button"
                  onClick={() => void logout()}
                  className="p-2 rounded-lg text-slate-400 hover:text-rose-300 hover:bg-[#172338] cursor-pointer"
                  title="Sign out"
                  aria-label="Sign out"
                >
                  <LogOut className="w-4 h-4" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setAuthModalOpen(true)}
                className="px-3.5 py-1.5 rounded-lg bg-teal-500 hover:bg-teal-400 text-slate-950 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 cursor-pointer"
              >
                Sign In
              </button>
            )}
          </div>
        </header>

        {/* Main Content Viewport */}
        <main className="flex-1 p-4 lg:p-6 max-w-[1480px] w-full mx-auto">
          <Outlet />
        </main>
      </div>

      <AuthModal />
    </div>
  );
}
