import React, { useEffect, useState } from 'react';
import { api } from '../lib/api';

export type DataCategory =
  | 'OBSERVED'
  | 'SCHEDULED'
  | 'PREDICTED'
  | 'SCENARIO'
  | 'LIVE_TRANSIT_FEED'
  | 'SYNTHETIC';

const CATEGORY_COLORS: Record<DataCategory, string> = {
  OBSERVED: 'text-teal-400',
  SCHEDULED: 'text-sky-400',
  PREDICTED: 'text-violet-400',
  SCENARIO: 'text-amber-400',
  LIVE_TRANSIT_FEED: 'text-emerald-400',
  SYNTHETIC: 'text-rose-400',
};

export function ProvenanceBanner({
  categories,
  datasetVersion,
  modelVersion,
  observationPeriod,
  note,
}: {
  categories: DataCategory[];
  datasetVersion?: string | null;
  modelVersion?: string | null;
  observationPeriod?: string | null;
  note?: string;
}) {
  const [live, setLive] = useState<any>(null);
  useEffect(() => {
    let active = true;
    const refresh = async () => { try { const response = await api.get('/realtime/telemetry'); if (active) setLive(response.data); } catch { if (active) setLive(null); } };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);
  const activeMode = live?.source || 'ARCHIVE_FALLBACK';
  const configuredMode = live?.dataMode ? `MODE:${String(live.dataMode).toUpperCase()}` : null;
  const liveTimestamp = live?.updatedAt ? new Date(live.updatedAt).toLocaleString() : 'No live snapshot yet';
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-2.5 px-4 bg-[#111B2D] border border-slate-400/15 rounded-lg text-xs text-slate-400">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-slate-500">Data Provenance:</span>
        {categories.map((c, idx) => (
          <React.Fragment key={c}>
            {idx > 0 && <span aria-hidden="true">·</span>}
            <span className={`font-mono font-semibold ${CATEGORY_COLORS[c]}`}>{c}</span>
          </React.Fragment>
        ))}
        <span aria-hidden="true">·</span><span className={`font-mono font-semibold ${activeMode === 'GTFS-REALTIME' ? 'text-emerald-400' : 'text-amber-400'}`}>{activeMode}</span>
        <span aria-hidden="true">·</span>{configuredMode && <><span>{configuredMode}</span><span aria-hidden="true">·</span></>}<span>Feed: {liveTimestamp}</span>
        {datasetVersion && (
          <>
            <span aria-hidden="true">·</span>
            <span className="font-mono text-slate-300">Dataset {datasetVersion}</span>
          </>
        )}
        {modelVersion && (
          <>
            <span aria-hidden="true">·</span>
            <span className="font-mono text-slate-300">Model {modelVersion}</span>
          </>
        )}
        {observationPeriod && (
          <>
            <span aria-hidden="true">·</span>
            <span>Window: {observationPeriod}</span>
          </>
        )}
      </div>
      {note && <span className="text-slate-400">{note}</span>}
    </div>
  );
}
