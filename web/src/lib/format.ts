export const DASH = '—';

export function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

export function fmtMoney(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  const sign = v < 0 ? '-' : '';
  const abs = Math.abs(v);
  return `${sign}¥${abs.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function fmtSignedMoney(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  const sign = v > 0 ? '+' : v < 0 ? '-' : '';
  return `${sign}¥${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function fmtWan(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  return `${(v / 10000).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}万`;
}

export function fmtPct(v: unknown, digits = 2, signed = true): string {
  if (!isNum(v)) return DASH;
  const pct = v * 100;
  const base = Math.abs(pct).toFixed(digits);
  if (pct === 0) return `${(0).toFixed(digits)}%`;
  const sign = pct > 0 ? (signed ? '+' : '') : '-';
  return `${sign}${base}%`;
}

export function fmtNav(v: unknown, digits = 6): string {
  if (!isNum(v)) return DASH;
  return v.toFixed(digits);
}

export function fmtX(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  return `${v.toFixed(digits)}x`;
}

export function fmtNum(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  return v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtInt(v: unknown): string {
  if (!isNum(v)) return DASH;
  return Math.round(v).toLocaleString('en-US');
}

export function fmtWeight(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtRatio(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  return v.toFixed(digits);
}

export function fmtBytes(v: unknown): string {
  if (!isNum(v)) return DASH;
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let n = v;
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i += 1;
  }
  return `${n.toFixed(i === 0 ? 0 : 2)} ${units[i]}`;
}

export function fmtDate(v: unknown): string {
  if (!v) return DASH;
  const s = String(v);
  const m = s.match(/^(\d{4}-\d{2}-\d{2})/);
  return m ? m[1] : s.slice(0, 10);
}

export function fmtDateTime(v: unknown, timeZone = 'Asia/Shanghai'): string {
  if (!v) return DASH;
  const s = String(v);
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s.slice(0, 19).replace('T', ' ');
  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
    }).formatToParts(d);
    const get = (t: string) => parts.find((p) => p.type === t)?.value ?? '';
    return `${get('year')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}:${get('second')}`;
  } catch {
    return s.slice(0, 19).replace('T', ' ');
  }
}

export function fmtTime(v: unknown): string {
  if (!v) return DASH;
  const s = String(v);
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  try {
    return new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(d);
  } catch {
    return s;
  }
}

export function fmtSeconds(v: unknown): string {
  if (!isNum(v)) return DASH;
  if (v < 1) return `${(v * 1000).toFixed(0)}ms`;
  if (v < 60) return `${v.toFixed(2)}s`;
  if (v < 3600) return `${Math.floor(v / 60)}m ${Math.round(v % 60)}s`;
  return `${(v / 3600).toFixed(2)}h`;
}

export function fmtHash(v: unknown, n = 12): string {
  if (!v) return DASH;
  const s = String(v);
  return s.length > n ? `${s.slice(0, n)}…` : s;
}

export function toneClass(v: unknown): string {
  if (!isNum(v) || v === 0) return 'text-muted';
  return v > 0 ? 'text-up' : 'text-down';
}

export function arrow(v: unknown): string {
  if (!isNum(v) || v === 0) return '';
  return v > 0 ? '▲' : '▼';
}

export function signedPctTone(v: unknown): { cls: string; text: string; arrow: string } {
  if (!isNum(v)) return { cls: 'text-muted', text: DASH, arrow: '' };
  return { cls: toneClass(v), text: fmtPct(v), arrow: arrow(v) };
}

export function titleNull(v: unknown, hint: string): string | undefined {
  return isNum(v) ? undefined : hint;
}

export function safeText(v: unknown, fallback = DASH): string {
  if (v === null || v === undefined || v === '') return fallback;
  return String(v);
}

export function toNumber(v: unknown): number | null {
  return isNum(v) ? v : null;
}
