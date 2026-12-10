import React from 'react';
import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';
import { AlertCircle, Loader2 } from 'lucide-react';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function Panel({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'bg-[#172338] border border-slate-400/15 rounded-xl p-5 shadow-sm',
        className
      )}
    >
      {children}
    </div>
  );
}

export function PanelHeader({
  title,
  subtitle,
  action,
  kicker,
}: {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  kicker?: string;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4 mb-4">
      <div>
        {kicker && (
          <p className="text-xs font-medium text-teal-400 mb-1 tracking-wide">{kicker}</p>
        )}
        <h2 className="text-base font-semibold text-slate-100 leading-snug">{title}</h2>
        {subtitle && <p className="text-xs text-slate-400 mt-1 max-w-2xl">{subtitle}</p>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

export function Button({
  children,
  variant = 'primary',
  size = 'md',
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'sm' | 'md';
}) {
  const styles = {
    primary: 'bg-teal-500 hover:bg-teal-400 text-slate-950 font-semibold',
    secondary:
      'bg-[#1E2D47] hover:bg-[#263858] text-slate-100 border border-slate-400/20 font-medium',
    ghost: 'hover:bg-slate-800/70 text-slate-300 hover:text-slate-100 font-medium',
    danger: 'bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30 font-medium',
  };
  const sizes = {
    sm: 'px-3 py-1.5 text-xs',
    md: 'px-4 py-2 text-sm',
  };
  return (
    <button
      className={cn(
        'inline-flex items-center justify-center gap-2 rounded-lg transition-colors whitespace-nowrap shrink-0 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer focus-visible:outline-2 focus-visible:outline-teal-400',
        styles[variant],
        sizes[size],
        className
      )}
      {...props}
    >
      {children}
    </button>
  );
}

export function Select({
  className,
  children,
  ...props
}: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={cn(
        'bg-[#0F192B] border border-slate-400/20 rounded-lg px-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-teal-400 transition-colors',
        className
      )}
      {...props}
    >
      {children}
    </select>
  );
}

export function Input({
  className,
  ...props
}: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        'bg-[#0F192B] border border-slate-400/20 rounded-lg px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-teal-400 transition-colors',
        className
      )}
      {...props}
    />
  );
}

export function KpiMetric({
  label,
  value,
  meta,
  accent = 'default',
}: {
  label: string;
  value: string | number;
  meta?: string;
  accent?: 'default' | 'teal' | 'sky' | 'amber';
}) {
  const accentColor = {
    default: 'text-slate-100',
    teal: 'text-teal-400',
    sky: 'text-sky-400',
    amber: 'text-amber-400',
  }[accent];
  return (
    <div className="bg-[#172338] border border-slate-400/15 rounded-xl p-4">
      <div className="text-xs text-slate-400 mb-1.5">{label}</div>
      <div className={cn('text-2xl font-bold font-mono tabular-nums', accentColor)}>
        {value}
      </div>
      {meta && <div className="text-xs text-slate-400 mt-1.5 truncate">{meta}</div>}
    </div>
  );
}

export function LoadingState({ message = 'Loading transit analytics...' }: { message?: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-slate-400 gap-3">
      <Loader2 className="w-6 h-6 animate-spin text-teal-400" />
      <p className="text-sm">{message}</p>
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <Panel className="border-rose-500/30">
      <div className="flex items-start gap-3">
        <AlertCircle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
        <div className="flex-1">
          <h3 className="text-sm font-semibold text-rose-300">Unable to load view</h3>
          <p className="text-xs text-slate-300 mt-1">{message}</p>
          {onRetry && (
            <Button variant="secondary" size="sm" onClick={onRetry} className="mt-3">
              Retry Request
            </Button>
          )}
        </div>
      </div>
    </Panel>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <Panel className="text-center py-12">
      <h3 className="text-base font-semibold text-slate-200">{title}</h3>
      <p className="text-sm text-slate-400 mt-1.5 max-w-md mx-auto">{description}</p>
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </Panel>
  );
}
