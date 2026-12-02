import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider } from './context/AuthContext';
import { Layout } from './components/Layout';
import { OverviewPage } from './pages/OverviewPage';
import { LiveTransitIntelligencePage } from './pages/LiveTransitIntelligencePage';
import { NetworkExplorerPage } from './pages/NetworkExplorerPage';
import { RouteIntelligencePage } from './pages/RouteIntelligencePage';
import { DemandForecastingPage } from './pages/DemandForecastingPage';
import { RouteClusteringPage } from './pages/RouteClusteringPage';
import { ReviewPrioritiesPage } from './pages/ReviewPrioritiesPage';
import { RouteComparisonPage } from './pages/RouteComparisonPage';
import { OptimizationStudioPage } from './pages/OptimizationStudioPage';
import { HistoricalReplayPage } from './pages/HistoricalReplayPage';
import { ModelPerformancePage } from './pages/ModelPerformancePage';
import { DataManagementPage } from './pages/DataManagementPage';
import { ReportsSettingsPage } from './pages/ReportsSettingsPage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 30_000,
    },
  },
});

class AppErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: '' };
  }
  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error.message };
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen bg-[#0B1220] text-slate-100 flex items-center justify-center p-6">
          <div className="max-w-md bg-[#172338] border border-rose-500/30 rounded-xl p-6 space-y-3">
            <h1 className="text-lg font-bold text-rose-300">Application Error</h1>
            <p className="text-xs text-slate-300">{this.state.message}</p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="px-4 py-2 rounded-lg bg-teal-500 text-slate-950 text-xs font-semibold cursor-pointer"
            >
              Reload RouteRanker
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  return (
    <AppErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/" element={<Layout />}>
                <Route index element={<OverviewPage />} />
                <Route path="live" element={<LiveTransitIntelligencePage />} />
                <Route path="network" element={<NetworkExplorerPage />} />
                <Route path="intelligence" element={<RouteIntelligencePage />} />
                <Route path="forecasting" element={<DemandForecastingPage />} />
                <Route path="clustering" element={<RouteClusteringPage />} />
                <Route path="priorities" element={<ReviewPrioritiesPage />} />
                <Route path="comparison" element={<RouteComparisonPage />} />
                <Route path="optimization" element={<OptimizationStudioPage />} />
                <Route path="replay" element={<HistoricalReplayPage />} />
                <Route path="models" element={<ModelPerformancePage />} />
                <Route path="data" element={<DataManagementPage />} />
                <Route path="reports" element={<ReportsSettingsPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </QueryClientProvider>
    </AppErrorBoundary>
  );
}
