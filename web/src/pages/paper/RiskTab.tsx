import { useMemo } from 'react';
import { AlertTriangle, ShieldAlert } from 'lucide-react';
import { useApiQuery } from '../../api/hooks';
import LazyChart from '../../charts/LazyChart';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { Badge, EmptyState, ErrorState, InfoNote, KeyValue, Panel, Select, StatusBadge } from '../../components/ui';
import { useI18n } from '../../i18n';
import { baseAxis, baseTooltip, useChartTheme } from '../../lib/chartTheme';
import { DASH, fmtMoney, fmtPct, fmtPctAbs, fmtRatio, fmtWeight, isNum } from '../../lib/format';

function Val({ v, kind = 'pct' }: { v: any; kind?: 'pct' | 'pctUnsigned' | 'ratio' | 'x' | 'money' }) {
  if (!isNum(v)) return <span className="text-muted">{DASH}</span>;
  if (kind === 'pct') return <span className="mono">{fmtPct(v)}</span>;
  if (kind === 'pctUnsigned') return <span className="mono">{fmtPctAbs(v, 2)}</span>;
  if (kind === 'ratio') return <span className="mono">{fmtRatio(v)}</span>;
  if (kind === 'x') return <span className="mono">{v.toFixed(2)}x</span>;
  return <span className="mono">{fmtMoney(v)}</span>;
}

const SEVERITY_KEYS: Record<string, string> = {
  CRITICAL: 'paper.sevCritical', HIGH: 'paper.sevHigh', WARNING: 'paper.sevWarn', WARN: 'paper.sevWarn', INFO: 'paper.sevInfo',
};

export default function RiskTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const theme = useChartTheme();
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const account = filters.account || '';
  const { data, isLoading, error, refetch } = useApiQuery<any>('risk', '/risk', { account_id: account || undefined, latest_only: true, limit: 20 });

  const selected = useMemo(() => {
    const items = data?.items || [];
    if (account) return items.find((i: any) => i.account_id === account) || items[0] || null;
    const paperIds = new Set(((data?.accounts || accountsRes.data?.items || []) as any[]).filter((a: any) => a.account_type === 'PAPER').map((a: any) => a.account_id));
    return items.find((i: any) => paperIds.has(i.account_id)) || items[0] || null;
  }, [data, account, accountsRes.data]);

  const industryOption = useMemo(() => {
    const exp = selected?.metrics?.industry_exposure || {};
    const entries = Object.entries(exp).filter(([, v]) => isNum(v)) as [string, number][];
    if (!entries.length) return null;
    return {
      animation: false,
      grid: { left: 8, right: 26, top: 28, bottom: 2, containLabel: true },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtWeight(v) : DASH) },
      xAxis: {
        type: 'value', position: 'top', splitNumber: 3, ...baseAxis(theme),
        axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%`, hideOverlap: true, showMinLabel: false, showMaxLabel: false, fontSize: 10 },
        splitLine: { lineStyle: { color: theme.grid, type: 'dashed' } },
      },
      yAxis: {
        type: 'category', data: entries.map(([k]) => k), ...baseAxis(theme), splitLine: { show: false },
        axisLabel: { ...baseAxis(theme).axisLabel, width: 96, overflow: 'truncate', fontSize: 10, interval: 0 },
      },
      series: [{ type: 'bar', barMaxWidth: 12, data: entries.map(([, v]) => v), itemStyle: { color: theme.brand }, label: { show: false } }],
    };
  }, [selected, theme]);

  const alertCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'trading_date', header: t('common.date'), width: 88, cell: (r) => <span className="mono whitespace-nowrap">{r.trading_date}</span>, accessor: (r) => r.trading_date },
    { key: 'account_id', header: t('common.account'), width: 62, cell: (r) => <span className="mono">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'severity', header: t('paper.rkSeverity'), width: 76, cell: (r) => <Badge variant={r.severity === 'CRITICAL' || r.severity === 'HIGH' ? 'danger' : r.severity === 'WARNING' ? 'warn' : 'neutral'}>{t(SEVERITY_KEYS[String(r.severity)] || 'paper.rkSeverity')}</Badge>, accessor: (r) => r.severity },
    { key: 'rule_id', header: t('paper.rkRule'), width: 120, cell: (r) => <span className="mono block truncate max-w-[116px]" title={r.rule_id}>{r.rule_id}</span>, accessor: (r) => r.rule_id },
    { key: 'metric', header: t('paper.rkMetric'), width: 100, cell: (r) => <span className="text-muted block truncate max-w-[96px]" title={r.metric}>{r.metric}</span>, accessor: (r) => r.metric },
    { key: 'value', header: t('paper.rkValue'), align: 'right', width: 64, cell: (r) => <span className="num">{fmtRatio(r.value, 4)}</span>, accessor: (r) => r.value },
    { key: 'threshold', header: t('paper.rkThreshold'), align: 'right', width: 66, cell: (r) => <span className="num">{fmtRatio(r.threshold, 4)}</span>, accessor: (r) => r.threshold },
    { key: 'message', header: t('operations.message'), cell: (r) => {
      const shown = lang === 'zh' && r.metric && isNum(r.value) && isNum(r.threshold)
        ? t('paper.rkAlertPattern', { metric: r.metric, value: fmtRatio(r.value, 4), threshold: fmtRatio(r.threshold, 4) })
        : r.message;
      return <span className="text-[11.5px]" title={r.message}>{shown}</span>;
    }, accessor: (r) => r.message },
    { key: 'action_taken', header: t('paper.rkAction'), width: 140, cell: (r) => <span className="text-[11px] text-muted block truncate max-w-[136px]" title={r.action_taken || ''}>{r.action_taken === 'recorded_alert_only_no_behaviour_change' ? t('paper.rkActionRecorded') : (r.action_taken || DASH)}</span>, accessor: (r) => r.action_taken },
  ], [t, lang]);

  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <ShieldAlert size={13} className="text-muted" />
          <Select className="!h-7 !text-[12px]" value={account} onChange={(e) => update({ account: e.target.value || null })}>
            <option value="">{t('paper.allAccounts')}</option>
            {(data?.accounts || accountsRes.data?.items || []).map((a: any) => <option key={a.account_id} value={a.account_id}>{a.account_id} · {a.strategy_id}</option>)}
          </Select>
          {selected && <StatusBadge status={selected.pending_start || selected.metrics?.pending_start ? 'PENDING_START' : (selected.alerts?.length ? 'ALERT' : 'NORMAL')} />}
          <span className="text-[11.5px] text-muted">{t('common.date')}: <span className="mono text-ink">{selected?.trading_date || DASH}</span></span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : isLoading ? <div className="p-4 text-[12px] text-muted">{t('common.loading')}</div> : !selected ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />
        ) : (
          <div className="p-3.5 space-y-3">
            <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3">
              <KeyValue label={`${t('paper.risk')} · ${t('common.account')}`} mono>{selected.account_id}</KeyValue>
              <KeyValue label={t('paper.rkCurrentDrawdown')}><Val v={selected.metrics.current_drawdown} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('common.maxDrawdown')}><Val v={selected.metrics.max_drawdown} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('paper.concentration')}><Val v={selected.metrics.max_single_name_weight} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('paper.cashRatio')}><Val v={selected.metrics.cash_ratio} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('paper.rkGrossExposure')}><Val v={selected.metrics.gross_exposure} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('paper.singleName')}><Val v={selected.metrics.max_single_name_weight} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('overview.holdings')}>{fmtRatio(selected.metrics.position_count, 0)}</KeyValue>
              <KeyValue label={t('overview.turnover')}><Val v={selected.metrics.turnover} kind="x" /></KeyValue>
              <KeyValue label={t('paper.frozenCashExposure')}><Val v={selected.metrics.frozen_cash} kind="money" /></KeyValue>
              <KeyValue label={t('paper.suspension')}><Val v={selected.metrics.suspended_exposure} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('paper.staleValuation')}><span className="mono">{isNum(selected.metrics.stale_valuation_count) ? fmtRatio(selected.metrics.stale_valuation_count, 0) : DASH} ({isNum(selected.metrics.stale_valuation_ratio) ? fmtPctAbs(selected.metrics.stale_valuation_ratio, 2) : DASH})</span></KeyValue>
              <KeyValue label={t('paper.rkRollingVol')}><Val v={selected.metrics.rolling_vol_20d_annualized} kind="pctUnsigned" /></KeyValue>
              <KeyValue label={t('paper.rkAnnualizedSharpe')}><Val v={selected.metrics.annualized_sharpe} kind="ratio" /></KeyValue>
              <KeyValue label={t('paper.rkDailyReturn')}><Val v={selected.metrics.daily_return} /></KeyValue>
              <KeyValue label={t('overview.cumReturn')}><Val v={selected.metrics.cumulative_return} /></KeyValue>
              <KeyValue label={t('paper.rkTotalEquity')}><Val v={selected.metrics.total_equity} kind="money" /></KeyValue>
              <KeyValue label={t('paper.rkCostToday')}><Val v={selected.metrics.transaction_cost_today} kind="money" /></KeyValue>
            </div>
            {(selected.pending_start || selected.metrics?.pending_start) && <InfoNote tone="muted">{t('paper.rkPending')}</InfoNote>}
            {!selected.pending_start && !selected.metrics?.pending_start && selected.metrics.annualized_sharpe === null && <InfoNote tone="muted">{t('paper.annualizedUnavailable')} {lang === 'zh' ? '' : (selected.metrics.note ? `· ${selected.metrics.note}` : '')}</InfoNote>}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 items-start">
              <div className="panel p-3 self-start">
                <div className="section-label mb-2">{t('paper.liquidity')}</div>
                {Object.keys(selected.metrics.liquidity_exposure || {}).length === 0 && <span className="text-[12px] text-muted">—</span>}
                {Object.entries(selected.metrics.liquidity_exposure || {}).map(([k, v]) => (
                  <div key={k} className="flex justify-between text-[12px] py-0.5"><span className="text-muted">{({ high: t('paper.rkLiquidityHigh'), mid: t('paper.rkLiquidityMid'), low: t('paper.rkLiquidityLow') } as Record<string, string>)[String(k).toLowerCase()] || (String(k).toUpperCase() === 'UNKNOWN' ? t('paper.rkLiquidityUnknown') : k)}</span><span className="mono">{fmtWeight(v)}</span></div>
                ))}
              </div>
              <div className="panel p-3 self-start">
                <div className="section-label mb-2">{t('paper.industryExposure')}</div>
                {industryOption ? <LazyChart option={industryOption} height={Math.max(130, Object.keys(selected.metrics.industry_exposure || {}).length * 24 + 44)} /> : <div className="text-[12px] text-muted">{DASH} (N/A)</div>}
              </div>
              <div className="panel p-3 self-start">
                <div className="section-label mb-2">{t('paper.rkUnavailable')}</div>
                <div className="flex flex-wrap gap-1">
                  {(selected.unavailable_fields || []).map((f: string) => <Badge key={f} variant="neutral" className="mono">{f}</Badge>)}
                  {(selected.unavailable_fields || []).length === 0 && <span className="text-[12px] text-muted">—</span>}
                </div>
                {selected.metrics.industry_exposure && Object.keys(selected.metrics.industry_exposure).length === 0 && <div className="text-[11.5px] text-muted mt-2">{t('paper.industryExposure')}: {DASH}</div>}
              </div>
            </div>
          </div>
        )}
      </Panel>
      <Panel title={<><AlertTriangle size={14} /> {t('paper.alerts')} ({data?.n_alerts ?? 0})</>} noPadding>
        {!data?.alerts?.length ? <EmptyState title={t('paper.noAlerts')} icon={<AlertTriangle size={18} />} /> : (
          <div className="relative">
            <DataTable columns={alertCols} rows={(data.alerts || []).filter((a: any) => !account || a.account_id === account)} rowKey={(r) => r.alert_id} maxHeight={360} />
            <div className="pointer-events-none absolute bottom-0 left-0 right-0 h-6 bg-gradient-to-t from-surface to-transparent rounded-b" />
          </div>
        )}
      </Panel>
      <InfoNote>{lang === 'zh' ? t('paper.rkMethodology') : (data?.methodology?.annualization || t('common.nullHint'))} · {t('common.readOnly')}</InfoNote>
    </div>
  );
}
