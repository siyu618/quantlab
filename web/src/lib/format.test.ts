import { describe, expect, it } from 'vitest';
import { DASH, arrow, compactLevels, fmtBytes, fmtCompactMoney, fmtDateTime, fmtMoney, fmtNav, fmtP, fmtPct, fmtSignedMoney, fmtWan, fmtX, quantileLabel, shortRunId, toneClass } from './format';

describe('format utilities', () => {
  it('formats money with CNY and thousands separators', () => {
    expect(fmtMoney(1000000)).toBe('¥1,000,000.00');
    expect(fmtWan(1000000)).toBe('100.00万');
    expect(fmtSignedMoney(1234.5)).toBe('+¥1,234.50');
    expect(fmtSignedMoney(-1234.5)).toBe('-¥1,234.50');
  });
  it('never displays null/NaN/undefined as 0', () => {
    for (const fn of [fmtMoney, fmtWan, fmtSignedMoney, fmtPct, fmtNav, fmtX, fmtBytes] as const) {
      expect(fn(null)).toBe(DASH);
      expect(fn(undefined)).toBe(DASH);
      expect(fn(Number.NaN)).toBe(DASH);
      expect(fn(Number.POSITIVE_INFINITY)).toBe(DASH);
    }
  });
  it('distinguishes real zero returns from missing values', () => {
    expect(fmtPct(0)).toBe('0.00%');
    expect(fmtPct(null)).toBe(DASH);
  });
  it('formats signed returns with explicit sign and percent', () => {
    expect(fmtPct(0.1235)).toBe('+12.35%');
    expect(fmtPct(-0.0482)).toBe('-4.82%');
  });
  it('formats NAV with 6 decimals, turnover with x', () => {
    expect(fmtNav(1.123456)).toBe('1.123456');
    expect(fmtX(21.35)).toBe('21.35x');
  });
  it('formats dates/timestamps with market timezone conversion', () => {
    expect(fmtDateTime('2026-12-29T14:27:13Z')).toBe('2026-12-29 22:27:13');
    // naive UTC and explicit offsets normalize to Asia/Shanghai (never browser-local 14:54)
    expect(fmtDateTime('2026-12-30T14:54:00Z')).toBe('2026-12-30 22:54:00');
    expect(fmtDateTime('2026-12-30T14:54:00')).toBe('2026-12-30 22:54:00');
    expect(fmtDateTime('2026-12-30 14:54:00')).toBe('2026-12-30 22:54:00');
    expect(fmtDateTime('2026-12-30T14:54:00+00:00')).toBe('2026-12-30 22:54:00');
    expect(fmtDateTime('2026-12-30T22:54:00+08:00')).toBe('2026-12-30 22:54:00');
    expect(fmtDateTime('2026-12-30T23:30:00')).toBe('2026-12-31 07:30:00');
    expect(fmtDateTime(null)).toBe(DASH);
  });
  it('formats bytes', () => {
    expect(fmtBytes(1024)).toBe('1.00 KB');
    expect(fmtBytes(2478870150)).toBe('2.31 GB');
  });
  it('tone class and arrows include non-color cues', () => {
    expect(toneClass(0.01)).toBe('text-up');
    expect(toneClass(-0.01)).toBe('text-down');
    expect(toneClass(0)).toBe('text-muted');
    expect(toneClass(null)).toBe('text-muted');
    expect(arrow(0.01)).toBe('▲');
    expect(arrow(-0.01)).toBe('▼');
    expect(arrow(null)).toBe('');
  });
  it('normalizes negative zero and formats tiny p-values', () => {
    expect(fmtMoney(-0.0001)).toBe('¥0.00');
    expect(fmtSignedMoney(-0.0001)).toBe('¥0.00');
    expect(fmtPct(-0.000001)).toBe('0.00%');
    expect(fmtP(0)).toBe('< 0.000001');
    expect(fmtP(0.0000004)).toBe('< 0.000001');
    expect(fmtP(0.012345)).toBe('0.012345');
    expect(fmtP(null)).toBe(DASH);
  });
  it('formats quantile labels, compact levels, short run ids and compact money', () => {
    expect(quantileLabel(1)).toBe('Q1');
    expect(quantileLabel(10)).toBe('Q10');
    expect(quantileLabel(null)).toBe(DASH);
    expect(compactLevels(['L1', 'L2', 'L3', 'L5'])).toBe('L1–L3, L5');
    expect(compactLevels([])).toBe(DASH);
    expect(shortRunId('pf_reversal_20_20261229T120000Z_abcdef123456', 22, 10)).toBe('pf_reversal_20_2026122…cdef123456');
    expect(fmtCompactMoney(5960364.08, 'zh')).toBe('¥596.04万');
    expect(fmtCompactMoney(5960364.08, 'en')).toBe('¥5.96M');
    expect(fmtCompactMoney(null, 'en')).toBe(DASH);
  });
});
