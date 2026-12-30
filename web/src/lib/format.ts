export const DASH = '—';

export function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

function normalizeZero(v: number, digits: number): number {
  return Math.abs(v) < 0.5 * 10 ** -digits ? 0 : v;
}

export function fmtMoney(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  const n = normalizeZero(v, digits);
  const sign = n < 0 ? '-' : '';
  const abs = Math.abs(n);
  return `${sign}¥${abs.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function fmtSignedMoney(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  const n = normalizeZero(v, digits);
  const sign = n > 0 ? '+' : n < 0 ? '-' : '';
  return `${sign}¥${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function fmtCompactMoney(v: unknown, lang: 'zh' | 'en' = 'zh', digits = 2): string {
  if (!isNum(v)) return DASH;
  if (lang === 'zh') {
    const abs = Math.abs(v);
    const sign = v < 0 ? '-' : '';
    if (abs >= 1e8) return `${sign}¥${(abs / 1e8).toFixed(digits)}亿`;
    if (abs >= 1e4) return `${sign}¥${(abs / 1e4).toFixed(digits)}万`;
    return fmtMoney(v, digits);
  }
  const abs = Math.abs(v);
  const sign = v < 0 ? '-' : '';
  if (abs >= 1e9) return `${sign}¥${(abs / 1e9).toFixed(digits)}B`;
  if (abs >= 1e6) return `${sign}¥${(abs / 1e6).toFixed(digits)}M`;
  if (abs >= 1e3) return `${sign}¥${(abs / 1e3).toFixed(digits)}K`;
  return fmtMoney(v, digits);
}

export function fmtWan(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  return `${(v / 10000).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}万`;
}

export function fmtPctAbs(v: unknown, digits = 2): string {
  if (!isNum(v)) return DASH;
  return `${(Math.abs(v) * 100).toFixed(digits)}%`;
}

export function fmtPct(v: unknown, digits = 2, signed = true): string {
  if (!isNum(v)) return DASH;
  const pct = v * 100;
  const rounded = Number(pct.toFixed(digits));
  if (rounded === 0) return `${(0).toFixed(digits)}%`;
  const sign = rounded > 0 ? (signed ? '+' : '') : '-';
  return `${sign}${Math.abs(rounded).toFixed(digits)}%`;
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

export function parseInstant(v: unknown): Date | null {
  if (v === null || v === undefined || v === '') return null;
  let iso = String(v).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
    iso = `${iso}T00:00:00Z`;
  } else {
    iso = iso.replace(' ', 'T');
    // Warehouse/API timestamps without an explicit zone are UTC (API spec: UTC ISO-8601).
    // Treat naive timestamps as UTC instead of browser-local so Asia/Shanghai display is correct.
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(iso)) iso = `${iso}Z`;
  }
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function fmtDateTime(v: unknown, timeZone = 'Asia/Shanghai'): string {
  if (!v) return DASH;
  const s = String(v);
  const d = parseInstant(s);
  if (!d) return s.slice(0, 19).replace('T', ' ');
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
  const d = parseInstant(s);
  if (!d) return s;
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

export function quantileLabel(g: unknown): string {
  if (isNum(g)) return `Q${g}`;
  if (typeof g === 'string' && g.trim() !== '') return g.startsWith('Q') ? g : `Q${g}`;
  return DASH;
}

export function shortRunId(id: unknown, head = 24, tail = 8): string {
  if (!id) return DASH;
  const s = String(id);
  if (s.length <= head + tail + 1) return s;
  return `${s.slice(0, head)}…${s.slice(-tail)}`;
}

export function compactLevels(levels: unknown): string {
  if (!Array.isArray(levels) || levels.length === 0) return DASH;
  const nums = levels.map((l) => Number(String(l).replace(/^L/i, ''))).filter((n) => Number.isFinite(n)).sort((a, b) => a - b);
  if (!nums.length) return levels.join(', ');
  const ranges: string[] = [];
  let start = nums[0];
  let prev = nums[0];
  for (let i = 1; i < nums.length; i += 1) {
    if (nums[i] === prev + 1) {
      prev = nums[i];
    } else {
      ranges.push(start === prev ? `L${start}` : `L${start}–L${prev}`);
      start = nums[i];
      prev = nums[i];
    }
  }
  ranges.push(start === prev ? `L${start}` : `L${start}–L${prev}`);
  return ranges.join(', ');
}

export function fmtP(v: unknown): string {
  if (!isNum(v)) return DASH;
  if (Math.abs(v) < 1e-6) return '< 0.000001';
  return v.toLocaleString('en-US', { minimumFractionDigits: 6, maximumFractionDigits: 6 });
}
