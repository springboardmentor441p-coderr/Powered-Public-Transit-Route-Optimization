import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { doc, serverTimestamp, setDoc } from 'firebase/firestore';
import { api } from '../lib/api';
import { auth, db } from '../lib/firebase';
import { useAuth } from '../context/AuthContext';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import {
  Button,
  ErrorState,
  KpiMetric,
  LoadingState,
  Panel,
  PanelHeader,
} from '../components/ui/Primitives';

export function DataManagementPage() {
  const queryClient = useQueryClient();
  const { user, setAuthModalOpen } = useAuth();
  const [gtfsFile, setGtfsFile] = useState<File | null>(null);
  const [ridershipFile, setRidershipFile] = useState<File | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);

  const { data: quality, isLoading, error, refetch } = useQuery({
    queryKey: ['data-quality'],
    queryFn: async () => (await api.get('/data/quality')).data,
  });

  const { data: versionsRes } = useQuery({
    queryKey: ['data-versions'],
    queryFn: async () => (await api.get('/data/versions')).data,
  });

  const { data: sourcesRes } = useQuery({
    queryKey: ['data-sources'],
    queryFn: async () => (await api.get('/data/sources')).data,
  });

  const { data: liveStatus } = useQuery({
    queryKey: ['data-live-status'],
    queryFn: async () => (await api.get('/data/live-status')).data,
    refetchInterval: 15000,
  });

  const liveSyncMutation = useMutation({
    mutationFn: async () => (await api.post('/ml/refresh-live')).data,
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: ['data-live-status'] }); },
  });

  const { data: demandEda } = useQuery({
    queryKey: ['eda-demand-heatmap'],
    queryFn: async () => (await api.get('/analytics/demand')).data,
  });

  async function syncDatasetManifestToFirestore(resPayload: any, fallbackName: string) {
    if (user?.provider !== 'firebase' || !auth.currentUser?.emailVerified) return;
    try {
      const q = resPayload.quality || quality;
      const version = resPayload.result?.dataset_version || q?.dataset_version || 'unknown';
      const safeId = `man_${version.replace(/[^a-zA-Z0-9_-]/g, '_')}`.slice(0, 120);
      const sha =
        q?.ridership_quality?.sha256 ||
        q?.gtfs_quality?.sha256 ||
        '0000000000000000';
      await setDoc(doc(db, 'dataset_manifests', safeId), {
        ownerId: user.id,
        name: fallbackName,
        sourceType: resPayload.result?.observations_count > 0 ? 'ridership_hourly' : 'gtfs',
        datasetVersion: version,
        sha256: String(sha).slice(0, 64),
        routeCount: Number(resPayload.result?.routes_count ?? 0),
        observationCount: Number(resPayload.result?.observations_count ?? 0),
        capabilityLevel: String(resPayload.result?.capability_level || 'gtfs_plus_hourly').slice(0, 64),
        createdAt: serverTimestamp(),
      });
    } catch {
      // Backend manifest & local dataset versions already recorded
    }
  }

  const uploadMutation = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      if (gtfsFile) form.append('gtfs', gtfsFile);
      if (ridershipFile) form.append('ridership', ridershipFile);
      const { data } = await api.post('/data/upload', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      await syncDatasetManifestToFirestore(
        data,
        ridershipFile?.name || gtfsFile?.name || 'Uploaded Transit Dataset'
      );
      return data;
    },
    onSuccess: (res) => {
      setUploadStatus(`Processed ${res.result.routes_count} routes and ${res.result.observations_count} observations.`);
      void queryClient.invalidateQueries();
    },
  });

  const syncMtaMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post('/data/process', { fetchDefaultMta: true });
      await syncDatasetManifestToFirestore(data, 'MTA Manhattan GTFS + Ridership Feed');
      return data;
    },
    onSuccess: (res) => {
      setUploadStatus(`Synchronized MTA Manhattan feed (${res.result.dataset_version}).`);
      void queryClient.invalidateQueries();
    },
  });

  if (isLoading) return <LoadingState message="Loading dataset quality & provenance reports..." />;
  if (error || !quality) {
    return (
      <ErrorState
        message={(error as any)?.response?.data?.error || 'Could not load data quality report.'}
        onRetry={() => void refetch()}
      />
    );
  }

  const gtfsQ = quality.gtfs_quality || {};
  const ridQ = quality.ridership_quality || {};
  const heatmap = demandEda?.dayHourHeatmap;
  const dist = demandEda?.demandDistribution || [];
  const artifacts = sourcesRes?.processedArtifacts || [];
  const versions = versionsRes?.versions || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Data Management & EDA Quality</h1>
          <p className="text-sm text-slate-400 mt-1">
            Import GTFS ZIP archives and ridership CSVs, inspect SHA256 source manifests, and audit missingness and unmatched routes.
          </p>
        </div>

        {user ? (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => syncMtaMutation.mutate()}
            disabled={syncMtaMutation.isPending}
          >
            {syncMtaMutation.isPending ? 'Downloading MTA Feeds...' : 'Refresh MTA Manhattan Feed'}
          </Button>
        ) : (
          <Button size="sm" variant="secondary" onClick={() => setAuthModalOpen(true)}>
            Sign In to Import Datasets
          </Button>
        )}
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'SCHEDULED']}
        datasetVersion={quality.dataset_version}
        note={`Capability Mode: ${quality.capability_level} · GTFS active routes w/ trips: ${gtfsQ.summary?.routes_with_trips ?? 'N/A'}/${gtfsQ.summary?.routes_processed ?? 0}`}
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiMetric
          label="Raw Ridership Records"
          value={(ridQ.raw_row_count ?? 0).toLocaleString()}
          meta={`${ridQ.aggregated_route_hour_rows ?? 0} route-hour buckets`}
          accent="teal"
        />
        <KpiMetric
          label="Quarantined Records"
          value={ridQ.quarantined_row_count ?? 0}
          meta={`${ridQ.exact_duplicates_removed ?? 0} exact duplicates removed`}
          accent="amber"
        />
        <KpiMetric
          label="Genuine Zero Hours"
          value={ridQ.genuine_zero_observations ?? 0}
          meta={`${ridQ.total_missing_route_hour_gaps ?? 0} missing gaps kept null`}
          accent="sky"
        />
        <KpiMetric
          label="Unmatched Bus Routes"
          value={(ridQ.unmatched_bus_routes || []).length}
          meta={`${ridQ.route_matching_summary?.exact_matched_routes ?? ridQ.matched_route_count ?? 0} exact GTFS matched`}
        />
      </div>

      <Panel>
        <PanelHeader title="GTFS-Realtime Ingestion & Live Feature Store" subtitle="Rolling operational telemetry; passenger demand remains sourced from observed ridership records." />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <KpiMetric label="Live Observation Rows" value={liveStatus?.liveObservationRows ?? 0} meta={`Last write: ${liveStatus?.lastModifiedAt ? new Date(liveStatus.lastModifiedAt).toLocaleString() : 'No snapshots yet'} · Poll: ${liveStatus?.lastFeedPollAt ? new Date(liveStatus.lastFeedPollAt).toLocaleTimeString() : 'N/A'}`} />
          <KpiMetric label="Vehicle Position Rows" value={liveStatus?.liveVehiclePositionRows ?? 0} meta="7-day GPS history for speed estimates" accent="sky" />
          <KpiMetric label="Hourly Feature Rows" value={liveStatus?.liveHourlyFeatureRows ?? 0} meta="Route-level operational telemetry" accent="sky" />
          <KpiMetric label="Polling Interval" value={`${liveStatus?.pollingIntervalSeconds ?? '—'} sec`} meta={`ML refresh: ${liveStatus?.mlRefreshIntervalMinutes ?? '—'} min · Mode: ${liveStatus?.mode || 'auto'}`} accent="teal" />
        </div>
        {user && <div className="mt-4"><Button size="sm" onClick={() => liveSyncMutation.mutate()} disabled={liveSyncMutation.isPending}>{liveSyncMutation.isPending ? 'Refreshing Live Features...' : 'Sync Live ML Features Now'}</Button></div>}
      </Panel>

      {/* Upload Form */}
      <Panel>
        <PanelHeader
          title="Upload Custom GTFS ZIP & Ridership CSV"
          subtitle="Runs full Python validation, foreign-key checks, fare-category aggregation, and feature engineering."
        />
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
          <div>
            <label className="block text-xs text-slate-400 mb-1.5">GTFS Archive (.zip)</label>
            <input
              type="file"
              accept=".zip"
              onChange={(e) => setGtfsFile(e.target.files?.[0] || null)}
              className="block w-full text-xs text-slate-300 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:bg-[#1E2D47] file:text-slate-100 file:cursor-pointer"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1.5">Ridership Observations (.csv)</label>
            <input
              type="file"
              accept=".csv"
              onChange={(e) => setRidershipFile(e.target.files?.[0] || null)}
              className="block w-full text-xs text-slate-300 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:bg-[#1E2D47] file:text-slate-100 file:cursor-pointer"
            />
          </div>
          <div className="flex items-center gap-3">
            <Button
              onClick={() => (user ? uploadMutation.mutate() : setAuthModalOpen(true))}
              disabled={uploadMutation.isPending || (!gtfsFile && !ridershipFile && Boolean(user))}
            >
              {uploadMutation.isPending ? 'Processing Pipeline...' : 'Upload & Process'}
            </Button>
          </div>
        </div>
        {uploadStatus && <p className="text-xs text-teal-400 mt-3">{uploadStatus}</p>}
        {uploadMutation.isError && (
          <p className="text-xs text-rose-400 mt-3">
            {(uploadMutation.error as any)?.response?.data?.error || 'Upload failed.'}
          </p>
        )}
      </Panel>

      {/* Exploratory Data Analysis Heatmap & Distribution */}
      {heatmap && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <Panel className="lg:col-span-7">
            <PanelHeader
              title="Day-of-Week × Hour Demand Heatmap"
              subtitle="Mean hourly boardings across weekdays and weekends (America/New_York)."
            />
            <PlotlyChart
              height={320}
              data={[
                {
                  z: heatmap.z,
                  x: heatmap.hours.map((h: number) => `${String(h).padStart(2, '0')}:00`),
                  y: heatmap.days,
                  type: 'heatmap',
                  colorscale: 'Teal',
                },
              ]}
            />
          </Panel>

          <Panel className="lg:col-span-5">
            <PanelHeader
              title="Hourly Ridership Distribution"
              subtitle="Frequency histogram across all matched route-hour observations."
            />
            <PlotlyChart
              height={320}
              data={[
                {
                  x: dist.map((b: any) => `${b.bin_start}-${b.bin_end}`),
                  y: dist.map((b: any) => b.count),
                  type: 'bar',
                  marker: { color: '#38BDF8' },
                },
              ]}
              layout={{
                xaxis: { title: { text: 'Boardings Bin' } },
                yaxis: { title: { text: 'Route-Hour Count' } },
              }}
            />
          </Panel>
        </div>
      )}

      {/* Missing Value & Duplicate Audit + Unmatched Diagnostics */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-5">
          <PanelHeader
            title="Missing-Value & Duplicate Audit"
            subtitle="Field-level null counts checked before aggregation."
          />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                  <th className="py-2 pr-4 font-medium">Feed / Field Check</th>
                  <th className="py-2 font-medium text-right">Null / Issue Count</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums">
                {Object.entries(gtfsQ.missing_values || {}).map(([k, v]: [string, any]) => (
                  <tr key={`gtfs-${k}`}>
                    <td className="py-2 pr-4 font-sans text-slate-300">GTFS: {k.replace(/_/g, ' ')}</td>
                    <td className={`py-2 text-right ${Number(v) > 0 ? 'text-amber-300' : 'text-teal-400'}`}>
                      {v}
                    </td>
                  </tr>
                ))}
                {Object.entries(ridQ.raw_missing_values || {}).map(([k, v]: [string, any]) => (
                  <tr key={`rid-${k}`}>
                    <td className="py-2 pr-4 font-sans text-slate-300">CSV column `{k}` nulls</td>
                    <td className={`py-2 text-right ${Number(v) > 0 ? 'text-amber-300' : 'text-teal-400'}`}>
                      {v}
                    </td>
                  </tr>
                ))}
                <tr>
                  <td className="py-2 pr-4 font-sans text-slate-300">Stop-time sequence issues</td>
                  <td className="py-2 text-right text-teal-400">{gtfsQ.stop_time_sequence_issues ?? 0}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel className="lg:col-span-7">
          <PanelHeader
            title="Unmatched & Normalized Route Diagnostics"
            subtitle={`Exact matches: ${ridQ.route_matching_summary?.exact_matched_routes ?? ridQ.matched_route_count ?? 0} · Normalized matches: ${(ridQ.route_matching_summary?.normalized_matched_routes || []).length} · Unmatched CSV codes: ${(ridQ.unmatched_bus_routes || []).length}`}
          />
          {(ridQ.unmatched_bus_routes || []).length === 0 ? (
            <p className="text-xs text-teal-400">All ridership routes matched GTFS identifiers cleanly.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                    <th className="py-2 pr-3 font-medium">CSV Route</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium text-right">Rows / Boardings</th>
                    <th className="py-2 font-medium">Root-Cause Diagnosis</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-400/10 align-top">
                  {ridQ.unmatched_bus_routes.map((u: any) => (
                    <tr key={u.bus_route}>
                      <td className="py-2 pr-3 font-mono text-amber-300 whitespace-nowrap">
                        {u.bus_route}
                        {u.candidate_gtfs_counterpart && (
                          <div className="text-[10px] text-sky-300">→ {u.candidate_gtfs_counterpart}</div>
                        )}
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px] text-slate-300 whitespace-nowrap">
                        {u.status_code || (u.is_zero_only ? 'zero_only' : 'unmatched')}
                      </td>
                      <td className="py-2 pr-3 text-right font-mono tabular-nums text-slate-300 whitespace-nowrap">
                        {u.route_hour_rows}h / {u.total_ridership ?? 0}
                      </td>
                      <td className="py-2 text-slate-400">{u.diagnosis || 'Absent from active GTFS routes.txt.'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="mt-4 pt-3 border-t border-slate-400/15 text-xs">
            <div className="text-slate-300 font-semibold mb-1">Unavailable Capabilities</div>
            {(quality.unsupported_capabilities || []).map((u: any, idx: number) => (
              <div key={idx} className="text-slate-400">
                <span className="text-rose-300 font-mono">{u.status}</span> · {u.capability}: {u.reason}
              </div>
            ))}
          </div>
        </Panel>
      </div>

      {/* Source Register, Version History & Processed Artifact Inventory */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-6">
          <PanelHeader title="Source Manifest & Registered Versions" />
          <div className="space-y-3 text-xs mb-4">
            {quality.source_manifest?.gtfs_source && (
              <div className="pb-3 border-b border-slate-400/10">
                <div className="font-semibold text-slate-200">
                  {quality.source_manifest.gtfs_source.name || 'GTFS Archive'}
                </div>
                <div className="text-slate-400 break-all mt-0.5">
                  URL: {quality.source_manifest.gtfs_source.url || quality.source_manifest.gtfs_source.local_file}
                </div>
                <div className="font-mono text-slate-500 mt-0.5">
                  SHA256: {quality.source_manifest.gtfs_source.sha256}
                </div>
              </div>
            )}
            {quality.source_manifest?.ridership_source && (
              <div className="pb-3 border-b border-slate-400/10">
                <div className="font-semibold text-slate-200">
                  {quality.source_manifest.ridership_source.name || 'Ridership Feed'}
                </div>
                <div className="text-slate-400 break-all mt-0.5">
                  URL: {quality.source_manifest.ridership_source.portal_url || quality.source_manifest.ridership_source.local_file}
                </div>
                <div className="font-mono text-slate-500 mt-0.5">
                  SHA256: {quality.source_manifest.ridership_source.sha256}
                </div>
              </div>
            )}
          </div>

          {versions.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                    <th className="py-1.5 pr-3 font-medium">Version</th>
                    <th className="py-1.5 pr-3 font-medium">Mode</th>
                    <th className="py-1.5 font-medium text-right">Routes / Obs</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums">
                  {versions.slice(0, 8).map((v: any) => (
                    <tr key={v.version}>
                      <td className="py-1.5 pr-3 text-teal-400">{v.version}</td>
                      <td className="py-1.5 pr-3 text-slate-300">{v.capabilityLevel}</td>
                      <td className="py-1.5 text-right text-slate-300">
                        {v.routesCount} / {(v.observationsCount ?? 0).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel className="lg:col-span-6">
          <PanelHeader
            title="Processed Dataset & Model Artifact Inventory"
            subtitle="Live file status under data/processed and ml/artifacts."
          />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                  <th className="py-2 pr-3 font-medium">Artifact</th>
                  <th className="py-2 pr-3 font-medium text-right">Size</th>
                  <th className="py-2 font-medium text-right">Updated (UTC)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums">
                {artifacts.map((a: any) => (
                  <tr key={a.file}>
                    <td className="py-2 pr-3 text-slate-200">{a.file}</td>
                    <td className="py-2 pr-3 text-right text-slate-300">
                      {a.exists ? `${(a.bytes / 1024).toFixed(1)} KB` : 'Missing'}
                    </td>
                    <td className="py-2 text-right text-slate-400">
                      {a.updatedAt ? String(a.updatedAt).slice(0, 19).replace('T', ' ') : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </div>
  );
}
