import React, { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { deleteDoc, doc, serverTimestamp, setDoc } from 'firebase/firestore';
import { RotateCcw, Trash2 } from 'lucide-react';
import { api } from '../lib/api';
import { auth, db } from '../lib/firebase';
import { useAuth } from '../context/AuthContext';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import {
  Button,
  Input,
  LoadingState,
  Panel,
  PanelHeader,
  Select,
} from '../components/ui/Primitives';

export function OptimizationStudioPage() {
  const queryClient = useQueryClient();
  const { user, setAuthModalOpen } = useAuth();
  const [routeId, setRouteId] = useState('');
  const [scenarioName, setScenarioName] = useState('Peak Frequency Review +15%');
  const [proposedTrips, setProposedTrips] = useState(120);
  const [avgDurationMin, setAvgDurationMin] = useState(40);
  const [demandStressPct, setDemandStressPct] = useState(0);
  const [assumptions, setAssumptions] = useState(
    'Demand held fixed to observed daily average unless explicit stress percentage is adjusted.'
  );
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [compareIds, setCompareIds] = useState<[string, string]>(['', '']);

  const { data: routesRes, isLoading } = useQuery({
    queryKey: ['opt-routes'],
    queryFn: async () => (await api.get('/routes?limit=500')).data,
  });

  const { data: liveBaseline } = useQuery({
    queryKey: ['optimization-live-baseline', routeId],
    queryFn: async () => (await api.get(`/optimization/live-baseline?routeId=${encodeURIComponent(routeId)}`)).data,
    enabled: Boolean(routeId),
    refetchInterval: 15000,
  });

  const { data: scenariosRes } = useQuery({
    queryKey: ['opt-scenarios'],
    queryFn: async () => (await api.get('/optimization/scenarios')).data,
  });

  const selectedRoute = useMemo(
    () => (routesRes?.routes || []).find((r: any) => r.id === routeId),
    [routesRes, routeId]
  );

  useEffect(() => {
    if (!routeId && routesRes?.routes?.length > 0) {
      const def = routesRes.routes.find((r: any) => r.eligible) || routesRes.routes[0];
      setRouteId(def.id);
    }
  }, [routesRes, routeId]);

  useEffect(() => {
    if (selectedRoute) {
      const baseTrips = Math.max(1, selectedRoute.scheduled_trips_weekday || 1);
      setProposedTrips(Math.max(1, Math.round(baseTrips * 1.15)));
      setAvgDurationMin(Math.max(5, Math.round(selectedRoute.avg_trip_duration_min || 35)));
    }
  }, [selectedRoute?.id]);

  const savedScenarios: any[] = scenariosRes?.scenarios || [];

  useEffect(() => {
    if (savedScenarios.length >= 2 && (!compareIds[0] || !compareIds[1])) {
      setCompareIds([savedScenarios[0].id, savedScenarios[1].id]);
    } else if (savedScenarios.length === 1 && !compareIds[0]) {
      setCompareIds([savedScenarios[0].id, '']);
    }
  }, [savedScenarios, compareIds]);

  const baselineDemand = useMemo(() => {
    if (!selectedRoute) return 0;
    if (selectedRoute.mean_hourly_ridership !== null) {
      return Math.round(selectedRoute.mean_hourly_ridership * 24);
    }
    return 0;
  }, [selectedRoute]);

  const scheduledTrips = Math.max(1, selectedRoute?.scheduled_trips_weekday || 1);

  const preview = useMemo(() => {
    const baseServiceHours = (scheduledTrips * avgDurationMin) / 60;
    const scenServiceHours = (proposedTrips * avgDurationMin) / 60;
    const scenDemand = baselineDemand * (1 + demandStressPct / 100);
    const baseRidesPerTrip = baselineDemand / scheduledTrips;
    const scenRidesPerTrip = scenDemand / Math.max(1, proposedTrips);
    const baseRidesPerHour = baseServiceHours > 0 ? baselineDemand / baseServiceHours : 0;
    const scenRidesPerHour = scenServiceHours > 0 ? scenDemand / scenServiceHours : 0;

    const spanMinutes =
      Number(selectedRoute?.service_span_hours || 0) > 0
        ? Number(selectedRoute.service_span_hours) * 60
        : 18 * 60;
    const baseHeadwayMin = spanMinutes / scheduledTrips;
    const scenHeadwayMin = spanMinutes / Math.max(1, proposedTrips);
    const headwayDeltaMin = scenHeadwayMin - baseHeadwayMin;

    const warnings: string[] = [];
    const tripRatio = proposedTrips / scheduledTrips;
    if (tripRatio > 1.35) {
      warnings.push(
        `+${((tripRatio - 1) * 100).toFixed(0)}% trip increase requires additional peak vehicle blocks, operator shifts, and terminal layover capacity not modeled in GTFS.`
      );
    } else if (tripRatio < 0.75) {
      warnings.push(
        `${((tripRatio - 1) * 100).toFixed(0)}% trip reduction widens average headway to ~${scenHeadwayMin.toFixed(1)} min; verify policy headway and accessibility floors.`
      );
    }
    if (scenHeadwayMin < 4) {
      warnings.push(
        `Implied ~${scenHeadwayMin.toFixed(1)} min corridor headway elevates bus-bunching and terminal saturation risk without signal priority.`
      );
    }
    if (Math.abs(demandStressPct) > 0) {
      warnings.push(
        `Demand shift (${demandStressPct >= 0 ? '+' : ''}${demandStressPct}%) is a user-supplied scenario assumption, not an estimated price or headway elasticity.`
      );
    }

    return {
      baseServiceHours,
      scenServiceHours,
      scenDemand,
      baseRidesPerTrip,
      scenRidesPerTrip,
      baseRidesPerHour,
      scenRidesPerHour,
      baseHeadwayMin,
      scenHeadwayMin,
      headwayDeltaMin,
      warnings,
    };
  }, [
    scheduledTrips,
    proposedTrips,
    avgDurationMin,
    baselineDemand,
    demandStressPct,
    selectedRoute?.service_span_hours,
  ]);

  const saveMutation = useMutation({
    mutationFn: async () => {
      const payload = {
        name: scenarioName,
        routeId,
        baselineDate: new Date().toISOString().slice(0, 10),
        baselineDemand,
        scheduledTrips,
        avgTripDurationMinutes: avgDurationMin,
        proposedTrips,
        hypotheticalDemandChangePct: demandStressPct,
        assumptions,
      };
      const { data } = await api.post('/optimization/scenarios', payload);
      if (user?.provider === 'firebase' && auth.currentUser?.emailVerified) {
        try {
          await setDoc(doc(db, 'scenarios', data.scenario.id), {
            ownerId: user.id,
            name: data.scenario.name,
            agencyId: data.scenario.agencyId,
            routeId: data.scenario.routeId,
            routeShortName: data.scenario.routeShortName,
            baselineDate: data.scenario.baselineDate,
            baselineDemand: data.scenario.baselineDemand,
            scheduledTrips: data.scenario.scheduledTrips,
            avgTripDurationMinutes: data.scenario.avgTripDurationMinutes,
            proposedTrips: data.scenario.proposedTrips,
            hypotheticalDemandChangePct: data.scenario.hypotheticalDemandChangePct,
            baselineServiceHours: data.scenario.baselineServiceHours,
            scenarioServiceHours: data.scenario.scenarioServiceHours,
            dataSource: data.scenario.dataSource,
            datasetVersion: data.scenario.datasetVersion,
            assumptions: data.scenario.assumptions,
            createdAt: serverTimestamp(),
          });
        } catch {
          // Backend persistence already succeeded
        }
      }
      return data;
    },
    onSuccess: () => {
      setSaveMessage('Scenario saved with full provenance and assumptions.');
      void queryClient.invalidateQueries({ queryKey: ['opt-scenarios'] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/optimization/scenarios/${id}`);
      if (user?.provider === 'firebase' && auth.currentUser?.emailVerified) {
        try {
          await deleteDoc(doc(db, 'scenarios', id));
        } catch {
          // ignore if doc wasn't mirrored
        }
      }
      return id;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['opt-scenarios'] });
    },
  });

  const loadScenarioIntoEditor = (s: any) => {
    setRouteId(s.routeId);
    setScenarioName(s.name);
    setProposedTrips(Math.max(1, Math.round(s.proposedTrips)));
    setAvgDurationMin(Math.max(5, Math.round(s.avgTripDurationMinutes)));
    setDemandStressPct(Number(s.hypotheticalDemandChangePct || 0));
    setAssumptions(s.assumptions || '');
    setSaveMessage(`Loaded "${s.name}" into editor.`);
  };

  if (isLoading) return <LoadingState message="Loading Optimization Studio..." />;

  const pct = (a: number, b: number) => (a === 0 ? '0.0%' : `${(((b - a) / a) * 100).toFixed(1)}%`);
  const scenarioA = savedScenarios.find((s) => s.id === compareIds[0]);
  const scenarioB = savedScenarios.find((s) => s.id === compareIds[1]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Optimization & Scenario Studio</h1>
        <p className="text-sm text-slate-400 mt-1">
          Simulate hypothetical trip frequency adjustments and demand-stress assumptions. Evaluates single-route arithmetic shifts and implied headways—does not solve network-wide vehicle or crew scheduling optimization.
        </p>
      </div>

      <ProvenanceBanner
        categories={['SCENARIO', 'OBSERVED', 'SCHEDULED']}
        note={`Baseline mode: ${liveBaseline?.dataMode || 'ARCHIVE_FALLBACK'} · Active vehicles: ${liveBaseline?.baseline?.activeVehicles ?? 'N/A'} · Avg delay: ${liveBaseline?.baseline?.averageDelaySeconds ?? 'N/A'} sec`}
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Controls Panel */}
        <Panel className="lg:col-span-5 space-y-4">
          <PanelHeader
            title="Scenario Parameters"
            subtitle="Configure baseline route, proposed trips, and optional demand stress."
          />

          <div>
            <label className="block text-xs text-slate-400 mb-1">Target Route</label>
            <Select
              value={routeId}
              onChange={(e) => setRouteId(e.target.value)}
              className="w-full"
            >
              {(routesRes?.routes || []).map((r: any) => (
                <option key={r.id} value={r.id}>
                  {r.route_short_name} — {r.scheduled_trips_weekday} trips/day
                </option>
              ))}
            </Select>
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">Scenario Label</label>
            <Input
              value={scenarioName}
              onChange={(e) => setScenarioName(e.target.value)}
              className="w-full"
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs text-slate-400 mb-1">
                Proposed Trips (Base: {scheduledTrips})
              </label>
              <Input
                type="number"
                min={1}
                value={proposedTrips}
                onChange={(e) => setProposedTrips(Math.max(1, Number(e.target.value)))}
                className="w-full font-mono"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Avg Trip Runtime (min)</label>
              <Input
                type="number"
                min={5}
                max={300}
                value={avgDurationMin}
                onChange={(e) => setAvgDurationMin(Math.max(5, Number(e.target.value)))}
                className="w-full font-mono"
              />
            </div>
          </div>

          <div>
            <div className="flex justify-between text-xs text-slate-400 mb-1">
              <span>Hypothetical Demand Stress Assumption</span>
              <span className="font-mono text-amber-300">
                {demandStressPct > 0 ? `+${demandStressPct}%` : `${demandStressPct}%`}
              </span>
            </div>
            <input
              type="range"
              min={-30}
              max={50}
              step={5}
              value={demandStressPct}
              onChange={(e) => setDemandStressPct(Number(e.target.value))}
              className="w-full accent-teal-400 cursor-pointer"
            />
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">Documented Assumptions</label>
            <textarea
              rows={2}
              value={assumptions}
              onChange={(e) => setAssumptions(e.target.value)}
              className="w-full bg-[#0F192B] border border-slate-400/20 rounded-lg px-3 py-2 text-xs text-slate-100 focus:outline-none focus:border-teal-400"
            />
          </div>

          <div className="pt-2 flex flex-wrap items-center justify-between gap-3">
            {user ? (
              <Button
                onClick={() => {
                  setSaveMessage(null);
                  saveMutation.mutate();
                }}
                disabled={saveMutation.isPending || !routeId}
              >
                {saveMutation.isPending ? 'Saving...' : 'Save Scenario'}
              </Button>
            ) : (
              <Button type="button" onClick={() => setAuthModalOpen(true)}>
                Sign In to Save Scenario
              </Button>
            )}
            {saveMessage && <span className="text-xs text-teal-400">{saveMessage}</span>}
            {saveMutation.isError && (
              <span className="text-xs text-rose-400">
                {(saveMutation.error as any)?.response?.data?.error || 'Save failed'}
              </span>
            )}
          </div>
        </Panel>

        {/* Baseline vs Scenario Comparison */}
        <Panel className="lg:col-span-7 space-y-5">
          <PanelHeader
            title="Baseline vs Scenario Impact Matrix"
            subtitle="service_hours = scheduled_trips × avg_trip_duration_min / 60 · avg_headway = service_span_min / trips"
          />

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                  <th className="py-2 pr-4 font-medium">Indicator</th>
                  <th className="py-2 pr-4 font-medium text-right">Baseline (OBSERVED/SCHED)</th>
                  <th className="py-2 pr-4 font-medium text-right">Scenario (SCENARIO)</th>
                  <th className="py-2 font-medium text-right">Delta (%)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums">
                <tr>
                  <td className="py-2.5 pr-4 font-sans text-slate-200">Daily Trips</td>
                  <td className="py-2.5 pr-4 text-right">{scheduledTrips}</td>
                  <td className="py-2.5 pr-4 text-right text-amber-300">{proposedTrips}</td>
                  <td className="py-2.5 text-right text-slate-300">
                    {proposedTrips - scheduledTrips} ({pct(scheduledTrips, proposedTrips)})
                  </td>
                </tr>
                <tr>
                  <td className="py-2.5 pr-4 font-sans text-slate-200">Estimated Avg Headway</td>
                  <td className="py-2.5 pr-4 text-right">{preview.baseHeadwayMin.toFixed(1)} min</td>
                  <td className="py-2.5 pr-4 text-right text-amber-300">
                    {preview.scenHeadwayMin.toFixed(1)} min
                  </td>
                  <td className="py-2.5 text-right text-slate-300">
                    {preview.headwayDeltaMin >= 0
                      ? `+${preview.headwayDeltaMin.toFixed(1)}`
                      : preview.headwayDeltaMin.toFixed(1)}{' '}
                    min
                  </td>
                </tr>
                <tr>
                  <td className="py-2.5 pr-4 font-sans text-slate-200">Service Hours</td>
                  <td className="py-2.5 pr-4 text-right">{preview.baseServiceHours.toFixed(1)}</td>
                  <td className="py-2.5 pr-4 text-right text-amber-300">
                    {preview.scenServiceHours.toFixed(1)}
                  </td>
                  <td className="py-2.5 text-right text-slate-300">
                    {(preview.scenServiceHours - preview.baseServiceHours).toFixed(1)} (
                    {pct(preview.baseServiceHours, preview.scenServiceHours)})
                  </td>
                </tr>
                <tr>
                  <td className="py-2.5 pr-4 font-sans text-slate-200">Daily Demand</td>
                  <td className="py-2.5 pr-4 text-right">{baselineDemand.toLocaleString()}</td>
                  <td className="py-2.5 pr-4 text-right text-amber-300">
                    {Math.round(preview.scenDemand).toLocaleString()}
                  </td>
                  <td className="py-2.5 text-right text-slate-300">
                    {Math.round(preview.scenDemand - baselineDemand)} ({demandStressPct}%)
                  </td>
                </tr>
                <tr>
                  <td className="py-2.5 pr-4 font-sans text-slate-200">Boardings / Trip</td>
                  <td className="py-2.5 pr-4 text-right">{preview.baseRidesPerTrip.toFixed(2)}</td>
                  <td className="py-2.5 pr-4 text-right text-teal-300">
                    {preview.scenRidesPerTrip.toFixed(2)}
                  </td>
                  <td className="py-2.5 text-right text-slate-300">
                    {(preview.scenRidesPerTrip - preview.baseRidesPerTrip).toFixed(2)} (
                    {pct(preview.baseRidesPerTrip, preview.scenRidesPerTrip)})
                  </td>
                </tr>
                <tr>
                  <td className="py-2.5 pr-4 font-sans text-slate-200">Boardings / Service Hour</td>
                  <td className="py-2.5 pr-4 text-right">{preview.baseRidesPerHour.toFixed(2)}</td>
                  <td className="py-2.5 pr-4 text-right text-teal-300">
                    {preview.scenRidesPerHour.toFixed(2)}
                  </td>
                  <td className="py-2.5 text-right text-slate-300">
                    {(preview.scenRidesPerHour - preview.baseRidesPerHour).toFixed(2)} (
                    {pct(preview.baseRidesPerHour, preview.scenRidesPerHour)})
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          {preview.warnings.length > 0 && (
            <div className="pt-3 border-t border-slate-400/15 space-y-1 text-xs text-amber-300">
              <div className="font-semibold text-slate-200">Operational Constraint Checks</div>
              {preview.warnings.map((w, idx) => (
                <div key={idx}>• {w}</div>
              ))}
            </div>
          )}

          <PlotlyChart
            height={220}
            data={[
              {
                x: ['Service Hours', 'Boardings / Trip', 'Boardings / Service Hr'],
                y: [
                  Number(preview.baseServiceHours.toFixed(2)),
                  Number(preview.baseRidesPerTrip.toFixed(2)),
                  Number(preview.baseRidesPerHour.toFixed(2)),
                ],
                type: 'bar',
                name: 'Baseline',
                marker: { color: '#38BDF8' },
              },
              {
                x: ['Service Hours', 'Boardings / Trip', 'Boardings / Service Hr'],
                y: [
                  Number(preview.scenServiceHours.toFixed(2)),
                  Number(preview.scenRidesPerTrip.toFixed(2)),
                  Number(preview.scenRidesPerHour.toFixed(2)),
                ],
                type: 'bar',
                name: 'Hypothetical Scenario',
                marker: { color: '#F59E0B' },
              },
            ]}
            layout={{ barmode: 'group' }}
          />
        </Panel>
      </div>

      {/* Side-by-Side Saved Scenario Comparison */}
      {savedScenarios.length >= 2 && (
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-4 mb-4">
            <PanelHeader
              title="Compare Saved Scenarios Side-by-Side"
              subtitle="Audit service hours, headway impact, and demand-per-trip across two stored hypothetical plans."
            />
            <div className="flex flex-wrap items-center gap-2">
              <Select
                value={compareIds[0]}
                onChange={(e) => setCompareIds([e.target.value, compareIds[1]])}
              >
                {savedScenarios.map((s) => (
                  <option key={s.id} value={s.id}>
                    A: {s.routeShortName} — {s.name}
                  </option>
                ))}
              </Select>
              <Select
                value={compareIds[1]}
                onChange={(e) => setCompareIds([compareIds[0], e.target.value])}
              >
                {savedScenarios.map((s) => (
                  <option key={s.id} value={s.id}>
                    B: {s.routeShortName} — {s.name}
                  </option>
                ))}
              </Select>
            </div>
          </div>

          {scenarioA && scenarioB && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                    <th className="py-2 pr-4 font-medium">Metric</th>
                    <th className="py-2 pr-4 font-medium text-right">
                      {scenarioA.routeShortName} · {scenarioA.name}
                    </th>
                    <th className="py-2 font-medium text-right">
                      {scenarioB.routeShortName} · {scenarioB.name}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums">
                  <tr>
                    <td className="py-2 pr-4 font-sans text-slate-300">Proposed Trips</td>
                    <td className="py-2 pr-4 text-right text-sky-300">{scenarioA.proposedTrips}</td>
                    <td className="py-2 text-right text-teal-300">{scenarioB.proposedTrips}</td>
                  </tr>
                  <tr>
                    <td className="py-2 pr-4 font-sans text-slate-300">Scenario Service Hours</td>
                    <td className="py-2 pr-4 text-right">{scenarioA.scenarioServiceHours}</td>
                    <td className="py-2 text-right">{scenarioB.scenarioServiceHours}</td>
                  </tr>
                  <tr>
                    <td className="py-2 pr-4 font-sans text-slate-300">Implied Scenario Headway</td>
                    <td className="py-2 pr-4 text-right">
                      {scenarioA.scenarioHeadwayMin ?? 'N/A'} min
                    </td>
                    <td className="py-2 text-right">
                      {scenarioB.scenarioHeadwayMin ?? 'N/A'} min
                    </td>
                  </tr>
                  <tr>
                    <td className="py-2 pr-4 font-sans text-slate-300">Scenario Boardings / Trip</td>
                    <td className="py-2 pr-4 text-right">{scenarioA.scenarioRidesPerTrip}</td>
                    <td className="py-2 text-right">{scenarioB.scenarioRidesPerTrip}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}

      {/* Saved Scenarios Table */}
      <Panel>
        <PanelHeader
          title="Saved Scenarios"
          subtitle="Persisted hypothetical planning scenarios with traceable route and dataset versions."
        />
        {savedScenarios.length === 0 ? (
          <p className="text-sm text-slate-400">
            No scenarios saved yet. Configure parameters above and click Save Scenario.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                  <th className="py-2 pr-4 font-medium">Scenario ID / Name</th>
                  <th className="py-2 pr-4 font-medium">Route</th>
                  <th className="py-2 pr-4 font-medium text-right">Base → Proposed Trips</th>
                  <th className="py-2 pr-4 font-medium text-right">Headway Shift</th>
                  <th className="py-2 pr-4 font-medium text-right">Rides / Trip Shift</th>
                  <th className="py-2 pr-4 font-medium">Assumptions</th>
                  <th className="py-2 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-400/10">
                {savedScenarios.map((s: any) => {
                  const canDelete = user && (s.ownerId === user.id || user.role === 'admin');
                  return (
                    <tr key={s.id} className="align-top">
                      <td className="py-2.5 pr-4">
                        <div className="font-medium text-slate-100">{s.name}</div>
                        <div className="font-mono text-[11px] text-slate-500">{s.id}</div>
                      </td>
                      <td className="py-2.5 pr-4 font-mono text-teal-400">{s.routeShortName}</td>
                      <td className="py-2.5 pr-4 text-right font-mono tabular-nums whitespace-nowrap">
                        {s.scheduledTrips} → {s.proposedTrips} ({s.deltas.tripsPct}%)
                      </td>
                      <td className="py-2.5 pr-4 text-right font-mono tabular-nums text-xs text-sky-300 whitespace-nowrap">
                        {s.baselineHeadwayMin ? `${s.baselineHeadwayMin} → ${s.scenarioHeadwayMin}m` : 'N/A'}
                      </td>
                      <td className="py-2.5 pr-4 text-right font-mono tabular-nums text-amber-300 whitespace-nowrap">
                        {s.baselineRidesPerTrip} → {s.scenarioRidesPerTrip}
                      </td>
                      <td className="py-2.5 pr-4 text-xs text-slate-400 max-w-md">{s.assumptions}</td>
                      <td className="py-2.5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => loadScenarioIntoEditor(s)}
                            title="Load into editor"
                            className="p-1.5 rounded bg-[#0F192B] border border-slate-400/20 text-slate-300 hover:text-teal-300 cursor-pointer"
                          >
                            <RotateCcw className="w-3.5 h-3.5" />
                          </button>
                          {canDelete && (
                            <button
                              type="button"
                              onClick={() => deleteMutation.mutate(s.id)}
                              disabled={deleteMutation.isPending}
                              title="Delete scenario"
                              className="p-1.5 rounded bg-[#0F192B] border border-slate-400/20 text-slate-300 hover:text-rose-400 cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
