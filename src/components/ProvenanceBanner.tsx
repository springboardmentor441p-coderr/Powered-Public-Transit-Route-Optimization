import React from 'react';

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
