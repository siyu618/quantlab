import { useMemo } from 'react';
import { AlertTriangle, ShieldAlert } from 'lucide-react';
import { useApiQuery } from '../../api/hooks';
import LazyChart from '../../charts/LazyChart';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { Badge, EmptyState, ErrorState, InfoNote, KeyValue, Panel, Select, StatusBadge } from '../../components/ui';
import { useT } from '../../i18n';
import { baseAxis, baseTooltip, useChartTheme } from '../../lib/chartTheme';
import { DASH, fmtDateTime, fmtMoney, fmtPct, fmtRatio, fmtWeight, isNum } from '../../lib/format';

function Val({ v, kind = 'pct' }: { v: any; kind?: 'pct' | 'ratio' | 'x' | 'money' }) {
  if (!isNum(v)) return <span className="text-muted">{DASH}</span>;
  if (kind === 'pct') return <span className="mono">{fmtPct(v)}</span>;
  if (kind === 'ratio') return <span className="mono">{fmtRatio(v)}</span>;
  if (kind === 'x') return <span className="mono">{v.toFixed(2)}x</span>;
  return <span className="mono">{fmtMoney(v)}</span>;
}

export default function RiskTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const theme = useChartTheme();
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const account = filters.account || '';
  const { data, isLoading, error, refetch } = useApiQuery<any>('risk', '/risk', { account_id: account || undefined, latest_only: true, limit: 20 });

  const selected = useMemo(() => {
    const items = data?.items || [];
    if (account) return items.find((i: any) => i.account_id === account) || items[0] || null;
    return items[0] || null;
  }, [data, account]);

  const industryOption = useMemo(() => {
    const exp = selected?.metrics?.industry_exposure || {};
    const entries = Object.entries(exp).filter(([, v]) => isNum(v)) as [string, number][];
    if (!entries.length) return null;
    return {
      animation: false,
      grid: { left: 10, right: 16, top: 8, bottom: 8, containLabel: true },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtWeight(v) : DASH) },
      xAxis: { type: 'value', ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
      yAxis: { type: 'category', data: entries.map(([k]) => k), ...baseAxis(theme), splitLine: { show: false } },
      series: [{ type: 'bar', barMaxWidth: 14, data: entries.map(([, v]) => v), itemStyle: { color: theme.brand } }],
    };
  }, [selected, theme]);

  const alertCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'trading_date', header: t('common.date'), cell: (r) => <span className="mono">{r.trading_date}</span>, accessor: (r) => r.trading_date },
    { key: 'account_id', header: t('common.account'), cell: (r) => <span className="mono">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'severity', header: 'Severity', cell: (r) => <Badge variant={r.severity === 'CRITICAL' || r.severity === 'HIGH' ? 'danger' : r.severity === 'WARNING' ? 'warn' : 'neutral'}>{r.severity}</Badge>, accessor: (r) => r.severity },
    { key: 'rule_id', header: 'Rule', cell: (r) => <span className="mono">{r.rule_id}</span>, accessor: (r) => r.rule_id },
    { key: 'metric', header: 'Metric', cell: (r) => <span className="text-muted">{r.metric}</span>, accessor: (r) => r.metric },
    { key: 'value', header: t('common.value'), align: 'right', cell: (r) => <span className="num">{fmtRatio(r.value, 4)}</span>, accessor: (r) => r.value },
    { key: 'threshold', header: 'Threshold', align: 'right', cell: (r) => <span className="num">{fmtRatio(r.threshold, 4)}</span>, accessor: (r) => r.threshold },
    { key: 'message', header: t('operations.message'), cell: (r) => <span className="text-[11.5px]">{r.message}</span>, accessor: (r) => r.message },
    { key: 'action_taken', header: 'Action', cell: (r) => <span className="text-[11px] text-muted">{r.action_taken || DASH}</span>, accessor: (r) => r.action_taken },
  ], [t]);

  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <ShieldAlert size={13} className="text-muted" />
          <Select className="!h-7 !text-[12px]" value={account} onChange={(e) => update({ account: e.target.value || null })}>
            <option value="">{t('paper.allAccounts')}</option>
            {(data?.accounts || accountsRes.data?.items || []).map((a: any) => <option key={a.account_id} value={a.account_id}>{a.account_id} · {a.strategy_id}</option>)}
          </Select>
          {selected && <StatusBadge status={data?.items?.some((i: any) => i.alerts?.length) ? 'ALERT' : 'NORMAL'} />}
          <span className="text-[11.5px] text-muted">{t('common.date')}: <span className="mono text-ink">{selected?.trading_date || DASH}</span></span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : isLoading ? <div className="p-4 text-[12px] text-muted">{t('common.loading')}</div> : !selected ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />
        ) : (
          <div className="p-3.5 space-y-3">
            <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3">
              <KeyValue label={`${t('paper.risk')} · ${t('common.account')}`} mono>{selected.account_id}</KeyValue>
              <KeyValue label={t('paper.drawdown') + ' (current)'}><Val v={selected.metrics.current_drawdown} /></KeyValue>
              <KeyValue label={t('common.maxDrawdown')}><Val v={selected.metrics.max_drawdown} /></KeyValue>
              <KeyValue label={t('paper.concentration')}><Val v={selected.metrics.max_single_name_weight} /></KeyValue>
              <KeyValue label={t('paper.cashRatio')}><Val v={selected.metrics.cash_ratio} /></KeyValue>
              <KeyValue label="Gross exposure"><Val v={selected.metrics.gross_exposure} /></KeyValue>
              <KeyValue label={t('paper.singleName')}><Val v={selected.metrics.max_single_name_weight} /></KeyValue>
              <KeyValue label={t('overview.holdings')}>{fmtRatio(selected.metrics.position_count, 0)}</KeyValue>
              <KeyValue label={t('overview.turnover')}><Val v={selected.metrics.turnover} kind="x" /></KeyValue>
              <KeyValue label={t('paper.frozenCashExposure')}><Val v={selected.metrics.frozen_cash} kind="money" /></KeyValue>
              <KeyValue label={t('paper.suspension')}><Val v={selected.metrics.suspended_exposure} /></KeyValue>
              <KeyValue label={t('paper.staleValuation')}><span className="mono">{selected.metrics.stale_valuation_count ?? DASH} ({fmtPct(selected.metrics.stale_valuation_ratio)})</span></KeyValue>
              <KeyValue label="Rolling vol 20d ann."><Val v={selected.metrics.rolling_vol_20d_annualized} /></KeyValue>
              <KeyValue label="Annualized Sharpe"><Val v={selected.metrics.annualized_sharpe} kind="ratio" /></KeyValue>
              <KeyValue label="Daily return"><Val v={selected.metrics.daily_return} /></KeyValue>
              <KeyValue label={t('overview.cumReturn')}><Val v={selected.metrics.cumulative_return} /></KeyValue>
              <KeyValue label="Total equity">{fmtMoney(selected.metrics.total_equity)}</KeyValue>
              <KeyValue label="Transaction cost today">{fmtMoney(selected.metrics.transaction_cost_today)}</KeyValue>
            </div>
            {selected.metrics.annualized_sharpe === null && <InfoNote tone="muted">{t('paper.annualizedUnavailable')} {selected.metrics.note ? `· ${selected.metrics.note}` : ''}</InfoNote>}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
              <div className="panel p-3">
                <div className="section-label mb-2">{t('paper.liquidity')}</div>
                {Object.entries(selected.metrics.liquidity_exposure || {}).map(([k, v]) => (
                  <div key={k} className="flex justify-between text-[12px] py-0.5"><span className="text-muted">{k}</span><span className="mono">{fmtWeight(v)}</span></div>
                ))}
              </div>
              <div className="panel p-3">
                <div className="section-label mb-2">{t('paper.industryExposure')}</div>
                {industryOption ? <LazyChart option={industryOption} height={Math.max(120, Object.keys(selected.metrics.industry_exposure || {}).length * 22 + 20)} /> : <div className="text-[12px] text-muted">{DASH} (N/A)</div>}
              </div>
              <div className="panel p-3">
                <div className="section-label mb-2">Unavailable fields (N/A)</div>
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
          <DataTable columns={alertCols} rows={(data.alerts || []).filter((a: any) => !account || a.account_id === account)} rowKey={(r) => r.alert_id} maxHeight={360} />
        )}
      </Panel>
      <InfoNote>{data?.methodology?.annualization || t('common.nullHint')} · {t('common.readOnly')}</InfoNote>
    </div>
  );
}
