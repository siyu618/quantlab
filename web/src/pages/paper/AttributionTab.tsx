import { useMemo } from 'react';
import { useApiQuery } from '../../api/hooks';
import LazyChart from '../../charts/LazyChart';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { EmptyState, ErrorState, InfoNote, KeyValue, Panel, Select, StatusBadge } from '../../components/ui';
import { useI18n } from '../../i18n';
import { baseAxis, baseTooltip, useChartTheme } from '../../lib/chartTheme';
import { DASH, fmtMoney, fmtPct, fmtSignedMoney, toneClass } from '../../lib/format';
import { localizeKnown, localizeKnownList } from '../../lib/localize';

export default function AttributionTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const theme = useChartTheme();
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const account = filters.account || '';
  const { data, isLoading, error, refetch } = useApiQuery<any>('attribution', '/attribution', { account_id: account || undefined, date: filters.date || undefined });
  const latest = data?.latest;
  const decompositionKnown = !!latest && latest.decomposition_available !== false && latest.status !== 'NO_PRIOR_DAY';

  const historyOption = useMemo(() => {
    const h = data?.history || [];
    if (!h.length || !latest) return null;
    const keys = ['security_selection', 'market_return_contribution', 'transaction_cost', 'corporate_action', 'residual'];
    const names: Record<string, string> = {
      security_selection: t('paper.stockSelection'), market_return_contribution: t('paper.marketReturn'),
      transaction_cost: t('paper.feesC'), corporate_action: t('paper.corporateAction'), residual: t('paper.residual'),
    };
    const anyValues = h.some((r: any) => keys.some((k) => typeof r[k] === 'number'));
    if (!anyValues) return null;
    return {
      animation: false,
      grid: { left: 62, right: 12, top: 34, bottom: 26 },
      legend: { top: 0, right: 0, textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 12, itemHeight: 8 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => fmtSignedMoney(v) },
      xAxis: { type: 'category', data: h.map((r: any) => r.trading_date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v / 1000).toFixed(0)}k` } },
      series: keys.map((k, i) => ({ name: names[k], type: 'bar', stack: 'c', barMaxWidth: 18, data: h.map((r: any) => r[k]), itemStyle: { color: theme.palette[i % theme.palette.length] } })),
    };
  }, [data, latest, theme, t]);

  const perSymbolCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'symbol', header: t('common.symbol'), width: 60, cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'name', header: `${t('common.name')} / ${t('paper.industry')}`, width: 124, cell: (r) => (
      <div className="min-w-0 max-w-[118px]">
        <div className="truncate font-medium" title={r.name || ''}>{r.name || DASH}</div>
        <div className="text-muted text-[10.5px] truncate" title={r.industry || ''}>{r.industry || DASH}</div>
      </div>
    ), accessor: (r) => r.name },
    { key: 'prev_quantity', header: t('paper.positionBefore'), align: 'right', width: 62, cell: (r) => <span className="num">{r.prev_quantity ?? DASH}</span>, accessor: (r) => r.prev_quantity },
    { key: 'end_quantity', header: t('paper.positionAfter'), align: 'right', width: 62, cell: (r) => <span className="num">{r.end_quantity ?? DASH}</span>, accessor: (r) => r.end_quantity },
    { key: 'overnight_pnl', header: t('paper.overnight'), align: 'right', width: 76, cell: (r) => <span className={`num ${toneClass(r.overnight_pnl)}`}>{fmtSignedMoney(r.overnight_pnl)}</span>, accessor: (r) => r.overnight_pnl },
    { key: 'intraday_pnl', header: t('paper.intraday'), align: 'right', width: 76, cell: (r) => <span className={`num ${toneClass(r.intraday_pnl)}`}>{fmtSignedMoney(r.intraday_pnl)}</span>, accessor: (r) => r.intraday_pnl },
    { key: 'fees', header: t('paper.feesC'), align: 'right', width: 54, cell: (r) => <span className="num">{fmtMoney(r.fees)}</span>, accessor: (r) => r.fees },
    { key: 'total_contribution', header: t('paper.stockSelection'), align: 'right', width: 92, cell: (r) => <span className={`num font-medium ${toneClass(r.total_contribution)}`}>{fmtSignedMoney(r.total_contribution)}</span>, accessor: (r) => r.total_contribution },
  ], [t]);

  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Select className="!h-7 !text-[12px]" value={account} onChange={(e) => update({ account: e.target.value || null, date: null })}>
            <option value="">{t('paper.allAccounts')}</option>
            {(accountsRes.data?.items || []).map((a: any) => <option key={a.account_id} value={a.account_id}>{a.account_id} · {a.strategy_id}</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.date || ''} onChange={(e) => update({ date: e.target.value || null })} disabled={!data?.available_dates?.length}>
            <option value="">{t('paper.attributionDate')}: {t('common.all')} ({data?.available_dates?.[0] || DASH})</option>
            {(data?.available_dates || []).map((d: string) => <option key={d} value={d}>{d}</option>)}
          </Select>
          <span className="text-[11.5px] text-muted">{t('common.account')}: <span className="mono text-ink">{data?.account_id || DASH}</span></span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : isLoading ? <div className="p-4 text-[12px] text-muted">{t('common.loading')}</div> : !latest ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />
        ) : (
          <div className="p-3.5 space-y-3">
            <div className="flex items-center gap-2 flex-wrap">
              <StatusBadge status={latest.status === 'NO_PRIOR_DAY' || latest.pending_start ? 'PENDING' : latest.status === 'DEMO_SYNTHETIC' ? 'UNKNOWN' : 'ACTIVE'} label={latest.status === 'NO_PRIOR_DAY' ? t('paper.statusNoPrior') : latest.pending_start ? t('paper.statusPending') : latest.status} />
              <span className="text-[12px] text-muted">{t('paper.attributionDate')}: <span className="mono text-ink">{latest.trading_date}</span></span>
              <span className="text-[12px] text-muted">{t('paper.actualDailyPnl')}: <span className={`mono font-semibold ${decompositionKnown ? toneClass(latest.actual_daily_pnl_cny) : 'text-muted'}`}>{fmtSignedMoney(latest.actual_daily_pnl_cny)}</span></span>
            </div>
            {latest.status === 'NO_PRIOR_DAY' && <InfoNote tone="muted">{t('paper.noPriorDay')}</InfoNote>}
            {latest.pending_start && <InfoNote tone="muted">{t('paper.pendingAttribution')}</InfoNote>}
            <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-2.5">
              <KeyValue label={t('paper.stockSelection')}><span className="mono">{fmtSignedMoney(latest.components.stock_selection_cny)}</span></KeyValue>
              <KeyValue label={t('paper.marketReturn')}><span className="mono">{fmtSignedMoney(latest.components.market_return_cny)}</span></KeyValue>
              <KeyValue label={t('paper.feesC')}><span className="mono">{fmtSignedMoney(latest.components.fees_cny)}</span></KeyValue>
              <KeyValue label={t('paper.slippageC')}><span className="mono">{fmtSignedMoney(latest.components.slippage_cny)}</span></KeyValue>
              <KeyValue label={t('paper.corporateAction')}><span className="mono">{fmtSignedMoney(latest.components.corporate_action_cny)}</span></KeyValue>
              <KeyValue label={t('paper.delisting')}><span className="mono">{fmtSignedMoney(latest.components.delisting_cny)}</span></KeyValue>
              <KeyValue label={t('paper.residual')}><span className="mono">{fmtSignedMoney(latest.components.residual_cny)}</span></KeyValue>
              <KeyValue label={t('paper.reconciliation')}>{latest.reconciliation?.matches_actual_daily_pnl === false ? <span className="text-danger">{t('paper.reconLabelMismatch')}</span> : latest.reconciliation?.matches_actual_daily_pnl === true ? <span className="text-ok">{t('paper.reconLabelOk')}</span> : <span className="text-muted">{DASH}</span>}</KeyValue>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2.5 border-t border-border pt-2.5">
              <KeyValue label={t('paper.cashDrag')}><span className="mono">{fmtSignedMoney(latest.non_additive.cash_drag_cny)}</span></KeyValue>
              <KeyValue label={t('paper.overnight')}><span className="mono">{fmtSignedMoney(latest.non_additive.overnight_pnl_cny)}</span></KeyValue>
              <KeyValue label={t('paper.intraday')}><span className="mono">{fmtSignedMoney(latest.non_additive.intraday_pnl_cny)}</span></KeyValue>
              <KeyValue label={t('paper.benchmarkReturn')}><span className="mono">{fmtPct(latest.non_additive.benchmark_return)}</span></KeyValue>
              <KeyValue label={t('paper.grossExposurePrev')}><span className="mono">{fmtPct(latest.non_additive.gross_exposure_prev)}</span></KeyValue>
              <KeyValue label={t('paper.cashWeightPrev')}><span className="mono">{fmtPct(latest.non_additive.cash_weight_prev)}</span></KeyValue>
              <KeyValue label={t('paper.unfilledOppPnl')}><span className="mono">{fmtSignedMoney(latest.non_additive.unfilled_order_opportunity_pnl_cny)}</span></KeyValue>
            </div>
            <InfoNote>{t('paper.nonAdditiveNote')}</InfoNote>
          </div>
        )}
      </Panel>

      {latest && (
        <div className="grid grid-cols-1 xl:grid-cols-3 gap-3.5">
          <Panel className="xl:col-span-2" title={`${t('paper.perSymbol')} (${latest.per_symbol?.length || 0})`} noPadding>
            <DataTable columns={perSymbolCols} rows={latest.per_symbol || []} rowKey={(r) => r.symbol} maxHeight={360} empty={<EmptyState title={t('common.empty')} />} />
          </Panel>
          <div className="space-y-3.5">
            <Panel title={t('paper.topContributors')}>
              {(latest.top_contributors || []).length === 0 ? <div className="text-[12px] text-muted">{DASH}</div> : latest.top_contributors.map((c: any) => (
                <div key={c.symbol} className="flex items-center justify-between gap-2 py-1 text-[12px]">
                  <span className="min-w-0 truncate" title={`${c.symbol} ${c.name || ''}`}><span className="mono">{c.symbol}</span> <span className="text-muted">{c.name || ''}</span></span>
                  <span className={`num shrink-0 ${toneClass(c.contribution_cny)}`}>{fmtSignedMoney(c.contribution_cny)}</span>
                </div>
              ))}
            </Panel>
            <Panel title={t('paper.topDetractors')}>
              {(latest.top_detractors || []).length === 0 ? <div className="text-[12px] text-muted">{DASH}</div> : latest.top_detractors.map((c: any) => (
                <div key={c.symbol} className="flex items-center justify-between gap-2 py-1 text-[12px]">
                  <span className="min-w-0 truncate" title={`${c.symbol} ${c.name || ''}`}><span className="mono">{c.symbol}</span> <span className="text-muted">{c.name || ''}</span></span>
                  <span className={`num shrink-0 ${toneClass(c.contribution_cny)}`}>{fmtSignedMoney(c.contribution_cny)}</span>
                </div>
              ))}
            </Panel>
            <Panel title={t('paper.industryContribution')}>
              {(latest.industry_contribution || []).length === 0 ? <div className="text-[12px] text-muted">{DASH}</div> : latest.industry_contribution.slice(0, 8).map((c: any) => (
                <div key={c.industry} className="flex items-center justify-between py-1 text-[12px]">
                  <span className="truncate">{c.industry}</span>
                  <span className={`num ${toneClass(c.contribution_cny)}`}>{fmtSignedMoney(c.contribution_cny)}</span>
                </div>
              ))}
              <div className="text-[10.5px] text-muted mt-1.5">{t('paper.attrBasis')}</div>
            </Panel>
          </div>
        </div>
      )}

      {historyOption && (
        <Panel title={t('paper.attribution') + ' · ' + (t('research.history'))} subtitle={t('paper.nonAdditiveNote')}>
          <LazyChart option={historyOption} height={230} />
        </Panel>
      )}
      {data?.caveats && <InfoNote>{localizeKnownList(data.caveats, lang).join(' · ')}</InfoNote>}
      {latest?.note && !['NO_PRIOR_DAY'].includes(String(latest.status)) && !latest.pending_start && (
        <InfoNote tone="muted">{lang === 'zh' ? localizeKnown(latest.note, lang) : latest.note}</InfoNote>
      )}
    </div>
  );
}
