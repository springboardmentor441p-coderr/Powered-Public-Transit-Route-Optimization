import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import {
  Button,
  LoadingState,
  Panel,
  PanelHeader,
} from '../components/ui/Primitives';

function downloadJson(filename: string, payload: unknown) {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function ReportsSettingsPage() {
  const { user, setAuthModalOpen, logout } = useAuth();
  const queryClient = useQueryClient();
  const { data: liveSettings } = useQuery({ queryKey: ['live-settings'], queryFn: async () => (await api.get('/reports/live-settings')).data });
  const [pollSeconds, setPollSeconds] = useState(30);
  const [mlMinutes, setMlMinutes] = useState(5);
  const [dataMode, setDataMode] = useState<'auto' | 'live' | 'archive'>('auto');
  useEffect(() => { if (liveSettings) { setPollSeconds(liveSettings.pollingIntervalSeconds); setMlMinutes(liveSettings.mlRefreshIntervalMinutes); setDataMode(liveSettings.dataMode); } }, [liveSettings]);
  const settingsMutation = useMutation({ mutationFn: async () => (await api.patch('/reports/live-settings', { pollingIntervalSeconds: pollSeconds, mlRefreshIntervalMinutes: mlMinutes, dataMode })).data, onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['live-settings'] }) });
  const syncMutation = useMutation({ mutationFn: async () => (await api.post('/ml/refresh-live')).data });

  const { data: summaryReport, isLoading } = useQuery({
    queryKey: ['report-summary'],
    queryFn: async () => (await api.get('/reports/summary')).data,
  });

  const { data: modelReport } = useQuery({
    queryKey: ['report-model'],
    queryFn: async () => (await api.get('/reports/model')).data,
  });

  const { data: scenarioReport } = useQuery({
    queryKey: ['report-scenarios'],
    queryFn: async () => (await api.get('/reports/scenarios')).data,
  });

  if (isLoading) return <LoadingState message="Preparing exportable reports..." />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Reports & Settings</h1>
        <p className="text-sm text-slate-400 mt-1">
          Export reproducible analysis reports, inspect feature definitions, and manage account settings.
        </p>
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'SCHEDULED', 'PREDICTED', 'SCENARIO']}
        datasetVersion={summaryReport?.datasetVersion}
      />

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Panel className="flex flex-col justify-between">
          <div>
            <PanelHeader
              title="Network & EDA Summary Report"
              subtitle="Includes source manifest, quality metrics, top review priorities, and peer cluster summaries."
            />
          </div>
          <Button
            variant="secondary"
            onClick={() => downloadJson('routeranker-summary-report.json', summaryReport)}
            disabled={!summaryReport}
          >
            <Download className="w-4 h-4" /> Export Summary JSON
          </Button>
        </Panel>

        <Panel className="flex flex-col justify-between">
          <div>
            <PanelHeader
              title="Model Evaluation Report"
              subtitle="Includes chronological train/val/test metrics across all 5 methods and route-level errors."
            />
          </div>
          <Button
            variant="secondary"
            onClick={() => downloadJson('routeranker-model-evaluation.json', modelReport)}
            disabled={!modelReport}
          >
            <Download className="w-4 h-4" /> Export Evaluation JSON
          </Button>
        </Panel>

        <Panel className="flex flex-col justify-between">
          <div>
            <PanelHeader
              title="Saved Scenarios Report"
              subtitle="Exports all persisted optimization frequency & demand-stress scenarios with assumptions."
            />
          </div>
          <Button
            variant="secondary"
            onClick={() => downloadJson('routeranker-scenarios.json', scenarioReport)}
            disabled={!scenarioReport}
          >
            <Download className="w-4 h-4" /> Export Scenarios JSON
          </Button>
        </Panel>
      </div>

      <Panel>
        <PanelHeader title="GTFS-Realtime Operations" subtitle="Configure live polling, ML feature refresh cadence, and live/archive source behavior. Changes are persisted in data/db/live_settings.json." />
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
          <label className="text-xs text-slate-400">Feed polling interval (seconds)<input type="number" min={15} max={3600} value={pollSeconds} onChange={e => setPollSeconds(Math.max(15, Math.min(3600, Number(e.target.value))))} className="mt-1 w-full rounded-md bg-slate-900 border border-slate-600 px-3 py-2 text-slate-100" /></label>
          <label className="text-xs text-slate-400">ML refresh interval (minutes)<input type="number" min={1} max={1440} value={mlMinutes} onChange={e => setMlMinutes(Math.max(1, Math.min(1440, Number(e.target.value))))} className="mt-1 w-full rounded-md bg-slate-900 border border-slate-600 px-3 py-2 text-slate-100" /></label>
          <label className="text-xs text-slate-400">Data mode<select value={dataMode} onChange={e => setDataMode(e.target.value as 'auto' | 'live' | 'archive')} className="mt-1 w-full rounded-md bg-slate-900 border border-slate-600 px-3 py-2 text-slate-100"><option value="auto">Automatic (live → archive fallback)</option><option value="live">Prefer live feed (archive fallback on outage)</option><option value="archive">Archive only</option></select></label>
          <div className="flex flex-wrap gap-2"><Button size="sm" onClick={() => settingsMutation.mutate()} disabled={settingsMutation.isPending}>{settingsMutation.isPending ? 'Saving...' : 'Save Settings'}</Button><Button size="sm" variant="secondary" onClick={() => syncMutation.mutate()} disabled={syncMutation.isPending || !user}>{syncMutation.isPending ? 'Refreshing...' : 'Sync Live Features'}</Button></div>
        </div>
        {settingsMutation.isSuccess && <p className="mt-3 text-xs text-teal-300">Settings saved and applied.</p>}
        {settingsMutation.isError && <p className="mt-3 text-xs text-rose-300">Unable to save settings. Sign in and try again.</p>}
        {syncMutation.isSuccess && <p className="mt-3 text-xs text-teal-300">Live feature refresh triggered.</p>}
        {syncMutation.isError && <p className="mt-3 text-xs text-rose-300">Live feature refresh failed. Check feed connectivity and server logs.</p>}
      </Panel>

      {/* Feature Engineering Dictionary */}
      <Panel>
        <PanelHeader
          title="Engineered Feature Dictionary"
          subtitle="Documented meanings, units, and forecast-issue-time availability rules."
        />
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                <th className="py-2 pr-4 font-medium">Feature</th>
                <th className="py-2 pr-4 font-medium">Category</th>
                <th className="py-2 pr-4 font-medium">Unit</th>
                <th className="py-2 pr-4 font-medium">Meaning</th>
                <th className="py-2 font-medium">Availability Rule</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {(modelReport?.features || []).map((f: any) => (
                <tr key={f.name}>
                  <td className="py-2 pr-4 font-mono text-teal-400">{f.name}</td>
                  <td className="py-2 pr-4 text-sky-400">{f.category}</td>
                  <td className="py-2 pr-4 font-mono text-slate-300">{f.unit}</td>
                  <td className="py-2 pr-4 text-slate-300">{f.meaning}</td>
                  <td className="py-2 text-slate-400">{f.availability}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {/* Account & System Information */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <Panel>
          <PanelHeader title="Planner Account Settings" />
          {user ? (
            <div className="space-y-3 text-sm">
              <div className="text-slate-300">
                Signed in as <span className="font-semibold text-slate-100">{user.displayName}</span>
              </div>
              <div className="text-xs text-slate-400 font-mono">
                {user.email} · Auth Provider: {user.provider.toUpperCase()} · Role: {user.role}
              </div>
              <Button variant="danger" size="sm" onClick={() => void logout()}>
                Sign Out
              </Button>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-slate-400">
                Sign in with Google or register planner credentials to unlock dataset uploads, scenario saving, and replay persistence.
              </p>
              <Button size="sm" onClick={() => setAuthModalOpen(true)}>
                Sign In / Register
              </Button>
            </div>
          )}
        </Panel>

        <Panel>
          <PanelHeader title="System Architecture & Disclosure" />
          <div className="space-y-1.5 text-xs text-slate-400">
            <div>Frontend: React 19 + TypeScript + Vite + Tailwind CSS + Plotly + Leaflet</div>
            <div>Application Backend: Node.js + Express + Zod + JWT / Firebase Auth</div>
            <div>Persistence: JSON Store (data/db) + Cloud Firestore Sync (Firebase Users)</div>
            <div>Analytics & ML Engine: Python 3.11 + Pandas + Scikit-Learn + XGBoost</div>
            <div>Active Dataset Capability: {summaryReport?.capabilityLevel}</div>
          </div>
        </Panel>
      </div>
    </div>
  );
}
