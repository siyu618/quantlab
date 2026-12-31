import { useMemo } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, BarChart3, ShieldCheck } from 'lucide-react';
import { useApiQuery } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, InfoNote, KeyValue, Kpi, LoadingPanel, Panel, Segmented, StatusBadge, Tabs, ToneValue } from '../components/ui';
import { useI18n } from '../i18n';
import { strategyDisplayName, strategyLabel } from '../lib/strategies';
import { useUrlParams } from '../hooks/useUrlState';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtDate, fmtDateTime, fmtMoney, fmtNav, fmtPct, fmtPctAbs, fmtSignedMoney, fmtWeight, fmtX, isNum, toneClass } from '../lib/format';
import { localizeKnown } from '../lib/localize';

const RANGES = ['1M', '3M', '6M', '1Y', 'ALL'];
const DETAIL_TABS = ['overview', 'positions', 'orders', 'trades', 'attribution', 'risk', 'recon', 'meta'];

const orderStatusLabel = (t: (k: string) => string, status: string) => t(`paper.orderStatus.${status}`) || status;
const SEVERITY_KEYS: Record<string, string> = { CRITICAL: 'paper.sevCritical', HIGH: 'paper.sevHigh', WARNING: 'paper.sevWarn', WARN: 'paper.sevWarn', INFO: 'paper.sevInfo' };

export default function AccountDetailPage() {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const { accountId = '' } = useParams();
  const theme = useChartTheme();
  const [urlParams, updateUrl] = useUrlParams(['tab', 'range']);
  const range = RANGES.includes(urlParams.range) ? urlParams.range : '3M';
  const tab = DETAIL_TABS.includes(urlParams.tab) ? urlParams.tab : 'overview';
  const setRange = (r: string) => updateUrl({ range: r === '3M' ? null : r });
  const setTab = (next: string) => updateUrl({ tab: next === 'overview' ? null : next });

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
    { key: 'symbol', header: t('common.symbol'), width: 62, cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'name', header: t('common.name'), width: 100, cell: (r) => <span className="block truncate max-w-[96px]" title={r.name || ''}>{r.name || DASH}</span>, accessor: (r) => r.name },
    { key: 'industry', header: t('paper.industry'), width: 104, cell: (r) => <span className="text-muted block truncate max-w-[100px]" title={r.industry || ''}>{r.industry || DASH}</span>, accessor: (r) => r.industry },
    { key: 'total_quantity', header: t('paper.quantity'), align: 'right', width: 78, cell: (r) => <span className="num">{r.total_quantity.toLocaleString()}</span>, accessor: (r) => r.total_quantity },
    { key: 'market_value_cny', header: t('paper.marketValue'), align: 'right', width: 96, cell: (r) => <span className="num">{fmtMoney(r.market_value_cny)}</span>, accessor: (r) => r.market_value_cny },
    { key: 'actual_weight', header: t('paper.actualWeight'), align: 'right', width: 72, cell: (r) => <span className="num">{fmtWeight(r.actual_weight)}</span>, accessor: (r) => r.actual_weight },
    { key: 'unrealized_pnl_cny', header: t('paper.unrealizedPnl'), align: 'right', width: 96, cell: (r) => <span className={`num ${toneClass(r.unrealized_pnl_cny)}`}>{fmtSignedMoney(r.unrealized_pnl_cny)}</span>, accessor: (r) => r.unrealized_pnl_cny },
    { key: 'valuation_status', header: t('paper.valuationStatus'), width: 92, cell: (r) => <StatusBadge status={r.valuation_status === 'LIVE_PRICE' ? 'ACTIVE' : 'WARNING'} label={r.valuation_status} />, accessor: (r) => r.valuation_status },
  ], [t]);

  const posPreviewCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'symbol', header: t('common.symbol'), width: 56, cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'name', header: t('common.name'), width: 86, cell: (r) => <span className="block truncate max-w-[82px]" title={r.name || ''}>{r.name || DASH}</span>, accessor: (r) => r.name },
    { key: 'total_quantity', header: t('paper.quantity'), align: 'right', width: 66, cell: (r) => <span className="num">{r.total_quantity.toLocaleString()}</span>, accessor: (r) => r.total_quantity },
    { key: 'market_value_cny', header: t('paper.marketValue'), align: 'right', width: 92, cell: (r) => <span className="num">{fmtMoney(r.market_value_cny)}</span>, accessor: (r) => r.market_value_cny },
    { key: 'unrealized_pnl_cny', header: t('paper.unrealizedPnl'), align: 'right', width: 88, cell: (r) => <span className={`num ${toneClass(r.unrealized_pnl_cny)}`}>{fmtSignedMoney(r.unrealized_pnl_cny)}</span>, accessor: (r) => r.unrealized_pnl_cny },
  ], [t]);

  const ordCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'trading_date', header: t('common.date'), width: 86, cell: (r) => <span className="mono">{r.trading_date}</span>, accessor: (r) => r.trading_date },
    { key: 'order_id', header: t('paper.orderId'), width: 170, cell: (r) => <span className="mono block truncate max-w-[166px]" title={r.order_id}>{r.order_id}</span>, accessor: (r) => r.order_id },
    { key: 'symbol', header: t('common.symbol'), width: 62, cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'side', header: t('paper.side'), width: 52, cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side === 'BUY' ? `${t('status.BUY')} BUY` : `${t('status.SELL')} SELL`}</Badge>, accessor: (r) => r.side },
    { key: 'requested_quantity', header: t('paper.requested'), align: 'right', width: 70, cell: (r) => <span className="num">{r.requested_quantity}</span>, accessor: (r) => r.requested_quantity },
    { key: 'filled_quantity', header: t('paper.filled'), align: 'right', width: 66, cell: (r) => <span className="num">{r.filled_quantity}</span>, accessor: (r) => r.filled_quantity },
    { key: 'average_fill_price_cny', header: t('paper.fillPrice'), align: 'right', width: 78, cell: (r) => <span className="num">{fmtMoney(r.average_fill_price_cny)}</span>, accessor: (r) => r.average_fill_price_cny },
    { key: 'status', header: t('common.status'), width: 96, cell: (r) => <StatusBadge status={r.status} label={orderStatusLabel(t, r.status)} />, accessor: (r) => r.status },
  ], [t]);

  const ordPreviewCols = useMemo<DataColumn<any>[]>(() => [
    { key: 'trading_date', header: t('common.date'), width: 80, cell: (r) => <span className="mono">{r.trading_date}</span>, accessor: (r) => r.trading_date },
    { key: 'symbol', header: t('common.symbol'), width: 56, cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'side', header: t('paper.side'), width: 50, cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side === 'BUY' ? t('status.BUY') : t('status.SELL')}</Badge>, accessor: (r) => r.side },
    { key: 'requested_quantity', header: t('paper.requested'), align: 'right', width: 60, cell: (r) => <span className="num">{r.requested_quantity}</span>, accessor: (r) => r.requested_quantity },
    { key: 'status', header: t('common.status'), width: 88, cell: (r) => <StatusBadge status={r.status} label={orderStatusLabel(t, r.status)} />, accessor: (r) => r.status },
  ], [t]);

  if (accQ.isLoading) return <PageBody><LoadingPanel rows={8} /></PageBody>;
  if (accQ.error) return <PageBody><Panel><ErrorState error={accQ.error} onRetry={() => accQ.refetch()} /><div className="p-3"><Button onClick={() => navigate('/paper?tab=accounts')}><ArrowLeft size={13} /> {t('common.back')}</Button></div></Panel></PageBody>;

  if (!acc) return <PageBody><EmptyState title={t('errors.notFound')} action={<Button onClick={() => navigate('/paper?tab=accounts')}>{t('common.back')}</Button>} /></PageBody>;

  const recon = acc.reconciliation;
  const latestRisk = acc.latest_risk?.metrics || {};
  const riskMetrics = riskQ.data?.items?.[0]?.metrics || latestRisk || {};
  const riskPending = !!(acc.latest_risk?.metrics?.pending_start || riskQ.data?.items?.[0]?.pending_start || acc.status === 'PENDING_START');
  const attr = attrQ.data?.latest;
  const attrKnown = !!attr && attr.decomposition_available !== false && attr.status !== 'NO_PRIOR_DAY';
  return (
    <PageBody>
      <PageHeader
        title={<span className="flex items-center gap-2 flex-wrap"><span className="mono">{acc.account_id}</span><span title={acc.strategy_id}>{strategyDisplayName(acc.strategy_id, lang)}</span><span className="mono text-[11px] text-muted font-normal">{acc.strategy_id}</span><StatusBadge status={acc.status} /><Badge variant="neutral" className="mono">{acc.account_type}</Badge><Badge variant="blue" className="mono">{acc.layer}</Badge></span>}
        subtitle={acc.name || acc.strategy_id}
        meta={<><span>{t('common.strategy')}: <span className="text-ink" title={acc.strategy_id}>{strategyDisplayName(acc.strategy_id, lang)}</span> <span className="mono text-muted">{acc.strategy_id} v{acc.strategy_version}</span></span><span>·</span><span>{t('common.dataVersion')}: <span className="mono text-ink">{accQ.data?.data_version || DASH}</span></span><span>·</span><span>{t('common.asOf')}: <span className="mono text-ink">{acc.last_nav_date || DASH}</span></span></>}
        actions={<Button onClick={() => navigate('/paper?tab=accounts')}><ArrowLeft size={13} /> {t('paper.accounts')}</Button>}
      />
      <div className="space-y-3.5">
        {acc.status === 'PENDING_START' && <InfoNote tone="muted">{t('paper.pendingStartHint')}</InfoNote>}
        <section className="panel kpi-auto-grid divide-x divide-y divide-border">
          <Kpi label={t('common.nav')} value={<span className="text-left">{fmtNav(acc.nav)}</span>} />
          <Kpi label={t('paper.totalEquity')} value={<span className="text-left">{fmtMoney(acc.total_equity_cny)}</span>} sub={`${t('overview.initialCapital')}: ${fmtMoney(acc.initial_capital_cny)}`} />
          <Kpi label={t('paper.dailyReturn')} value={<span className={toneClass(acc.daily_return)}>{isNum(acc.daily_return) ? `${acc.daily_return > 0 ? '▲' : acc.daily_return < 0 ? '▼' : ''}${fmtPct(acc.daily_return)}` : DASH}</span>} sub={isNum(acc.daily_pnl_cny) ? fmtSignedMoney(acc.daily_pnl_cny) : t('overview.todayPnlNotGenerated')} />
          <Kpi label={t('paper.cumulativeReturn')} value={<span className={toneClass(acc.cumulative_return)}>{isNum(acc.cumulative_return) ? fmtPct(acc.cumulative_return) : DASH}</span>} />
          <Kpi label={t('common.maxDrawdown')} value={<span className="text-left text-ink">{fmtPctAbs(acc.max_drawdown, 2)}</span>} />
          <Kpi label={t('paper.availableCash')} value={<span className="text-left">{fmtMoney(acc.available_cash_cny)}</span>} sub={`${t('paper.cashRatio')}: ${fmtWeight(acc.cash_ratio)}`} />
          <Kpi label={t('paper.marketValue')} value={<span className="text-left">{fmtMoney(acc.market_value_cny)}</span>} sub={`${t('paper.holdingsCount')}: ${acc.holdings_count}`} />
          <Kpi label={t('paper.turnover')} value={<span className="text-left">{fmtX(acc.turnover)}</span>} sub={<span>{t('paper.riskState')}: {acc.risk_state === 'PENDING_START' ? t('paper.statusPending') : acc.risk_state}</span>} />
        </section>
        {(acc.benchmark_view || acc.accounting_reconciliation) && (
          <section className="panel px-3.5 py-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px]" data-testid="account-benchmark-strip">
            <span className="font-medium">{t('overview.benchmarkStripTitle')} <Badge variant={acc.benchmark_status === 'READY' ? 'ok' : acc.benchmark_status === 'SYNTHETIC_DEMO' ? 'warn' : 'neutral'}>{acc.benchmark_status || DASH}</Badge></span>
            <span className="text-muted">{t('overview.benchmarkInterval')}: <span className="mono text-ink">{acc.benchmark_interval || DASH}</span></span>
            <span className="text-muted">{t('overview.absoluteReturn')}: <span className="mono text-ink">{fmtPct(acc.benchmark_view?.absolute_return ?? acc.daily_return)}</span></span>
            <span className="text-muted">{t('overview.benchmarkReturn')}: <span className="mono text-ink">{fmtPct(acc.benchmark_return)}</span></span>
            <span className="text-muted">{t('overview.arithmeticExcess')}: <span className={`mono ${toneClass(acc.excess_return_arithmetic)}`}>{fmtPct(acc.excess_return_arithmetic)}</span></span>
            <span className="text-muted">{t('overview.geometricRelative')}: <span className="mono text-ink">{fmtPct(acc.excess_return_geometric)}</span></span>
            <span className="text-muted">{t('overview.accountingStatus')}: <Badge variant={acc.accounting_reconciliation?.status === 'PASS' ? 'ok' : acc.accounting_reconciliation?.status === 'FAIL' ? 'danger' : 'neutral'}>{acc.accounting_reconciliation?.status || DASH}</Badge>
              {(acc.accounting_reconciliation?.n_errors ?? 0) > 0 && <span className="ml-1 text-danger">{acc.accounting_reconciliation.n_errors} {t('paper.reconErrors')}</span>}
              {(acc.accounting_reconciliation?.n_warnings ?? 0) > 0 && <span className="ml-1 text-muted">({acc.accounting_reconciliation.n_warnings} {t('paper.reconWarnings')})</span>}
            </span>
          </section>
        )}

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
                <DataTable columns={posPreviewCols} rows={(posQ.data?.items || []).slice(0, 6)} rowKey={(r) => r.symbol} maxHeight={260} empty={<div className="text-[12px] text-muted">{t('paper.pendingStartHint')}</div>} />
              </Panel>
              <Panel title={t('paper.orders')} noPadding actions={<button type="button" className="text-[11px] link" onClick={() => setTab('orders')}>{t('overview.viewAll')}</button>}>
                <DataTable columns={ordPreviewCols} rows={(ordQ.data?.items || []).slice(0, 6)} rowKey={(r) => r.order_id} maxHeight={260} empty={<div className="text-[12px] text-muted">{t('paper.pendingStartHint')}</div>} />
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
                { key: 'trade_id', header: t('paper.tradeId'), width: 180, cell: (r) => <span className="mono block truncate max-w-[176px]" title={r.trade_id}>{r.trade_id}</span>, accessor: (r) => r.trade_id },
                { key: 'symbol', header: t('common.symbol'), width: 62, cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
                { key: 'side', header: t('paper.side'), width: 52, cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side === 'BUY' ? `${t('status.BUY')} BUY` : `${t('status.SELL')} SELL`}</Badge>, accessor: (r) => r.side },
                { key: 'quantity', header: t('paper.quantity'), align: 'right', cell: (r) => <span className="num">{r.quantity}</span>, accessor: (r) => r.quantity },
                { key: 'reference_price_cny', header: t('paper.referencePrice'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.reference_price_cny)}</span>, accessor: (r) => r.reference_price_cny },
                { key: 'execution_price_cny', header: t('paper.executionPrice'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.execution_price_cny)}</span>, accessor: (r) => r.execution_price_cny },
                { key: 'price_cny', header: t('paper.effectivePrice'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.price_cny)}</span>, accessor: (r) => r.price_cny },
                { key: 'notional_cny', header: t('paper.notional'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.notional_cny)}</span>, accessor: (r) => r.notional_cny },
                { key: 'total_execution_cost_cny', header: t('paper.totalExecutionCost'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.total_execution_cost_cny)}</span>, accessor: (r) => r.total_execution_cost_cny },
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
                  <StatusBadge status={attr.status === 'NO_PRIOR_DAY' || attr.pending_start ? 'PENDING' : 'ACTIVE'} label={attr.status === 'NO_PRIOR_DAY' ? t('paper.statusNoPrior') : attr.pending_start ? t('paper.statusPending') : attr.status} />
                  <span>{t('paper.attributionDate')}: <span className="mono">{attr.trading_date}</span></span>
                  <span>{t('paper.actualDailyPnl')}: <span className={`mono font-semibold ${attrKnown ? toneClass(attr.actual_daily_pnl_cny) : 'text-muted'}`}>{fmtSignedMoney(attr.actual_daily_pnl_cny)}</span></span>
                </div>
                {attr.status === 'NO_PRIOR_DAY' && <InfoNote>{t('paper.noPriorDay')}</InfoNote>}
                {attr.pending_start && <InfoNote>{t('paper.pendingAttribution')}</InfoNote>}
                <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3">
                  <KeyValue label={t('paper.overnightMarket')}><span className="mono">{fmtSignedMoney(attr.components.overnight_pnl_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.intradayMarket')}><span className="mono">{fmtSignedMoney(attr.components.intraday_market_pnl_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.commissionCol')}><span className="mono">{fmtSignedMoney(attr.components.commission_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.stampDutyCol')}><span className="mono">{fmtSignedMoney(attr.components.stamp_duty_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.transferFeeCol')}><span className="mono">{fmtSignedMoney(attr.components.transfer_fee_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.slippageC')}><span className="mono">{fmtSignedMoney(attr.components.slippage_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.marketImpact')}><span className="mono">{fmtSignedMoney(attr.components.market_impact_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.corporateAction')}><span className="mono">{fmtSignedMoney(attr.components.corporate_action_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.residual')}><span className="mono">{fmtSignedMoney(attr.components.residual_cny)}</span></KeyValue>
                  <KeyValue label={t('paper.benchmarkReturn')}><span className="mono">{fmtPct(attr.benchmark_relative_view?.benchmark_return)}</span></KeyValue>
                  <KeyValue label={t('paper.arithmeticExcess')}><span className="mono">{fmtPct(attr.benchmark_relative_view?.arithmetic_excess_return)}</span></KeyValue>
                  <KeyValue label={t('paper.cashDrag')}><span className="mono">{fmtSignedMoney(attr.non_additive.cash_drag_cny)}</span></KeyValue>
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
                  <KeyValue label={t('paper.rkCurrentDrawdown')}><span className="mono">{fmtPctAbs(riskMetrics.current_drawdown, 2)}</span></KeyValue>
                  <KeyValue label={t('common.maxDrawdown')}><span className="mono">{fmtPctAbs(riskMetrics.max_drawdown, 2)}</span></KeyValue>
                  <KeyValue label={t('paper.singleName')}><span className="mono">{fmtWeight(riskMetrics.max_single_name_weight)}</span></KeyValue>
                  <KeyValue label={t('paper.cashRatio')}><span className="mono">{fmtWeight(riskMetrics.cash_ratio)}</span></KeyValue>
                  <KeyValue label={t('overview.turnover')}><span className="mono">{fmtX(riskMetrics.turnover)}</span></KeyValue>
                  <KeyValue label={t('paper.rkAnnualizedSharpe')}><span className="mono">{fmtRatioOrDash(riskMetrics.annualized_sharpe)}</span></KeyValue>
                  <KeyValue label={t('paper.staleValuation')}><span className="mono">{riskMetrics.stale_valuation_count ?? DASH}</span></KeyValue>
                  <KeyValue label={t('paper.suspension')}><span className="mono">{fmtPctAbs(riskMetrics.suspended_exposure, 2)}</span></KeyValue>
                  <KeyValue label={t('paper.frozenCashExposure')}><span className="mono">{fmtMoney(riskMetrics.frozen_cash)}</span></KeyValue>
                  <KeyValue label={t('paper.liquidityUnknown')}><span className="mono">{fmtWeight(riskMetrics.liquidity_exposure?.UNKNOWN)}</span></KeyValue>
                  <KeyValue label={t('paper.riskStateLabel')}>{acc.risk_state === 'PENDING_START' ? t('paper.statusPending') : acc.risk_state}</KeyValue>
                  <KeyValue label={t('paper.alertsLabel')}>{acc.counts?.risk_alerts ?? 0}</KeyValue>
                </div>
                {riskPending && <InfoNote tone="muted">{t('paper.rkPending')}</InfoNote>}
                {!riskPending && riskMetrics.annualized_sharpe === null && <InfoNote tone="muted">{t('paper.annualizedUnavailable')}</InfoNote>}
                {!riskPending && (acc.latest_alerts || []).length > 0 && (
                  <div className="space-y-1.5">
                    {acc.latest_alerts.map((al: any) => (
                      <div key={al.alert_id} className="text-[12px] flex items-center gap-2 flex-wrap">
                        <Badge variant={al.severity === 'WARNING' ? 'warn' : al.severity === 'CRITICAL' || al.severity === 'HIGH' ? 'danger' : 'neutral'}>{t(SEVERITY_KEYS[String(al.severity)] || 'paper.rkSeverity')}</Badge>
                        <span className="mono">{al.rule_id}</span>
                        <span className="text-muted">{lang === 'zh' && isNum(al.value) && isNum(al.threshold) ? t('paper.rkAlertPattern', { metric: al.metric, value: fmtRatioOrDash(al.value), threshold: fmtRatioOrDash(al.threshold) }) : al.message}</span>
                      </div>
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
                      <tr key={i}><td className="mono" title={c.name}>{localizeKnown(c.name, lang)}</td><td><StatusBadge status={c.ok ? 'PASS' : 'FAIL'} /></td><td className="num">{c.expected ?? DASH}</td><td className="num">{c.actual ?? DASH}</td></tr>
                    ))}
                  </tbody>
                </table>
                {acc.accounting_reconciliation && (
                  <details className="mt-3 border-t border-border pt-2" data-testid="independent-recon">
                    <summary className="cursor-pointer text-[12px] font-medium flex items-center gap-2 flex-wrap">
                      {t('paper.independentRecon')}
                      <Badge variant={acc.accounting_reconciliation.ok ? 'ok' : 'danger'}>{acc.accounting_reconciliation.status}</Badge>
                      <span className="text-[11px] text-muted">errors={acc.accounting_reconciliation.n_errors} warnings={acc.accounting_reconciliation.n_warnings} {acc.accounting_reconciliation.date || ''}</span>
                    </summary>
                    <div className="mt-2 space-y-2 text-[11.5px]">
                      <div className="text-muted">{t('paper.reconErrors')}: {(acc.accounting_reconciliation.errors || []).length === 0 ? DASH : ''}</div>
                      {(acc.accounting_reconciliation.errors || []).slice(0, 20).map((e: any, i: number) => (
                        <div key={i} className="text-danger mono break-all">{e.date} {e.account_id} {e.code} {e.field}: expected={String(e.expected)} actual={String(e.actual)}</div>
                      ))}
                      <div className="text-muted">{t('paper.reconWarnings')}: {(acc.accounting_reconciliation.warnings || []).length === 0 ? DASH : ''}</div>
                      {(acc.accounting_reconciliation.warnings || []).slice(0, 20).map((w: any, i: number) => (
                        <div key={i} className="text-warn mono break-all">{w.date} {w.account_id} {w.code} {w.field}: expected={String(w.expected)} actual={String(w.actual)}</div>
                      ))}
                      {acc.accounting_reconciliation.totals && (
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-2 pt-1">
                          <KeyValue label="cash" mono>{fmtMoney(acc.accounting_reconciliation.totals.cash)}</KeyValue>
                          <KeyValue label="market_value" mono>{fmtMoney(acc.accounting_reconciliation.totals.market_value)}</KeyValue>
                          <KeyValue label="total_equity" mono>{fmtMoney(acc.accounting_reconciliation.totals.total_equity)}</KeyValue>
                          <KeyValue label="exp_cash_rebuilt" mono>{fmtMoney(acc.accounting_reconciliation.totals.exp_cash_rebuilt)}</KeyValue>
                        </div>
                      )}
                    </div>
                  </details>
                )}
              </div>
            )}
          </Panel>
        )}
        {tab === 'meta' && (
          <Panel title={t('experiments.config')}>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <KeyValue label={t('common.account')} mono>{acc.account_id}</KeyValue>
              <KeyValue label={t('common.strategy')} mono>{strategyLabel(acc.strategy_id, lang)}</KeyValue>
              <KeyValue label={t('research.version')} mono>{acc.strategy_version}</KeyValue>
              <KeyValue label={t('paper.metaStrategyHash')} mono>{acc.strategy_content_hash}</KeyValue>
              <KeyValue label={t('paper.metaBenchmark')}>{acc.benchmark_id}</KeyValue>
              <KeyValue label={t('paper.metaCurrency')}>{acc.currency}</KeyValue>
              <KeyValue label={t('paper.metaInception')} mono>{fmtDate(acc.inception_date)}</KeyValue>
              <KeyValue label={t('paper.metaCurrentTradingDate')} mono>{fmtDate(acc.current_trading_date)}</KeyValue>
              <KeyValue label={t('paper.metaProtocolVersion')} mono>{acc.protocol_version || DASH}</KeyValue>
              <KeyValue label={t('paper.metaRebalance')}>{acc.rebalance_frequency || DASH} / {acc.rebalance_every_n ?? DASH}</KeyValue>
              <KeyValue label={t('paper.metaLastRebalanceSignal')} mono>{fmtDate(acc.last_rebalance_signal_date)}</KeyValue>
              <KeyValue label={t('paper.metaLastTargetHash')} mono>{acc.last_target_hash || DASH}</KeyValue>
              <KeyValue label={t('paper.metaRealizedPnl')}>{fmtMoney(acc.realized_pnl_cny)}</KeyValue>
              <KeyValue label={t('paper.metaUnrealizedPnl')}>{fmtMoney(acc.unrealized_pnl_cny)}</KeyValue>
              <KeyValue label={t('paper.metaTotalCost')}>{fmtMoney(acc.total_cost_cny)}</KeyValue>
              <KeyValue label={t('paper.metaAccumulatedDividend')}>{fmtMoney(acc.accumulated_dividend_cny)}</KeyValue>
              <KeyValue label={t('paper.metaFrozenCash')}>{fmtMoney(acc.frozen_cash_cny)}</KeyValue>
              <KeyValue label={t('paper.metaUnsettledCash')}>{fmtMoney(acc.unsettled_cash_cny)}</KeyValue>
              <KeyValue label={t('paper.metaCreated')} mono>{fmtDateTime(acc.created_at)}</KeyValue>
              <KeyValue label={t('paper.metaUpdated')} mono>{fmtDateTime(acc.updated_at)}</KeyValue>
              <KeyValue label={t('paper.metaCounts')}><span className="mono text-[11.5px]">{JSON.stringify(acc.counts)}</span></KeyValue>
              <KeyValue label={t('paper.metaConfig')}><span className="mono text-[11.5px] break-all">{JSON.stringify(acc.config)}</span></KeyValue>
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
