import { describe, expect, it } from 'vitest';
import { localizeKnown, localizeKnownList, localizeReason } from './localize';

describe('localize helpers', () => {
  it('translates known backend prose for zh and passes unknown/en through', () => {
    expect(localizeKnown('Weekly cross-sectional signal correlation over 2016–2025.', 'zh')).toBe('2016–2025 周度横截面信号相关性。');
    expect(localizeKnown('some unknown data text', 'zh')).toBe('some unknown data text');
    expect(localizeKnown('Weekly cross-sectional signal correlation over 2016–2025.', 'en')).toContain('Weekly');
    expect(localizeKnownList(['done', 'partial'], 'zh')).toEqual(['已完成', '部分完成']);
  });
  it('localizes readiness reason patterns and cleans python lists', () => {
    expect(localizeReason('no stock_bars rows for 2026-12-30; latest 2026-12-29', 'zh')).toBe('2026-12-30 无 stock_bars 数据；最新日期为 2026-12-29');
    expect(localizeReason("required data not yet available for 2026-12-30: ['stock_bars', 'index_bars']; stock_latest=2026-12-29, index_latest=2026-12-29", 'zh')).toContain('所需数据尚未可用：stock_bars, index_bars');
    expect(localizeReason('no index_bars rows for 2026-12-30; latest warehouse bar 2026-12-29; publication window still open', 'zh')).toContain('发布时间窗口仍开放');
    expect(localizeReason('ex-date 2026-12-30 dividend symbols missing adj_factor: 000688, 000833', 'zh')).toContain('有 2 只分红股票缺少复权因子');
    expect(localizeReason("required data not yet available for 2026-12-30: ['stock_bars']; stock_latest=2026-12-29, index_latest=2026-12-29", 'en')).toContain('stock_bars');
  });
});
