import { describe, expect, it } from 'vitest';
import { DASH, arrow, fmtBytes, fmtDateTime, fmtMoney, fmtNav, fmtPct, fmtSignedMoney, fmtWan, fmtX, toneClass } from './format';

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
});
