import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Download, Filter, Search } from 'lucide-react';
import { useApiQuery, useDebounced } from '../../api/hooks';
import { apiDownload } from '../../api/client';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { Badge, Button, EmptyState, ErrorState, InfoNote, Input, Panel, Pagination, Select, StatusBadge } from '../../components/ui';
import { useT } from '../../i18n';
import { downloadResponse } from '../../lib/csv';
import { DASH, fmtMoney, fmtPct, fmtSignedMoney, fmtWeight, toneClass } from '../../lib/format';
import { useAppState } from '../../state/AppState';

export default function PositionsTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const navigate = useNavigate();
  const { mode, replayWindow } = useAppState();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 300);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exportNotice, setExportNotice] = useState<string | null>(null);
  const limit = 50;
  const offset = Number(filters.offset || 0) || 0;
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const params = {
    account_id: filters.account || undefined,
    q: qDeb || undefined,
    industry: filters.industry || undefined,
    profit: filters.profit || undefined,
    valuation_status: filters.valuation || undefined,
    frozen: filters.frozen === '1' ? 'true' : undefined,
    sort: filters.sort || 'account_id',
    limit,
    offset,
  };
  const { data, isLoading, error, refetch, isFetching } = useApiQuery<any>('positions', '/positions', params, { keepPrevious: true });
  const facetAccounts = data?.facets?.accounts as string[] | undefined;
  const facetIndustries = data?.facets?.industries as string[] | undefined;
  const accountOptions: { id: string; label: string }[] = (accountsRes.data?.items || []).map((a: any) => ({ id: a.account_id, label: `${a.account_id} · ${a.strategy_id}` }));

  const onExport = async () => {
    setExporting(true);
    setExportError(null);
    setExportNotice(null);
    try {
      // Backend CSV export ignores JSON pagination and enforces a fixed safe row cap (10,000).
      const { limit: _limit, offset: _offset, ...exportFilters } = params;
      const res = await apiDownload('/positions', { ...exportFilters, format: 'csv' }, { modeOverride: { mode, replayWindow } });
      const truncated = res.headers.get('X-Export-Truncated') === 'true';
      const rows = res.headers.get('X-Export-Rows');
      const cap = res.headers.get('X-Export-Row-Cap');
      await downloadResponse(res, `positions_${mode}.csv`);
      setExportNotice(truncated ? t('paper.exportTruncated', { cap: cap || '10000' }) : t('paper.exportDone', { n: rows || DASH }));
    } catch (e: any) {
      setExportError(e?.message || String(e));
    } finally {
      setExporting(false);
    }
  };

  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'account_id', header: t('common.account'), cell: (r) => <span className="mono">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'symbol', header: t('common.symbol'), cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'name', header: t('common.name'), cell: (r) => <span className="truncate max-w-[110px] inline-block align-bottom" title={r.name}>{r.name || DASH}</span>, accessor: (r) => r.name, width: 96 },
    { key: 'industry', header: t('paper.industry'), cell: (r) => <span className="text-muted block truncate max-w-[120px]" title={r.industry || ''}>{r.industry || DASH}</span>, accessor: (r) => r.industry, width: 128 },
    { key: 'total_quantity', header: t('paper.quantity'), align: 'right', cell: (r) => <span className="num">{r.total_quantity.toLocaleString()}</span>, accessor: (r) => r.total_quantity },
    { key: 'available_quantity', header: t('paper.availableQty'), align: 'right', cell: (r) => <span className="num">{r.available_quantity.toLocaleString()}</span>, accessor: (r) => r.available_quantity },
    { key: 'frozen_quantity', header: t('paper.frozenQty'), align: 'right', cell: (r) => r.frozen_quantity > 0 ? <Badge variant="warn">{r.frozen_quantity.toLocaleString()}</Badge> : <span className="num text-muted">0</span>, accessor: (r) => r.frozen_quantity },
    { key: 'average_cost_cny', header: t('paper.avgCost'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.average_cost_cny)}</span>, accessor: (r) => r.average_cost_cny },
    { key: 'last_price_cny', header: t('paper.lastPrice'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.last_price_cny)}</span>, accessor: (r) => r.last_price_cny },
    { key: 'market_value_cny', header: t('paper.marketValue'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.market_value_cny)}</span>, accessor: (r) => r.market_value_cny },
    { key: 'actual_weight', header: t('paper.actualWeight'), align: 'right', cell: (r) => <span className="num">{fmtWeight(r.actual_weight)}</span>, accessor: (r) => r.actual_weight },
    { key: 'unrealized_pnl_cny', header: t('paper.unrealizedPnl'), align: 'right', cell: (r) => <span className={`num ${toneClass(r.unrealized_pnl_cny)}`}>{fmtSignedMoney(r.unrealized_pnl_cny)}</span>, accessor: (r) => r.unrealized_pnl_cny },
    { key: 'unrealized_pnl_pct', header: t('paper.unrealizedPnlPct'), align: 'right', cell: (r) => <span className={`num ${toneClass(r.unrealized_pnl_pct)}`}>{fmtPct(r.unrealized_pnl_pct)}</span>, accessor: (r) => r.unrealized_pnl_pct },
    { key: 'holding_days', header: t('paper.holdingDays'), align: 'right', cell: (r) => <span className="num">{r.holding_days}</span>, accessor: (r) => r.holding_days },
    { key: 'valuation_status', header: t('paper.valuationStatus'), cell: (r) => <StatusBadge status={r.valuation_status === 'LIVE_PRICE' ? 'ACTIVE' : r.valuation_status === 'STALE_PRICE' ? 'WARNING' : 'FAILED'} label={r.valuation_status} />, accessor: (r) => r.valuation_status },
    { key: 'stale_days', header: t('paper.staleDays'), align: 'right', cell: (r) => <span className="num">{r.stale_days}</span>, accessor: (r) => r.stale_days },
  ], [t]);

  const summary = data?.summary;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Filter size={13} className="text-muted" />
          <Select className="!h-7 !text-[12px]" value={filters.account || ''} onChange={(e) => update({ account: e.target.value || null, offset: null })} aria-label={t('common.account')}>
            <option value="">{t('paper.allAccounts')}</option>
            {(facetAccounts && facetAccounts.length ? facetAccounts : accountOptions.map((o) => o.id)).map((id) => <option key={id} value={id}>{accountOptions.find((o) => o.id === id)?.label || id}</option>)}
          </Select>
          <div className="relative">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
            <Input className="!h-7 !text-[12px] pl-7 w-[180px]" placeholder={t('paper.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} aria-label={t('common.searchLabel')} />
          </div>
          <Select className="!h-7 !text-[12px]" value={filters.industry || ''} onChange={(e) => update({ industry: e.target.value || null, offset: null })} aria-label={t('paper.industry')}>
            <option value="">{t('paper.allIndustries')}</option>
            {(facetIndustries || []).map((i) => <option key={i} value={i}>{i}</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.profit || ''} onChange={(e) => update({ profit: e.target.value || null, offset: null })} aria-label={t('paper.profit')}>
            <option value="">{t('paper.profit')}: {t('common.all')}</option>
            <option value="positive">{t('paper.positive')}</option>
            <option value="negative">{t('paper.negative')}</option>
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.valuation || ''} onChange={(e) => update({ valuation: e.target.value || null, offset: null })} aria-label={t('paper.valuationStatus')}>
            <option value="">{t('paper.valuationStatus')}: {t('common.all')}</option>
            <option value="LIVE_PRICE">LIVE_PRICE</option>
            <option value="STALE_PRICE">STALE_PRICE</option>
            <option value="MISSING_PRICE">MISSING_PRICE</option>
          </Select>
          <label className="inline-flex items-center gap-1.5 text-[12px] text-muted cursor-pointer select-none">
            <input type="checkbox" checked={filters.frozen === '1'} onChange={(e) => update({ frozen: e.target.checked ? '1' : null, offset: null })} /> {t('paper.frozen')}
          </label>
          <div className="flex-1" />
          <Button size="sm" onClick={onExport} disabled={exporting || !data?.total} title={t('common.exportCsv')}>
            <Download size={12} /> {t('common.exportCsv')}
          </Button>
        </div>
        {exportError && (
          <div role="alert" className="mx-3.5 mt-2 rounded border border-danger/40 bg-danger/5 px-3 py-2 text-[12px] text-danger">
            {t('paper.exportFailed')}: {exportError}
          </div>
        )}
        {exportNotice && (
          <div role="status" className="mx-3.5 mt-2 rounded border border-border bg-surface2 px-3 py-2 text-[12px] text-muted">{exportNotice}</div>
        )}
        {summary && data?.total > 0 && (
          <div className="flex flex-wrap gap-x-5 gap-y-1 px-3.5 py-2 border-b border-border text-[11.5px] text-muted">
            <span>{t('paper.marketValue')}: <span className="mono text-ink">{fmtMoney(summary.total_market_value_cny)}</span></span>
            <span>{t('paper.unrealizedPnl')}: <span className={`mono ${toneClass(summary.total_unrealized_pnl_cny)}`}>{fmtSignedMoney(summary.total_unrealized_pnl_cny)}</span></span>
            <span>{t('paper.positive')}: <span className="mono text-up">{summary.n_positive}</span></span>
            <span>{t('paper.negative')}: <span className="mono text-down">{summary.n_negative}</span></span>
            <span>{t('paper.frozen')}: <span className="mono text-ink">{summary.n_frozen}</span></span>
            <span>{t('paper.staleValuation')}: <span className="mono text-ink">{summary.n_stale}</span></span>
            <span>{t('common.of')} <span className="mono text-ink">{data.total}</span> {t('common.rows')}</span>
          </div>
        )}
        {error ? (
          <ErrorState error={error} onRetry={() => refetch()} />
        ) : data && data.available === false ? (
          <EmptyState title={t('errors.loadFailed')} hint={data.reason || ''} />
        ) : data && data.total === 0 && !isLoading ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} action={<Button size="sm" onClick={() => navigate('/paper?tab=accounts')}>{t('paper.accounts')}</Button>} />
        ) : (
          <>
            <DataTable columns={columns} rows={data?.items || []} rowKey={(r) => `${r.account_id}-${r.symbol}`} loading={isLoading} maxHeight={560} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <InfoNote>{t('common.nullHint')} · {t('common.readOnly')} · {isFetching ? t('common.loading') : data?.data_mode}</InfoNote>
    </div>
  );
}
