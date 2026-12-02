// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { LiveTransitIntelligencePage } from '../pages/LiveTransitIntelligencePage';
import { api } from '../lib/api';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: null,
    setAuthModalOpen: vi.fn(),
  }),
}));

vi.mock('../components/map/TransitMap', () => ({
  TransitMap: () => <div data-testid="mock-transit-map" />,
}));

vi.mock('../components/charts/PlotlyChart', () => ({
  PlotlyChart: () => <div data-testid="mock-plotly-chart" />,
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('Live Transit Intelligence UI Components', () => {
  beforeEach(() => {
    vi.spyOn(api, 'get').mockImplementation(async (url: string) => {
      if (url.startsWith('/realtime/status')) {
        return {
          data: {
            enabled: true,
            provider: { id: 'mta', name: 'MTA NYC Bus GTFS-Realtime (Test Fixture)' },
            updatedAt: '2026-11-30T14:00:00.000Z',
            refreshIntervalSeconds: 30,
            feeds: {
              vehiclePositions: { status: 'Connected', freshness: 'Fresh' },
              tripUpdates: { status: 'Connected', freshness: 'Fresh' },
              alerts: { status: 'Connected', freshness: 'Fresh' },
            },
            counts: {
              totalVehicles: 2,
              manhattanVehicles: 1,
              totalTripUpdates: 1,
              manhattanTripUpdates: 1,
              activeAlerts: 1,
              manhattanActiveAlerts: 1,
              manhattanAvgDelaySeconds: 240,
              manhattanOnTimePct: 80,
            },
            diagnostics: {},
          },
        } as any;
      }
      if (url.startsWith('/realtime/vehicles')) {
        return {
          data: {
            total: 1,
            vehicles: [
              {
                vehicleId: '9001',
                routeShortName: 'M42',
                scopedRouteId: 'MTA NYCT::M42',
                tripHeadsign: 'FIXTURE EAST SIDE',
                stopName: '42 ST / 8 AV',
                currentStatus: 'IN_TRANSIT_TO',
                speedKmh: 18.2,
                freshness: 'Fresh',
                latitude: 40.757,
                longitude: -73.989,
                timestamp: '2026-11-30T14:00:00.000Z',
              },
            ],
          },
        } as any;
      }
      if (url.startsWith('/realtime/delays')) {
        return {
          data: { severityDistribution: {}, routeSummaries: [], topDelayedTrips: [] },
        } as any;
      }
      if (url.startsWith('/realtime/alerts')) {
        return {
          data: {
            total: 1,
            alerts: [
              {
                alertId: 'A1',
                effect: 'DETOUR',
                cause: 'CONSTRUCTION',
                headerText: 'FIXTURE: M42 Detour',
                descriptionText: 'Fixture alert description.',
                informedRoutes: [{ routeShortName: 'M42' }],
              },
            ],
          },
        } as any;
      }
      if (url.startsWith('/realtime/feeds/health')) {
        return { data: { feeds: [] } } as any;
      }
      if (url.startsWith('/routes')) {
        return {
          data: {
            routes: [
              {
                id: 'MTA NYCT::M42',
                route_short_name: 'M42',
                route_long_name: '42 St Crosstown',
                has_geometry: false,
              },
            ],
          },
        } as any;
      }
      return { data: {} } as any;
    });
  });

  it('renders LIVE_TRANSIT_FEED provenance badge label', () => {
    render(<ProvenanceBanner categories={['OBSERVED', 'LIVE_TRANSIT_FEED']} />);
    expect(screen.getByText('LIVE_TRANSIT_FEED')).toBeInTheDocument();
  });

  it('renders LiveTransitIntelligencePage with clearly labeled live fleet and KPIs', async () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveTransitIntelligencePage />
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(await screen.findByText('Live Transit Intelligence')).toBeInTheDocument();
    expect(await screen.findByText('#9001')).toBeInTheDocument();
    expect(screen.getByText('FIXTURE EAST SIDE')).toBeInTheDocument();
    expect(screen.getByText('80%')).toBeInTheDocument();
  });
});
