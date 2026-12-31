import clsx from 'clsx';
import {
  AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, CircleDashed, Clock3, Info, Loader2,
  RefreshCw, X, XCircle,
} from 'lucide-react';
import { useEffect, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react';
import { useT } from '../i18n';
import { ApiError } from '../api/client';
import { DASH, fmtPct } from '../lib/format';

export function Button({
  variant = 'default', size = 'md', className, children, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'default' | 'primary' | 'ghost' | 'danger'; size?: 'sm' | 'md' }) {
  return (
    <button
      type="button"
      className={clsx(
        'btn',
        variant === 'primary' && 'btn-primary',
        variant === 'ghost' && 'btn-ghost',
        variant === 'danger' && 'text-danger border-danger/40 hover:bg-danger/5',
        size === 'sm' && 'btn-sm',
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}

export function Badge({ children, variant = 'neutral', className, title }: { children: ReactNode; variant?: 'neutral' | 'blue' | 'up' | 'down' | 'warn' | 'danger' | 'ok'; className?: string; title?: string }) {
  const map = {
    neutral: 'badge-neutral', blue: 'badge-blue', up: 'badge-up', down: 'badge-down',
    warn: 'badge-warn', danger: 'badge-danger', ok: 'badge-ok',
  } as const;
  return <span title={title} className={clsx('badge', map[variant], className)}>{children}</span>;
}

const STATUS_VARIANT: Record<string, 'neutral' | 'blue' | 'up' | 'down' | 'warn' | 'danger' | 'ok'> = {
  SUCCESS: 'ok', COMPLETED: 'ok', COMPLETED_WITH_WARNINGS: 'warn', DEGRADED: 'warn', PASS: 'ok', HEALTHY: 'ok', READY: 'ok',
  ACTIVE: 'ok', NORMAL: 'ok', EVALUATED: 'ok', SUPPORTED: 'ok', CONFIRMED: 'ok', FILLED: 'ok', RECONCILED: 'ok', INSTALLED: 'warn',
  CONSISTENT: 'ok', SOURCE_AHEAD: 'warn', RESTART_REQUIRED: 'warn', FRONTEND_OUTDATED: 'warn', MIXED_VERSION_RISK: 'danger',
  INSTALLED_ENABLED: 'ok', INSTALLED_DISABLED: 'warn', INSTALLED_NOT_LOADED: 'warn', NOT_ENABLED: 'neutral', RESOLVED: 'ok', FROZEN: 'neutral',
  PARTIALLY_EVALUATED: 'warn', MISSED: 'warn', BACKFILLED: 'neutral', TRUE_PROSPECTIVE: 'blue',
  RUNNING: 'blue', PENDING: 'neutral', PENDING_START: 'neutral', WAITING: 'warn', WAITING_FOR_DATA: 'warn',
  WAITING_FOR_PROVIDER: 'warn', SKIPPED: 'neutral', DRAFT: 'neutral', OPEN: 'blue', RESEARCHED: 'blue', PENDING_CONFIRMATION: 'warn',
  PARTIAL: 'warn', PARTIALLY_FILLED: 'warn', DEFERRED: 'warn', WARNING: 'warn', ALERT: 'warn', NOT_INSTALLED: 'neutral',
  INSUFFICIENT_DATA: 'warn', INCONCLUSIVE: 'warn', UNKNOWN: 'neutral',
  WAITING_FOR_USER: 'warn', WAITING_FOR_TOOL: 'blue', CANCELLING: 'warn', STARTING: 'blue', QUEUED: 'neutral',
  SUCCEEDED: 'ok', INTERRUPTED: 'warn',
  FAILED: 'danger', FAIL: 'danger', BLOCKED: 'danger', RECONCILIATION_BLOCKED: 'danger', REJECTED: 'danger', CANCELLED: 'neutral',
  INVALID: 'danger', NOT_VALIDATED: 'neutral', NOT_FULL_PARITY: 'warn', NOT_RUN: 'neutral',
};

const STATUS_GLYPH: Record<string, string> = {
  SUCCESS: '✓', COMPLETED: '✓', PASS: '✓', HEALTHY: '✓', READY: '✓', ACTIVE: '●', NORMAL: '✓', EVALUATED: '✓', SUPPORTED: '✓', CONFIRMED: '✓', FILLED: '✓',
  FAILED: '✕', FAIL: '✕', BLOCKED: '✕', REJECTED: '✕', INVALID: '✕', RECONCILIATION_BLOCKED: '✕',
  RUNNING: '◐', WAITING: '◷', WAITING_FOR_DATA: '◷', WAITING_FOR_PROVIDER: '◷', PENDING: '○', PENDING_START: '○', SKIPPED: '–',
  WARNING: '!', DEGRADED: '!', ALERT: '!', PARTIAL: '!', COMPLETED_WITH_WARNINGS: '!', PARTIALLY_FILLED: '!', DEFERRED: '!',
  INSUFFICIENT_DATA: '?', INCONCLUSIVE: '?', PENDING_CONFIRMATION: '?', OPEN: '○', DRAFT: '○', NOT_INSTALLED: '–',
  WAITING_FOR_USER: '◷', WAITING_FOR_TOOL: '◐', CANCELLING: '◷', STARTING: '◐', QUEUED: '○', SUCCEEDED: '✓', INTERRUPTED: '!',
};

export function StatusBadge({ status, label, className, reason }: { status?: string | null; label?: string; className?: string; reason?: string | null }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLSpanElement | null>(null);
  const popRef = useRef<HTMLSpanElement | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const a = anchorRef.current?.getBoundingClientRect();
      if (!a) return;
      const vw = window.innerWidth || 1440;
      const vh = window.innerHeight || 900;
      const w = Math.min(340, Math.max(200, vw - 24));
      const h = popRef.current?.offsetHeight || 120;
      const left = Math.max(12, Math.min(a.left, vw - w - 12));
      let top = a.bottom + 4;
      if (top + h > vh - 8) top = Math.max(8, a.top - h - 4);
      setPos({ left, top });
    };
    place();
    const onKey = (ev: KeyboardEvent) => { if (ev.key === 'Escape') setOpen(false); };
    const onDown = (ev: MouseEvent) => {
      if (anchorRef.current && ev.target instanceof Node && !anchorRef.current.contains(ev.target)) setOpen(false);
    };
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onDown);
    };
  }, [open]);
  const raw = String(status || 'UNKNOWN');
  const variant = STATUS_VARIANT[raw] ?? 'neutral';
  const glyph = STATUS_GLYPH[raw] ?? '·';
  const translated = t(`status.${raw}`);
  const finalText = label ?? (translated === `status.${raw}` ? raw : translated);
  const content = (
    <>
      <span aria-hidden="true" className="text-[10px] leading-none">{glyph}</span>
      <span className="font-sans">{finalText}</span>
    </>
  );
  if (!reason) {
    return (
      <Badge variant={variant} className={clsx('font-mono text-[10.5px]', className)} title={raw}>
        {content}
      </Badge>
    );
  }
  const toggle = (e: any) => {
    e?.stopPropagation?.();
    setOpen((v) => !v);
  };
  return (
    <span ref={anchorRef} className="relative inline-flex items-center align-middle" data-testid="status-badge-clickable">
      <span
        role="button"
        tabIndex={0}
        aria-expanded={open}
        aria-label={`${finalText} — ${t('ops.clickForReason')}`}
        title={`${raw} · ${t('ops.clickForReason')}`}
        onClick={toggle}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            e.stopPropagation();
            setOpen((v) => !v);
          } else if (e.key === 'Escape') {
            setOpen(false);
          }
        }}
        className={clsx('badge font-mono text-[10.5px] cursor-pointer select-none focus:outline-none focus:ring-2 focus:ring-brand/40', {
          'badge-neutral': variant === 'neutral', 'badge-blue': variant === 'blue', 'badge-up': variant === 'up', 'badge-down': variant === 'down',
          'badge-warn': variant === 'warn', 'badge-danger': variant === 'danger', 'badge-ok': variant === 'ok',
        }, className)}
      >
        {content}
      </span>
      {open && (
        <span
          ref={popRef}
          role="dialog"
          aria-label={t('ops.reasonDetail')}
          data-testid="status-reason-popover"
          style={{ position: 'fixed', left: pos?.left ?? 12, top: pos?.top ?? 0, width: 'min(340px, calc(100vw - 24px))', visibility: pos ? 'visible' : 'hidden' }}
          className="z-[90] rounded-md border border-border bg-surface p-2.5 shadow-lg text-left whitespace-normal normal-case font-sans text-[11.5px] leading-[18px] text-ink cursor-default"
          onClick={(e) => e.stopPropagation()}
        >
          <span className="flex items-center justify-between gap-2 mb-1">
            <span className="text-[10.5px] font-semibold uppercase tracking-wide text-muted">{t('ops.reasonDetail')} · <span className="font-mono">{raw}</span></span>
            <button type="button" className="btn btn-ghost btn-sm !h-5 !px-1 text-[10.5px]" onClick={(e) => { e.stopPropagation(); setOpen(false); }} aria-label={t('common.close')}>×</button>
          </span>
          <span className="block break-words text-ink">{reason}</span>
        </span>
      )}
    </span>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx('animate-spin', className)} size={16} />;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx('skeleton', className)} />;
}

export function LoadingPanel({ rows = 4, height }: { rows?: number; height?: number }) {
  const t = useT();
  return (
    <div className="panel p-4" style={height ? { minHeight: height } : undefined} aria-busy="true" aria-label={t('common.loading')}>
      <div className="flex items-center gap-2 text-[12px] text-muted mb-3"><Spinner /> {t('common.loading')}</div>
      <div className="space-y-2">
        {Array.from({ length: rows }).map((_, i) => (
          <Skeleton key={i} className={clsx('h-5', i === 0 ? 'w-1/3' : i % 2 ? 'w-full' : 'w-4/5')} />
        ))}
      </div>
    </div>
  );
}

export function EmptyState({ title, hint, icon, action, className }: { title: string; hint?: string; icon?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={clsx('flex flex-col items-center justify-center gap-1.5 py-10 px-4 text-center', className)}>
      <div className="text-muted mb-1">{icon ?? <CircleDashed size={22} />}</div>
      <div className="text-[13px] font-medium text-ink">{title}</div>
      {hint && <div className="text-[12px] text-muted max-w-lg leading-5">{hint}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry, className }: { error: unknown; onRetry?: () => void; className?: string }) {
  const t = useT();
  let message = t('errors.loadFailed');
  let code = '';
  if (error instanceof ApiError) {
    message = error.code === 'network_error' ? t('errors.network') : error.code === 'timeout' ? t('errors.timeout') : error.message;
    code = `${error.status || ''} ${error.code}`.trim();
  } else if (error instanceof Error) {
    message = error.message;
  }
  return (
    <div className={clsx('flex flex-col items-center justify-center gap-1.5 py-9 px-4 text-center text-danger', className)} role="alert">
      <AlertTriangle size={20} />
      <div className="text-[13px] font-medium">{t('errors.loadFailed')}</div>
      <div className="text-[12px] text-muted max-w-md break-words">{message}</div>
      {code && <div className="text-[11px] mono text-muted">{code}</div>}
      {onRetry && (
        <Button size="sm" className="mt-2" onClick={onRetry}><RefreshCw size={12} /> {t('common.retry')}</Button>
      )}
    </div>
  );
}

export function Panel({
  title, subtitle, actions, children, className, bodyClassName, noPadding,
}: { title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClassName?: string; noPadding?: boolean }) {
  return (
    <section className={clsx('panel flex flex-col min-w-0', className)}>
      {(title || actions) && (
        <header className="panel-header flex-wrap items-start">
          <div className="min-w-[160px] flex-1">
            <div className="panel-title">{title}</div>
            {subtitle && <div className="text-[11.5px] text-muted mt-0.5 truncate" title={typeof subtitle === 'string' ? subtitle : undefined}>{subtitle}</div>}
          </div>
          {actions && <div className="flex items-center gap-1.5 flex-wrap min-w-0">{actions}</div>}
        </header>
      )}
      <div className={clsx('min-w-0', noPadding ? '' : 'p-3.5', bodyClassName)}>{children}</div>
    </section>
  );
}

export function Kpi({ label, value, sub, tone, hint, icon, className }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string; hint?: string; icon?: ReactNode; className?: string }) {
  return (
    <div className={clsx('px-3.5 py-3 min-w-0', className)} title={hint}>
      <div className="flex items-start justify-between gap-1 text-[11.5px] leading-4 text-muted">
        <span className="line-clamp-2 break-words" title={label}>{label}</span>
        {icon && <span className="text-muted/70 shrink-0">{icon}</span>}
      </div>
      <div className={clsx('kpi-value mt-1', tone)}>{value}</div>
      {sub && <div className="text-[11px] leading-4 text-muted mt-0.5 line-clamp-2" title={typeof sub === 'string' ? sub : undefined}>{sub}</div>}
    </div>
  );
}

export function Tabs({ items, value, onChange, className }: { items: { key: string; label: string; count?: number | null; icon?: ReactNode }[]; value: string; onChange: (key: string) => void; className?: string }) {
  return (
    <div className={clsx('flex items-center gap-0.5 border-b border-border overflow-x-auto', className)} role="tablist">
      {items.map((it) => (
        <button
          key={it.key}
          role="tab"
          aria-selected={value === it.key}
          className={clsx('tab', value === it.key && 'tab-active')}
          onClick={() => onChange(it.key)}
        >
          {it.icon}
          {it.label}
          {it.count !== undefined && it.count !== null && (
            <span className={clsx('ml-0.5 rounded px-1 text-[10.5px] mono', value === it.key ? 'bg-brandweak text-brand' : 'bg-surface2 text-muted')}>{it.count}</span>
          )}
        </button>
      ))}
    </div>
  );
}

export function Segmented<T extends string>({ options, value, onChange, className, size = 'md' }: { options: { value: T; label: string; icon?: ReactNode; disabled?: boolean }[]; value: T; onChange: (v: T) => void; className?: string; size?: 'sm' | 'md' }) {
  return (
    <div className={clsx('inline-flex items-center rounded-md border border-border bg-surface2 p-0.5', className)} role="group">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          disabled={o.disabled}
          title={o.disabled ? undefined : undefined}
          className={clsx(
            'inline-flex items-center gap-1 rounded px-2 font-medium transition-colors whitespace-nowrap disabled:opacity-40 disabled:cursor-not-allowed',
            size === 'sm' ? 'h-6 text-[11.5px]' : 'h-7 text-[12px]',
            value === o.value ? 'bg-surface text-ink shadow-sm border border-border' : 'text-muted hover:text-ink border border-transparent',
          )}
          aria-pressed={value === o.value}
        >
          {o.icon}{o.label}
        </button>
      ))}
    </div>
  );
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  const { className, ...rest } = props;
  return <input className={clsx('input', className)} {...rest} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={clsx('select', className)} {...rest}>{children}</select>;
}

export function Pagination({ page, onChange }: { page?: { limit: number; offset: number; total: number; has_more: boolean } | null; onChange: (offset: number) => void }) {
  const t = useT();
  if (!page || page.total <= page.limit) {
    return page ? <div className="flex items-center justify-end px-3 py-2 text-[11.5px] text-muted">{t('common.of')} {page.total} {t('common.rows')}</div> : null;
  }
  const cur = Math.floor(page.offset / page.limit) + 1;
  const totalPages = Math.max(1, Math.ceil(page.total / page.limit));
  return (
    <div className="flex items-center justify-end gap-2 px-3 py-2 text-[11.5px] text-muted">
      <span>{t('common.page')} {cur} / {totalPages} · {t('common.of')} {page.total} {t('common.rows')}</span>
      <Button size="sm" variant="ghost" disabled={page.offset <= 0} onClick={() => onChange(Math.max(0, page.offset - page.limit))} aria-label={t('common.prev')}>
        <ChevronLeft size={14} />
      </Button>
      <Button size="sm" variant="ghost" disabled={!page.has_more} onClick={() => onChange(page.offset + page.limit)} aria-label={t('common.next')}>
        <ChevronRight size={14} />
      </Button>
    </div>
  );
}

export function Drawer({ open, onClose, title, subtitle, children, width = 560, footer }: { open: boolean; onClose: () => void; title: ReactNode; subtitle?: ReactNode; children: ReactNode; width?: number; footer?: ReactNode }) {
  const t = useT();
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = prev; };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/35" onClick={onClose} />
      <div className="relative h-full bg-surface border-l border-border shadow-2xl flex flex-col max-w-[96vw]" style={{ width }}>
        <div className="flex items-start justify-between gap-3 px-4 py-3 border-b border-border shrink-0">
          <div className="min-w-0">
            <div className="text-[14px] font-semibold truncate">{title}</div>
            {subtitle && <div className="text-[11.5px] text-muted mt-0.5 truncate">{subtitle}</div>}
          </div>
          <button type="button" className="btn btn-ghost btn-sm -mr-1" onClick={onClose} aria-label={t('common.close')}><X size={16} /></button>
        </div>
        <div className="overflow-y-auto flex-1 px-4 py-3.5">{children}</div>
        {footer && <div className="border-t border-border px-4 py-2.5 flex justify-end gap-2 shrink-0">{footer}</div>}
      </div>
    </div>
  );
}

export function Modal({ open, onClose, title, children, width = 640 }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; width?: number }) {
  const t = useT();
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="relative w-full bg-surface border border-border rounded-lg shadow-2xl max-h-[88vh] flex flex-col" style={{ maxWidth: width }}>
        <div className="flex items-center justify-between px-4 py-3 border-b border-border">
          <div className="text-[14px] font-semibold">{title}</div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label={t('common.close')}><X size={16} /></button>
        </div>
        <div className="overflow-y-auto p-4">{children}</div>
      </div>
    </div>
  );
}

export function KeyValue({ label, children, className, mono }: { label: ReactNode; children: ReactNode; className?: string; mono?: boolean }) {
  return (
    <div className={clsx('min-w-0', className)}>
      <div className="kv-label">{label}</div>
      <div className={clsx('kv-value break-words', mono && 'font-mono text-[11.5px]')}>{children}</div>
    </div>
  );
}

export function InfoNote({ children, tone = 'muted', icon, className }: { children: ReactNode; tone?: 'muted' | 'warn' | 'danger' | 'blue'; icon?: ReactNode; className?: string }) {
  const styles = {
    muted: 'border-border bg-surface2 text-muted',
    warn: 'border-warn/30 bg-warn/5 text-warn',
    danger: 'border-danger/30 bg-danger/5 text-danger',
    blue: 'border-brand/25 bg-brandweak text-brand',
  } as const;
  return (
    <div className={clsx('flex items-start gap-1.5 rounded-md border px-2.5 py-1.5 text-[11.5px] leading-[18px]', styles[tone], className)}>
      <span className="mt-[1px] shrink-0">{icon ?? <Info size={13} />}</span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export function JsonBlock({ value, maxHeight = 260 }: { value: unknown; maxHeight?: number }) {
  return (
    <pre className="mono text-[11px] leading-[16px] bg-surface2 border border-border rounded p-2 overflow-auto whitespace-pre-wrap break-words" style={{ maxHeight }}>
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function ToneValue({ v }: { v: unknown }) {
  if (typeof v !== 'number' || !Number.isFinite(v)) return <span className="num text-muted">{DASH}</span>;
  const cls = v > 0 ? 'text-up' : v < 0 ? 'text-down' : 'text-muted';
  return <span className={clsx('num', cls)}>{v > 0 ? '▲ ' : v < 0 ? '▼ ' : ''}{fmtPct(v)}</span>;
}

export function SuccessIcon({ ok }: { ok: boolean | null | undefined }) {
  if (ok === true) return <CheckCircle2 size={14} className="text-ok inline" />;
  if (ok === false) return <XCircle size={14} className="text-danger inline" />;
  return <Clock3 size={14} className="text-muted inline" />;
}
