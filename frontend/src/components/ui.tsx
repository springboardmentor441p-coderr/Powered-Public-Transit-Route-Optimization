import React from 'react';
import { AlertTriangle, Inbox, RefreshCw } from 'lucide-react';

export type ProvenanceKind =
  | 'Observed'
  | 'Scheduled'
  | 'Predicted'
  | 'Historical replay'
  | 'Scenario assumption';

const PROVENANCE_STYLES: Record<ProvenanceKind, string> = {
  Observed: 'bg-cyan-500/12 text-cyan-300 border-cyan-500/30 shadow-cyan-500/10',
  Scheduled: 'bg-indigo-500/12 text-indigo-300 border-indigo-500/30 shadow-indigo-500/10',
  Predicted: 'bg-rose-500/12 text-rose-300 border-rose-500/30 shadow-rose-500/10',
  'Historical replay': 'bg-emerald-500/12 text-emerald-300 border-emerald-500/30 shadow-emerald-500/10',
  'Scenario assumption': 'bg-amber-500/12 text-amber-300 border-amber-500/30 shadow-amber-500/10',
};

const PROVENANCE_DOT: Record<ProvenanceKind, string> = {
  Observed: 'bg-cyan-400',
  Scheduled: 'bg-indigo-400',
  Predicted: 'bg-rose-400',
  'Historical replay': 'bg-emerald-400',
  'Scenario assumption': 'bg-amber-400',
};

export const ProvenanceBadge: React.FC<{ kind: ProvenanceKind; className?: string }> = ({
  kind,
  className = '',
}) => (
  <span
    className={`inline-flex items-center gap-1.5 text-[10px] uppercase tracking-wider font-mono font-semibold px-2.5 py-0.5 rounded-full border shadow-sm ${PROVENANCE_STYLES[kind]} ${className}`}
  >
    <span className={`w-1.5 h-1.5 rounded-full ${PROVENANCE_DOT[kind]}`} />
    {kind}
  </span>
);

export const PageHeader: React.FC<{
  title: string;
  subtitle: string;
  badge?: string;
  provenance?: ProvenanceKind[];
  actions?: React.ReactNode;
}> = ({ title, subtitle, badge, provenance, actions }) => (
  <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 pb-1">
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-2xl sm:text-3xl font-extrabold text-white tracking-tight">
          {title}
        </h1>
        {badge && (
          <span className="text-[11px] font-mono font-semibold px-2.5 py-0.5 rounded-full bg-cyan-500/10 text-cyan-300 border border-cyan-500/25">
            {badge}
          </span>
        )}
        {provenance?.map((p) => (
          <ProvenanceBadge key={p} kind={p} />
        ))}
      </div>
      <p className="text-sm text-slate-400 max-w-3xl leading-relaxed">{subtitle}</p>
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
  </div>
);

export const KpiCard: React.FC<{
  label: string;
  value: React.ReactNode;
  caption?: React.ReactNode;
  icon?: React.ReactNode;
  provenance?: ProvenanceKind;
  accent?: 'cyan' | 'emerald' | 'indigo' | 'amber' | 'rose' | 'slate';
}> = ({ label, value, caption, icon, provenance, accent = 'cyan' }) => {
  const accentText: Record<string, string> = {
    cyan: 'text-cyan-400',
    emerald: 'text-emerald-400',
    indigo: 'text-indigo-400',
    amber: 'text-amber-400',
    rose: 'text-rose-400',
    slate: 'text-slate-400',
  };

  const accentGlow: Record<string, string> = {
    cyan: 'hover:border-cyan-400/40',
    emerald: 'hover:border-emerald-400/40',
    indigo: 'hover:border-indigo-400/40',
    amber: 'hover:border-amber-400/40',
    rose: 'hover:border-rose-400/40',
    slate: 'hover:border-slate-500/50',
  };

  return (
    <div className={`kpi-card-3d rounded-2xl p-5 flex flex-col justify-between ${accentGlow[accent]}`}>
      <div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] uppercase tracking-wider text-slate-400 font-semibold">
            {label}
          </span>
          {icon && (
            <span className="kpi-icon-3d flex-shrink-0 p-2 rounded-xl">
              {icon}
            </span>
          )}
        </div>
        <div className="text-2xl font-bold text-white mt-2.5 tabular-nums tracking-tight">
          {value}
        </div>
      </div>
      <div className="mt-2.5 flex items-center justify-between gap-2 flex-wrap">
        {caption && (
          <div className={`text-xs font-medium tabular-nums ${accentText[accent]}`}>
            {caption}
          </div>
        )}
        {provenance && <ProvenanceBadge kind={provenance} />}
      </div>
    </div>
  );
};

export const SurfaceCard: React.FC<{
  title?: string;
  subtitle?: string;
  icon?: React.ReactNode;
  provenance?: ProvenanceKind | ProvenanceKind[];
  rightSlot?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  noPadding?: boolean;
}> = ({ title, subtitle, icon, provenance, rightSlot, children, className = '', noPadding = false }) => {
  const provenanceList = provenance
    ? Array.isArray(provenance)
      ? provenance
      : [provenance]
    : [];

  return (
    <div className={`glass-surface-3d rounded-2xl overflow-hidden ${className}`}>
      {(title || rightSlot || provenanceList.length > 0) && (
        <div className="px-5 sm:px-6 py-4 border-b border-slate-800/80 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 bg-slate-900/55">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-white flex items-center gap-2">
                {icon}
                <span>{title}</span>
              </h2>
              {provenanceList.map((p) => (
                <ProvenanceBadge key={p} kind={p} />
              ))}
            </div>
            {subtitle && <p className="text-xs text-slate-400 mt-0.5 leading-relaxed">{subtitle}</p>}
          </div>
          {rightSlot && <div className="flex flex-wrap items-center gap-2">{rightSlot}</div>}
        </div>
      )}
      <div className={noPadding ? '' : 'p-5 sm:p-6'}>{children}</div>
    </div>
  );
};

export const LoadingPanel: React.FC<{ message?: string }> = ({
  message = 'Loading telemetry...',
}) => (
  <div className="flex flex-col items-center justify-center min-h-[340px] bg-slate-900/40 border border-slate-800/70 rounded-2xl p-8 text-center">
    <div className="animate-spin rounded-full h-9 w-9 border-2 border-slate-700 border-t-cyan-400" />
    <p className="text-xs font-medium text-slate-400 mt-3 tracking-wide">{message}</p>
  </div>
);

export const ErrorPanel: React.FC<{
  title?: string;
  message: string;
  onRetry?: () => void;
}> = ({ title = 'Unable to load data', message, onRetry }) => (
  <div className="bg-rose-950/25 border border-rose-500/35 rounded-2xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-lg">
    <div className="flex items-start gap-3">
      <AlertTriangle className="w-5 h-5 text-rose-400 mt-0.5 flex-shrink-0" />
      <div>
        <h3 className="text-sm font-bold text-rose-200">{title}</h3>
        <p className="text-xs text-rose-300/80 mt-1">{message}</p>
      </div>
    </div>
    {onRetry && (
      <button
        onClick={onRetry}
        className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold bg-rose-500/15 hover:bg-rose-500/25 text-rose-200 border border-rose-500/30 transition self-start sm:self-center"
      >
        <RefreshCw className="w-3.5 h-3.5" />
        Retry
      </button>
    )}
  </div>
);

export const EmptyPanel: React.FC<{
  title?: string;
  message: string;
}> = ({ title = 'No records available', message }) => (
  <div className="flex flex-col items-center justify-center min-h-[220px] bg-slate-900/40 border border-slate-800/70 rounded-2xl p-8 text-center">
    <Inbox className="w-8 h-8 text-slate-500 mb-2" />
    <h3 className="text-sm font-semibold text-slate-200">{title}</h3>
    <p className="text-xs text-slate-400 mt-1 max-w-md">{message}</p>
  </div>
);
