import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { doc, serverTimestamp, setDoc, updateDoc } from 'firebase/firestore';
import { Pause, Play, RotateCcw, StepForward } from 'lucide-react';
import { api } from '../lib/api';
import { auth, db } from '../lib/firebase';
import { useAuth } from '../context/AuthContext';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import {
  Button,
  ErrorState,
  Input,
  KpiMetric,
  LoadingState,
  Panel,
  PanelHeader,
  Select,
} from '../components/ui/Primitives';

export function HistoricalReplayPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const { user, setAuthModalOpen } = useAuth();
  const sessionId = searchParams.get('session') || '';
  const [selectedRouteId, setSelectedRouteId] = useState('');
  const [speed, setSpeed] = useState(1);
  const [windowHours, setWindowHours] = useState(72);
  const [startDate, setStartDate] = useState('');
  const [selectedScenarioId, setSelectedScenarioId] = useState('');

  const { data: routesRes } = useQuery({
    queryKey: ['replay-routes'],
    queryFn: async () => (await api.get('/routes?limit=500')).data,
  });

  const { data: sessionsList } = useQuery({
    queryKey: ['replay-sessions-list'],
    queryFn: async () => (await api.get('/replay/sessions')).data,
  });

  const { data: liveSnapshots } = useQuery({
    queryKey: ['live-replay-snapshots'],
    queryFn: async () => (await api.get('/replay/live-snapshots')).data,
    refetchInterval: 15000,
  });

  const { data: scenariosRes } = useQuery({
    queryKey: ['replay-scenarios'],
    queryFn: async () => (await api.get('/optimization/scenarios')).data,
  });

  useEffect(() => {
    if (!selectedRouteId && routesRes?.routes?.length > 0) {
      const def = routesRes.routes.find((r: any) => r.forecast_supported) || routesRes.routes[0];
      setSelectedRouteId(def.id);
    }
  }, [routesRes, selectedRouteId]);

  useEffect(() => {
    if (!sessionId && sessionsList?.sessions?.length > 0) {
      setSearchParams({ session: sessionsList.sessions[0].id }, { replace: true });
    }
  }, [sessionId, sessionsList, setSearchParams]);

  const { data: sessionRes, isLoading, error } = useQuery({
    queryKey: ['replay-session', sessionId],
    queryFn: async () => (await api.get(`/replay/sessions/${sessionId}`)).data,
    enabled: Boolean(sessionId),
  });

  const session = sessionRes?.session;

  const createMutation = useMutation({
    mutationFn: async () => {
      const payload: Record<string, any> = {
        routeId: selectedRouteId,
        speed,
        windowHours,
      };
      if (startDate) {
        payload.startTime = `${startDate}T00:00:00`;
      }
      if (selectedScenarioId) {
        payload.scenarioId = selectedScenarioId;
      }
      const { data } = await api.post('/replay/sessions', payload);
      const created = data.session;
      if (user?.provider === 'firebase' && auth.currentUser?.emailVerified) {
        try {
          const revealedCount = (created.steps || []).filter((s: any) => s.revealed).length;
          await setDoc(doc(db, 'replay_sessions', created.id), {
            ownerId: user.id,
            routeId: created.routeId,
            datasetVersion: created.datasetVersion,
            startTime: created.startTime,
            endTime: created.endTime,
            currentTime: created.currentTime,
            speed: created.speed,
            status: created.status,
            revealedCount,
            createdAt: serverTimestamp(),
            updatedAt: serverTimestamp(),
          });
        } catch {
          // Backend replay persistence already succeeded
        }
      }
      return created;
    },
    onSuccess: (created) => {
      setSearchParams({ session: created.id });
      void queryClient.invalidateQueries({ queryKey: ['replay-sessions-list'] });
    },
  });

  const actionMutation = useMutation({
    mutationFn: async (action: 'play' | 'pause' | 'advance' | 'reset') => {
      const body = action === 'play' ? { speed } : {};
      const { data } = await api.post(`/replay/sessions/${sessionId}/${action}`, body);
      const updated = data.session;
      if (user?.provider === 'firebase' && auth.currentUser?.emailVerified) {
        try {
          const revealedCount = (updated.steps || []).filter((s: any) => s.revealed).length;
          await updateDoc(doc(db, 'replay_sessions', updated.id), {
            currentTime: updated.currentTime,
            speed: updated.speed,
            status: updated.status,
            revealedCount,
            updatedAt: serverTimestamp(),
          });
        } catch {
          // Non-blocking if doc wasn't created via Firebase
        }
      }
      return updated;
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(['replay-session', sessionId], { session: updated });
      void queryClient.invalidateQueries({ queryKey: ['replay-sessions-list'] });
    },
  });

  // Playback timer when status === 'playing'
  useEffect(() => {
    if (!session || session.status !== 'playing' || !user) return;
    if (session.currentIndex >= session.totalSteps - 1) return;
    const intervalMs = Math.max(350, Math.round(1400 / (session.speed || 1)));
    const timer = setInterval(() => {
      if (!actionMutation.isPending) {
        actionMutation.mutate('advance');
      }
    }, intervalMs);
    return () => clearInterval(timer);
  }, [session?.status, session?.speed, session?.currentIndex, session?.totalSteps, user]);

  const steps = session?.steps || [];
  const revealedSteps = steps.filter((s: any) => s.revealed);
  const forecastSteps = steps.filter((s: any) => s.predictedRidership !== null);
  const scenarioSteps = steps.filter((s: any) => s.scenarioRidership !== null && s.scenarioRidership !== undefined);
  const currentStep = session ? steps[session.currentIndex] : null;
  const compatibleScenarios = (scenariosRes?.scenarios || []).filter(
    (sc: any) => !selectedRouteId || sc.routeId === selectedRouteId
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Virtual Historical Replay</h1>
        <p className="text-sm text-slate-400 mt-1">
          Replays archived historical MTA records step-by-step. Model forecasts are frozen before actual outcomes reach their reveal boundary—no external live feed is claimed.
        </p>
      </div>

      {/* Session Creator Controls */}
      <Panel>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Route</label>
            <Select
              value={selectedRouteId}
              onChange={(e) => {
                setSelectedRouteId(e.target.value);
                setSelectedScenarioId('');
              }}
              className="w-full"
            >
              {(routesRes?.routes || [])
                .filter((r: any) => r.forecast_supported)
                .map((r: any) => (
                  <option key={r.id} value={r.id}>
                    {r.route_short_name} — {r.observed_hours}h archived
                  </option>
                ))}
            </Select>
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">Window Length</label>
            <Select
              value={windowHours}
              onChange={(e) => setWindowHours(Number(e.target.value))}
              className="w-full"
            >
              <option value={48}>48 hours</option>
              <option value={72}>72 hours</option>
              <option value={120}>120 hours (5 days)</option>
            </Select>
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">Optional Start Date</label>
            <Input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="w-full font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">Optional Scenario Overlay</label>
            <Select
              value={selectedScenarioId}
              onChange={(e) => setSelectedScenarioId(e.target.value)}
              className="w-full"
            >
              <option value="">None (Observed vs Forecast)</option>
              {compatibleScenarios.map((sc: any) => (
                <option key={sc.id} value={sc.id}>
                  {sc.routeShortName}: {sc.name} ({sc.hypotheticalDemandChangePct}%)
                </option>
              ))}
            </Select>
          </div>

          <div className="flex items-center gap-2">
            {user ? (
              <Button
                size="sm"
                onClick={() => createMutation.mutate()}
                disabled={createMutation.isPending || !selectedRouteId}
                className="w-full"
              >
                {createMutation.isPending ? 'Creating...' : 'New Replay Session'}
              </Button>
            ) : (
              <Button size="sm" onClick={() => setAuthModalOpen(true)} className="w-full">
                Sign In to Run Replay
              </Button>
            )}
          </div>
        </div>

        {(sessionsList?.sessions || []).length > 0 && (
          <div className="mt-4 pt-3 border-t border-slate-400/15 flex flex-wrap items-center gap-3 text-xs">
            <span className="text-slate-400">Saved Sessions:</span>
            <Select
              value={sessionId}
              onChange={(e) => setSearchParams({ session: e.target.value })}
              className="text-xs"
            >
              {sessionsList.sessions.map((s: any) => (
                <option key={s.id} value={s.id}>
                  {s.routeShortName} · {s.startTime.slice(0, 10)} ({s.status}, step {s.currentIndex + 1}/{s.totalSteps})
                </option>
              ))}
            </Select>
          </div>
        )}
      </Panel>

      <Panel>
        <PanelHeader title="Captured Live GTFS-Realtime Snapshots" subtitle="Actual feed snapshots retained separately from historical ridership replay sessions." />
        <div className="flex flex-wrap gap-4 text-sm text-slate-300">
          <span>{liveSnapshots?.count ?? 0} captured snapshots</span>
          <span>Latest: {liveSnapshots?.snapshots?.slice(-1)?.[0]?.capturedAt ? new Date(liveSnapshots.snapshots.slice(-1)[0].capturedAt).toLocaleString() : 'No live snapshots yet'}</span>
        </div>
      </Panel>

      {session && (
        <>
          <ProvenanceBanner
            categories={
              session.scenarioReference
                ? ['OBSERVED', 'PREDICTED', 'SCENARIO']
                : ['OBSERVED', 'PREDICTED']
            }
            datasetVersion={session.datasetVersion}
            modelVersion={session.modelVersion}
            note={`Session ${session.id} · Virtual Clock: ${session.currentTime.slice(0, 16)}${
              session.scenarioReference
                ? ` · Overlay: ${session.scenarioReference.scenarioName} (demand scale ${session.scenarioReference.demandScaleFactor}x)`
                : ''
            }`}
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiMetric
              label="Virtual Clock (Archived)"
              value={session.currentTime.slice(11, 16)}
              meta={`${session.currentTime.slice(0, 10)} · Step ${session.currentIndex + 1}/${session.totalSteps}`}
              accent="teal"
            />
            <KpiMetric
              label="Observed Demand at Clock"
              value={
                currentStep?.observedRidership !== null && currentStep?.observedRidership !== undefined
                  ? currentStep.observedRidership
                  : 'N/A'
              }
              meta={`Route ${session.routeShortName} boardings`}
              accent="sky"
            />
            <KpiMetric
              label="Frozen Forecast at Clock"
              value={
                currentStep?.predictedRidership !== null && currentStep?.predictedRidership !== undefined
                  ? currentStep.predictedRidership
                  : 'Pre-cutoff'
              }
              meta={
                currentStep?.forecastIssuedAt
                  ? `Issued at ${currentStep.forecastIssuedAt.slice(11, 16)}`
                  : 'Historical warm-up window'
              }
            />
            <KpiMetric
              label="Revealed Window Error"
              value={
                session.revealedMetrics?.mae !== null && session.revealedMetrics?.mae !== undefined
                  ? `MAE ${session.revealedMetrics.mae}`
                  : session.status.toUpperCase()
              }
              meta={
                session.revealedMetrics?.nEvaluated > 0
                  ? `${session.revealedMetrics.nEvaluated} forecast hrs revealed · WAPE ${session.revealedMetrics.wape ?? 'N/A'}%`
                  : `Speed: ${session.speed}x · ${revealedSteps.length} revealed`
              }
              accent="amber"
            />
          </div>

          {/* Playback Controls */}
          <Panel>
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex flex-wrap items-center gap-2">
                {session.status === 'playing' ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => actionMutation.mutate('pause')}
                    disabled={!user || actionMutation.isPending}
                  >
                    <Pause className="w-4 h-4" /> Pause
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    onClick={() => (user ? actionMutation.mutate('play') : setAuthModalOpen(true))}
                    disabled={session.status === 'completed' || actionMutation.isPending}
                  >
                    <Play className="w-4 h-4" /> Play
                  </Button>
                )}

                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => (user ? actionMutation.mutate('advance') : setAuthModalOpen(true))}
                  disabled={session.status === 'completed' || actionMutation.isPending}
                >
                  <StepForward className="w-4 h-4" /> Advance 1 Hour
                </Button>

                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => (user ? actionMutation.mutate('reset') : setAuthModalOpen(true))}
                  disabled={actionMutation.isPending}
                >
                  <RotateCcw className="w-4 h-4" /> Reset
                </Button>
              </div>

              <div className="flex items-center gap-3 text-xs">
                <span className="text-slate-400">Playback Speed:</span>
                {[0.5, 1, 2, 4].map((sp) => (
                  <button
                    key={sp}
                    type="button"
                    onClick={() => setSpeed(sp)}
                    className={`px-2.5 py-1 rounded font-mono cursor-pointer ${
                      speed === sp
                        ? 'bg-teal-500 text-slate-950 font-semibold'
                        : 'bg-[#0F192B] text-slate-300'
                    }`}
                  >
                    {sp}x
                  </button>
                ))}
              </div>
            </div>
          </Panel>

          <Panel>
            <PanelHeader
              title={`Leakage-Free Replay Timeline — ${session.routeShortName}`}
              subtitle="Violet forecast trace is pre-computed before advancing past the forecast issue boundary; teal actuals unlock only as the virtual clock reaches each hour."
            />
            <PlotlyChart
              height={380}
              data={[
                {
                  x: revealedSteps.map((s: any) => s.timestamp),
                  y: revealedSteps.map((s: any) => s.observedRidership),
                  type: 'scatter' as const,
                  mode: 'lines+markers' as const,
                  name: 'OBSERVED (Revealed up to Clock)',
                  line: { color: '#14B8A6', width: 2.5 },
                },
                {
                  x: forecastSteps.map((s: any) => s.timestamp),
                  y: forecastSteps.map((s: any) => s.predictedRidership),
                  type: 'scatter' as const,
                  mode: 'lines+markers' as const,
                  name: 'PREDICTED (Pre-stored Forecast)',
                  line: { color: '#A78BFA', width: 2, dash: 'dot' as const },
                },
                ...(scenarioSteps.length > 0
                  ? [
                      {
                        x: scenarioSteps.map((s: any) => s.timestamp),
                        y: scenarioSteps.map((s: any) => s.scenarioRidership),
                        type: 'scatter' as const,
                        mode: 'lines' as const,
                        name: `SCENARIO (${session.scenarioReference?.scenarioName})`,
                        line: { color: '#F59E0B', width: 2, dash: 'dash' as const },
                      },
                    ]
                  : []),
              ]}
              layout={{
                yaxis: { title: { text: 'Hourly Boardings' } },
              }}
            />
          </Panel>
        </>
      )}

      {!session && !isLoading && (
        <Panel>
          <PanelHeader
            title="Start a Virtual Historical Replay"
            subtitle="Choose a route with archived ridership history and click New Replay Session to persist a leakage-free replay timeline."
          />
          {!user && (
            <Button onClick={() => setAuthModalOpen(true)}>Sign In to Create Session</Button>
          )}
        </Panel>
      )}

      {isLoading && <LoadingState message="Restoring replay session state..." />}
      {error && <ErrorState message="Could not load replay session." />}
    </div>
  );
}
