import { useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, BarChart3, ShieldCheck } from 'lucide-react';
import { useApiQuery } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, InfoNote, KeyValue, Kpi, LoadingPanel, Panel, Segmented, StatusBadge, Tabs, ToneValue } from '../components/ui';
import { useT } from '../i18n';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtDate, fmtDateTime, fmtMoney, fmtNav, fmtPct, fmtSignedMoney, fmtWeight, fmtX, isNum, toneClass } from '../lib/format';

const RANGES = ['1M', '3M', '6M', '1Y', 'ALL'];

export default function AccountDetailPage() {
  const t = useT();
  const navigate = useNavigate();
  const { accountId = '' } = useParams();
  const theme = useChartTheme();
  const [range, setRange] = useState('3M');
  const [tab, setTab] = useState('overview');

  const accQ = useApiQuery<any>(`account-${accountId}`, `/accounts/${accountId}`);
  const perfQ = useApiQuery<any>(`account-perf-${accountId}`, `/accounts/${accountId}/performance`, { range });
  const posQ = useApiQuery<any>(`account-pos-${accountId}`, `/positions`, { account_id: accountId, limit: 50 });
  const ordQ = useApiQuery<any>(`account-orders-${accountId}`, '/orders', { account_id: accountId, limit: 10 });
  const trdQ = useApiQuery<any>(`account-trades-${accountId}`, '/trades', { account_id: accountId, limit: 10 });
  const riskQ = useApiQuery<any>(`account-risk-${accountId}`, `/accounts/${accountId}/risk`);
  const attrQ = useApiQuery<any>(`account-attr-${accountId}`, `/attribution`, { account_id: accountId, limit: 1 });

  const acc = accQ.data?.account;
  const perf = perfQ.data;
  const points: any[] = perf?.points || [];

  const navOption = useMemo(() => {
    if (!points.length) return null;
    const dates = points.map((p: any) => p.trading_date);
    const series: any[] = [
      { name: t('common.nav'), type: 'line', showSymbol: false, data: points.map((p: any) => p.nav), lineStyle: { width: 2, color: theme.brand }, itemStyle: { color: theme.brand } },
    ];
    if (points.some((p: any) => isNum(p.benchmark_nav))) {
      const base = points[0]?.nav ?? 1;
      const b0 = points.find((p: any) => isNum(p.benchmark_nav))?.benchmark_nav ?? 1;
      series.push({ name: t('overview.benchmarkCsi'), type: 'line', showSymbol: false, data: points.map((p: any) => (isNum(p.benchmark_nav) ? p.nav ? (p.benchmark_nav / b0) * base : p.benchmark_nav : null)), lineStyle: { width: 1.4, type: 'dashed', color: theme.palette[4] }, itemStyle: { color: theme.palette[4] } });
    }
    return {
      animation: false,
      grid: { left: 56, right: 16, top: 34, bottom: 28 },
      legend: { top: 0, right: 0, textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 14, itemHeight: 8 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtNav(v) : DASH) },
      xAxis: { type: 'category', boundaryGap: false, data: dates, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', scale: true, ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => v.toFixed(3) } },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 12, bottom: 2, textStyle: { color: theme.text, fontSize: 10 } }],
      series,
    };
  }, [points, theme, t]);

  const posCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'symbol', header: t('common.symbol'), cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'name', header: t('common.name'), cell: (r) => r.name || DASH, accessor: (r) => r.name },
    { key: 'industry', header: t('paper.industry'), cell: (r) => r.industry || DASH, accessor: (r) => r.industry },
    { key: 'total_quantity', header: t('paper.quantity'), align: 'right', cell: (r) => <span className="num">{r.total_quantity.toLocaleString()}</span>, accessor: (r) => r.total_quantity },
    { key: 'market_value_cny', header: t('paper.marketValue'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.market_value_cny)}</span>, accessor: (r) => r.market_value_cny },
    { key: 'actual_weight', header: t('paper.actualWeight'), align: 'right', cell: (r) => <span className="num">{fmtWeight(r.actual_weight)}</span>, accessor: (r) => r.actual_weight },
    { key: 'unrealized_pnl_cny', header: t('paper.unrealizedPnl'), align: 'right', cell: (r) => <span className={`num ${toneClass(r.unrealized_pnl_cny)}`}>{fmtSignedMoney(r.unrealized_pnl_cny)}</span>, accessor: (r) => r.unrealized_pnl_cny },
    { key: 'valuation_status', header: t('paper.valuationStatus'), cell: (r) => <StatusBadge status={r.valuation_status === 'LIVE_PRICE' ? 'ACTIVE' : 'WARNING'} label={r.valuation_status} />, accessor: (r) => r.valuation_status },
  ], [t]);

  const ordCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'trading_date', header: t('common.date'), cell: (r) => <span className="mono">{r.trading_date}</span>, accessor: (r) => r.trading_date },
    { key: 'order_id', header: t('paper.orderId'), cell: (r) => <span className="mono">{r.order_id}</span>, accessor: (r) => r.order_id },
    { key: 'symbol', header: t('common.symbol'), cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'side', header: t('paper.side'), cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side}</Badge>, accessor: (r) => r.side },
    { key: 'requested_quantity', header: t('paper.requested'), align: 'right', cell: (r) => <span className="num">{r.requested_quantity}</span>, accessor: (r) => r.requested_quantity },
    { key: 'filled_quantity', header: t('paper.filled'), align: 'right', cell: (r) => <span className="num">{r.filled_quantity}</span>, accessor: (r) => r.filled_quantity },
    { key: 'average_fill_price_cny', header: t('paper.fillPrice'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.average_fill_price_cny)}</span>, accessor: (r) => r.average_fill_price_cny },
    { key: 'status', header: t('common.status'), cell: (r) => <StatusBadge status={r.status} />, accessor: (r) => r.status },
  ], [t]);

  if (accQ.isLoading) return <PageBody><LoadingPanel rows={8} /></PageBody>;
  if (accQ.error) return <PageBody><Panel><ErrorState error={accQ.error} onRetry={() => accQ.refetch()} /><div className="p-3"><Button onClick={() => navigate('/paper?tab=accounts')}><ArrowLeft size={13} /> {t('common.back')}</Button></div></Panel></PageBody>;

  if (!acc) return <PageBody><EmptyState title={t('errors.notFound')} action={<Button onClick={() => navigate('/paper?tab=accounts')}>{t('common.back')}</Button>} /></PageBody>;

  const recon = acc.reconciliation;
  const latestRisk = acc.latest_risk?.metrics || acc.latest_risk?.metrics;
  const riskMetrics = riskQ.data?.items?.[0]?.metrics || latestRisk || {};
  const attr = attrQ.data?.latest;
  return (
    <PageBody>
      <PageHeader
        title={<span className="flex items-center gap-2 flex-wrap"><span className="mono">{acc.account_id}</span><span>{acc.strategy_id}</span><StatusBadge status={acc.status} /><Badge variant="neutral" className="mono">{acc.account_type}</Badge><Badge variant="blue" className="mono">{acc.layer}</Badge></span>}
        subtitle={acc.name || acc.strategy_id}
        meta={<><span>{t('common.strategy')}: <span className="mono text-ink">{acc.strategy_id} v{acc.strategy_version}</span></span><span>·</span><span>{t('common.dataVersion')}: <span className="mono text-ink">{accQ.data?.data_version || DASH}</span></span><span>·</span><span>{t('common.asOf')}: <span className="mono text-ink">{acc.last_nav_date || DASH}</span></span></>}
        actions={<Button onClick={() => navigate('/paper?tab=accounts')}><ArrowLeft size={13} /> {t('paper.accounts')}</Button>}
      />
      <div className="space-y-3.5">
        {acc.status === 'PENDING_START' && <InfoNote tone="muted">{t('paper.pendingStartHint')}</InfoNote>}
        <section className="panel grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 divide-x divide-y xl:divide-y-0 divide-border">
          <Kpi label={t('common.nav')} value={<span className="text-left">{fmtNav(acc.nav)}</span>} />
          <Kpi label={t('paper.totalEquity')} value={<span className="text-left">{fmtMoney(acc.total_equity_cny)}</span>} sub={`${t('overview.initialCapital')}: ${fmtMoney(acc.initial_capital_cny)}`} />
          <Kpi label={t('paper.dailyReturn')} value={<span className={toneClass(acc.daily_return)}>{isNum(acc.daily_return) ? `${acc.daily_return > 0 ? '▲' : acc.daily_return < 0 ? '▼' : ''}${fmtPct(acc.daily_return)}` : DASH}</span>} sub={isNum(acc.daily_pnl_cny) ? fmtSignedMoney(acc.daily_pnl_cny) : t('overview.todayPnlNotGenerated')} />
          <Kpi label={t('paper.cumulativeReturn')} value={<span className={toneClass(acc.cumulative_return)}>{isNum(acc.cumulative_return) ? fmtPct(acc.cumulative_return) : DASH}</span>} />
          <Kpi label={t('common.maxDrawdown')} value={<span className="text-left text-ink">{fmtPct(acc.max_drawdown)}</span>} />
          <Kpi label={t('paper.availableCash')} value={<span className="text-left">{fmtMoney(acc.available_cash_cny)}</span>} sub={`${t('paper.cashRatio')}: ${fmtWeight(acc.cash_ratio)}`} />
          <Kpi label={t('paper.marketValue')} value={<span className="text-left">{fmtMoney(acc.market_value_cny)}</span>} sub={`${t('paper.holdingsCount')}: ${acc.holdings_count}`} />
          <Kpi label={t('paper.turnover')} value={<span className="text-left">{fmtX(acc.turnover)}</span>} sub={<span>{t('paper.riskState')}: {acc.risk_state}</span>} />
        </section>

        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { key: 'overview', label: t('overview.title') },
            { key: 'positions', label: `${t('paper.positions')} (${acc.counts?.positions ?? 0})` },
            { key: 'orders', label: `${t('paper.orders')} (${acc.counts?.orders ?? 0})` },
            { key: 'trades', label: `${t('paper.trades')} (${acc.counts?.trades ?? 0})` },
            { key: 'attribution', label: t('paper.attribution') },
            { key: 'risk', label: t('paper.risk') },
            { key: 'recon', label: t('paper.reconciliation') },
            { key: 'meta', label: t('experiments.config') },
          ]}
        />

        {tab === 'overview' && (
          <div className="space-y-3.5">
            <Panel
              title={<><BarChart3 size={14} /> {t('common.nav')} · {t('overview.benchmarkCsi')}</>}
              subtitle={perf?.n_points ? `${perf.start_date} → ${perf.end_date} (${perf.n_points})` : t('paper.pendingStartHint')}
              actions={<Segmented size="sm" value={range} onChange={setRange} options={RANGES.map((r) => ({ value: r, label: t(`overview.range${r}`) }))} />}
            >
              {navOption ? <LazyChart option={navOption} height={300} /> : <EmptyState title={t('overview.noChartData')} hint={t('paper.pendingStartHint')} />}
            </Panel>
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
              <Panel title={t('paper.positions')} noPadding actions={<button type="button" className="text-[11px] link" onClick={() => setTab('positions')}>{t('overview.viewAll')}</button>}>
                <DataTable columns={posCols} rows={(posQ.data?.items || []).slice(0, 6)} rowKey={(r) => r.symbol} maxHeight={260} empty={<EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />} />
              </Panel>
              <Panel title={t('paper.orders')} noPadding actions={<button type="button" className="text-[11px] link" onClick={() => setTab('orders')}>{t('overview.viewAll')}</button>}>
                <DataTable columns={ordCols} rows={(ordQ.data?.items || []).slice(0, 6)} rowKey={(r) => r.order_id} maxHeight={260} empty={<EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />} />
              </Panel>
            </div>
          </div>
        )}
        {tab === 'positions' && (
          <Panel noPadding>
            <DataTable columns={posCols} rows={posQ.data?.items || []} rowKey={(r) => r.symbol} loading={posQ.isLoading} maxHeight={560} empty={<EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />} />
          </Panel>
        )}
        {tab === 'orders' && (
          <Panel noPadding>
            <DataTable columns={ordCols} rows={ordQ.data?.items || []} rowKey={(r) => r.order_id} loading={ordQ.isLoading} maxHeight={560} empty={<EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />} />
          </Panel>
        )}
        {tab === 'trades' && (
          <Panel noPadding>
            <DataTable
              columns={[
                { key: 'trading_date', header: t('common.date'), cell: (r) => <span className="mono">{r.trading_date}</span>, accessor: (r) => r.trading_date },
                { key: 'trade_id', header: t('paper.tradeId'), cell: (r) => <span className="mono">{r.trade_id}</span>, accessor: (r) => r.trade_id },
                { key: 'symbol', header: t('common.symbol'), cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
                { key: 'side', header: t('paper.side'), cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side}</Badge>, accessor: (r) => r.side },
                { key: 'quantity', header: t('paper.quantity'), align: 'right', cell: (r) => <span className="num">{r.quantity}</span>, accessor: (r) => r.quantity },
                { key: 'price_cny', header: t('paper.price'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.price_cny)}</span>, accessor: (r) => r.price_cny },
                { key: 'notional_cny', header: t('paper.notional'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.notional_cny)}</span>, accessor: (r) => r.notional_cny },
                { key: 'total_cost_cny', header: t('paper.totalCost'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.total_cost_cny)}</span>, accessor: (r) => r.total_cost_cny },
              ]}
              rows={trdQ.data?.items || []}
              rowKey={(r) => r.trade_id}
              loading={trdQ.isLoading}
              maxHeight={560}
              empty={<EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />}
            />
          </Panel>
        )}
        {tab === 'attribution' && (
          <Panel title={t('paper.attribution')}>
            {!attr ? <EmptyState title={t('common.empty')} /> : (
              <div className="space-y-3">
                <div className="flex items-center gap-3 flex-wrap text-[12px]">
                  <StatusBadge status={attr.status === 'NO_PRIOR_DAY' ? 'PENDING' : 'ACTIVE'} label={attr.status} />
                  <span>{t('paper.attributionDate')}: <span className="mono">{attr.trading_date}</span></span>
                  <span>{t('paper.actualDailyPnl')}: <span className={`mono font-semibold ${toneClass(attr.actual_daily_pnl_cny)}`}>{fmtSignedMoney(attr.actual_daily_pnl_cny)}</span></span>
                </div>
                {attr.status === 'NO_PRIOR_DAY' && <InfoNote>{t('paper.noPriorDay')}</InfoNote>}
                <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3">
                  <KeyValue label={t('paper.stockSelection')}>{fmtSignedMoney(attr.components.stock_selection_cny)}</KeyValue>
                  <KeyValue label={t('paper.marketReturn')}>{fmtSignedMoney(attr.components.market_return_cny)}</KeyValue>
                  <KeyValue label={t('paper.feesC')}>{fmtSignedMoney(attr.components.fees_cny)}</KeyValue>
                  <KeyValue label={t('paper.slippageC')}>{fmtSignedMoney(attr.components.slippage_cny)}</KeyValue>
                  <KeyValue label={t('paper.corporateAction')}>{fmtSignedMoney(attr.components.corporate_action_cny)}</KeyValue>
                  <KeyValue label={t('paper.residual')}>{fmtSignedMoney(attr.components.residual_cny)}</KeyValue>
                  <KeyValue label={t('paper.cashDrag')}>{fmtSignedMoney(attr.non_additive.cash_drag_cny)}</KeyValue>
                </div>
                <Button size="sm" onClick={() => navigate(`/paper?tab=attribution&account=${acc.account_id}`)}>{t('overview.viewAll')}</Button>
              </div>
            )}
          </Panel>
        )}
        {tab === 'risk' && (
          <Panel title={t('paper.risk')}>
            {Object.keys(riskMetrics).length === 0 ? <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} /> : (
              <div className="space-y-3">
                <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3">
                  <KeyValue label={t('paper.drawdown')}>{fmtPct(riskMetrics.current_drawdown)}</KeyValue>
                  <KeyValue label={t('common.maxDrawdown')}>{fmtPct(riskMetrics.max_drawdown)}</KeyValue>
                  <KeyValue label={t('paper.singleName')}>{fmtWeight(riskMetrics.max_single_name_weight)}</KeyValue>
                  <KeyValue label={t('paper.cashRatio')}>{fmtWeight(riskMetrics.cash_ratio)}</KeyValue>
                  <KeyValue label={t('overview.turnover')}>{fmtX(riskMetrics.turnover)}</KeyValue>
                  <KeyValue label="Annualized Sharpe">{fmtRatioOrDash(riskMetrics.annualized_sharpe)}</KeyValue>
                  <KeyValue label={t('paper.staleValuation')}>{riskMetrics.stale_valuation_count ?? DASH}</KeyValue>
                  <KeyValue label={t('paper.suspension')}>{fmtPct(riskMetrics.suspended_exposure)}</KeyValue>
                  <KeyValue label={t('paper.frozenCashExposure')}>{fmtMoney(riskMetrics.frozen_cash)}</KeyValue>
                  <KeyValue label="Liquidity UNKNOWN">{fmtWeight(riskMetrics.liquidity_exposure?.UNKNOWN)}</KeyValue>
                  <KeyValue label="Risk state">{acc.risk_state}</KeyValue>
                  <KeyValue label="Alerts">{acc.counts?.risk_alerts ?? 0}</KeyValue>
                </div>
                {riskMetrics.annualized_sharpe === null && <InfoNote tone="muted">{t('paper.annualizedUnavailable')}</InfoNote>}
                {(acc.latest_alerts || []).length > 0 && (
                  <div className="space-y-1.5">
                    {acc.latest_alerts.map((al: any) => (
                      <div key={al.alert_id} className="text-[12px] flex items-center gap-2"><Badge variant={al.severity === 'WARNING' ? 'warn' : 'neutral'}>{al.severity}</Badge><span className="mono">{al.rule_id}</span><span className="text-muted">{al.message}</span></div>
                    ))}
                  </div>
                )}
                <Button size="sm" onClick={() => navigate(`/paper?tab=risk&account=${acc.account_id}`)}>{t('overview.viewAll')}</Button>
              </div>
            )}
          </Panel>
        )}
        {tab === 'recon' && (
          <Panel title={<><ShieldCheck size={14} /> {t('paper.reconciliation')}</>}>
            {!recon ? <EmptyState title={t('common.empty')} /> : (
              <div>
                <div className="flex items-center gap-2 mb-3">{recon.ok ? <Badge variant="ok">{t('paper.reconOk')}</Badge> : <Badge variant="danger">{t('paper.reconFail')}</Badge>}<span className="text-[11.5px] text-muted">{recon.status}</span></div>
                <table className="table-dense w-full">
                  <thead><tr><th>{t('paper.checkName')}</th><th>{t('paper.checkStatus')}</th><th className="text-right">{t('paper.expected')}</th><th className="text-right">{t('paper.actual')}</th></tr></thead>
                  <tbody>
                    {recon.checks.map((c: any, i: number) => (
                      <tr key={i}><td className="mono">{c.name}</td><td><StatusBadge status={c.ok ? 'PASS' : 'FAIL'} /></td><td className="num">{c.expected ?? DASH}</td><td className="num">{c.actual ?? DASH}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        )}
        {tab === 'meta' && (
          <Panel title={t('experiments.config')}>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <KeyValue label={t('common.account')} mono>{acc.account_id}</KeyValue>
              <KeyValue label={t('common.strategy')} mono>{acc.strategy_id}</KeyValue>
              <KeyValue label={t('research.version')} mono>{acc.strategy_version}</KeyValue>
              <KeyValue label="Strategy content hash" mono>{acc.strategy_content_hash}</KeyValue>
              <KeyValue label="Benchmark">{acc.benchmark_id}</KeyValue>
              <KeyValue label="Currency">{acc.currency}</KeyValue>
              <KeyValue label="Inception date" mono>{fmtDate(acc.inception_date)}</KeyValue>
              <KeyValue label="Current trading date" mono>{fmtDate(acc.current_trading_date)}</KeyValue>
              <KeyValue label="Protocol version" mono>{acc.protocol_version || DASH}</KeyValue>
              <KeyValue label="Rebalance">{acc.rebalance_frequency || DASH} / {acc.rebalance_every_n ?? DASH}</KeyValue>
              <KeyValue label="Last rebalance signal" mono>{fmtDate(acc.last_rebalance_signal_date)}</KeyValue>
              <KeyValue label="Last target hash" mono>{acc.last_target_hash || DASH}</KeyValue>
              <KeyValue label="Realized PnL">{fmtMoney(acc.realized_pnl_cny)}</KeyValue>
              <KeyValue label="Unrealized PnL">{fmtMoney(acc.unrealized_pnl_cny)}</KeyValue>
              <KeyValue label="Total cost">{fmtMoney(acc.total_cost_cny)}</KeyValue>
              <KeyValue label="Accumulated dividend">{fmtMoney(acc.accumulated_dividend_cny)}</KeyValue>
              <KeyValue label="Frozen cash">{fmtMoney(acc.frozen_cash_cny)}</KeyValue>
              <KeyValue label="Unsettled cash">{fmtMoney(acc.unsettled_cash_cny)}</KeyValue>
              <KeyValue label="Created" mono>{fmtDateTime(acc.created_at)}</KeyValue>
              <KeyValue label="Updated" mono>{fmtDateTime(acc.updated_at)}</KeyValue>
              <KeyValue label="Counts"><span className="mono text-[11.5px]">{JSON.stringify(acc.counts)}</span></KeyValue>
              <KeyValue label="Config"><span className="mono text-[11.5px] break-all">{JSON.stringify(acc.config)}</span></KeyValue>
            </div>
          </Panel>
        )}
      </div>
    </PageBody>
  );
}

function fmtRatioOrDash(v: any) {
  return isNum(v) ? v.toFixed(2) : DASH;
}
