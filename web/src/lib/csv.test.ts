import { describe, expect, it } from 'vitest';
import { rowsToCsv } from './csv';

describe('csv export', () => {
  it('renders header and escaped cells with BOM', () => {
    const csv = rowsToCsv([{ symbol: '000001', name: '平安,银行', pnl: -1.5 }], [
      { key: 'symbol', label: 'symbol' },
      { key: 'name', label: 'name' },
      { key: 'pnl', label: 'pnl' },
    ]);
    expect(csv.startsWith('\uFEFF')).toBe(true);
    expect(csv).toContain('symbol,name,pnl');
    expect(csv).toContain('000001,"平安,银行",-1.5');
  });
  it('guards against spreadsheet formula injection', () => {
    const csv = rowsToCsv([{ v: '=IMPORTXML("x")' }], [{ key: 'v', label: 'v' }]);
    expect(csv).toContain("'=IMPORTXML");
  });
});
