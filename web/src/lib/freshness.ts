// Topbar freshness state mapping shared by Layout and unit tests.
export type FreshnessKey = 'fresh' | 'waiting' | 'degraded' | 'failed' | 'blocked' | 'unknown';

export interface FreshnessInfo {
  key: FreshnessKey;
  labelKey: string;
  cls: string;
  dot: string;
}

function normState(v: unknown): string {
  const s = String(v ?? '').trim().toUpperCase();
  if (!s) return 'UNKNOWN';
  if (s === 'READY' || s === 'HEALTHY') return 'HEALTHY';
  if (s === 'PARTIAL' || s === 'STALE' || s === 'DEGRADED') return 'DEGRADED';
  if (s === 'WAITING' || s === 'WAITING_FOR_DATA' || s === 'WAITING_FOR_PROVIDER') return 'WAITING';
  if (s === 'FAILED' || s === 'ERROR') return 'FAILED';
  if (s === 'BLOCKED') return 'BLOCKED';
  return 'UNKNOWN';
}

export function deriveFreshness(systemState: unknown, dataState?: unknown): FreshnessInfo {
  const sys = normState(systemState);
  const data = normState(dataState);
  if (sys === 'FAILED' || data === 'FAILED') return { key: 'failed', labelKey: 'common.freshnessFailed', cls: 'text-danger', dot: 'bg-danger' };
  if (sys === 'BLOCKED' || data === 'BLOCKED') return { key: 'blocked', labelKey: 'common.freshnessBlocked', cls: 'text-danger', dot: 'bg-danger' };
  if (sys === 'DEGRADED' || data === 'DEGRADED') return { key: 'degraded', labelKey: 'common.freshnessDegraded', cls: 'text-warn', dot: 'bg-warn' };
  if (sys === 'WAITING' || data === 'WAITING') return { key: 'waiting', labelKey: 'common.freshnessWaiting', cls: 'text-warn', dot: 'bg-warn' };
  if (sys === 'HEALTHY' && data === 'HEALTHY') return { key: 'fresh', labelKey: 'common.freshnessFresh', cls: 'text-ok', dot: 'bg-ok' };
  return { key: 'unknown', labelKey: 'common.freshnessUnknown', cls: 'text-muted', dot: 'bg-muted' };
}
