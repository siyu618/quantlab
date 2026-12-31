import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Filter, Search, Wallet } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, InfoNote, Input, Kpi, Panel, Segmented, Select, StatusBadge, Tabs, ToneValue } from '../components/ui';
import { useI18n } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { strategyDisplayName } from '../lib/strategies';
import { DASH, fmtMoney, fmtNav, fmtPct, fmtPctAbs, fmtWeight, fmtX, isNum, toneClass } from '../lib/format';
import AttributionTab from './paper/AttributionTab';
import LedgerTab from './paper/LedgerTab';
import OrdersTab from './paper/OrdersTab';
import PositionsTab from './paper/PositionsTab';
import RiskTab from './paper/RiskTab';
import TradesTab from './paper/TradesTab';

const TABS = ['accounts', 'positions', 'orders', 'trades', 'ledger', 'attribution', 'risk'];

export default function PaperPage() {
  const { t, lang } = useI18n();
  const [params, update] = useUrlParams(['tab', 'account', 'status', 'side', 'q', 'profit', 'industry', 'valuation', 'frozen', 'event', 'date', 'offset', 'portfolio']);
  const tab = TABS.includes(params.tab) ? params.tab : 'accounts';
  const setTab = (k: string) => update({ tab: k === 'accounts' ? null : k, offset: null });
  return (
    <PageBody>
      <PageHeader
        title={t('paper.title')}
        subtitle={t('paper.subtitle')}
        meta={<span>{t('common.readOnly')} · {t('common.nullHint')}</span>}
      />
      <Tabs
        className="mb-3.5"
        value={tab}
        onChange={setTab}
        items={[
          { key: 'accounts', label: t('paper.tabs.accounts') },
          { key: 'positions', label: t('paper.tabs.positions') },
          { key: 'orders', label: t('paper.tabs.orders') },
          { key: 'trades', label: t('paper.tabs.trades') },
          { key: 'ledger', label: t('paper.tabs.ledger') },
          { key: 'attribution', label: t('paper.tabs.attribution') },
          { key: 'risk', label: t('paper.tabs.risk') },
        ]}
      />
      {tab === 'accounts' && <AccountsTab filters={params} update={update} />}
      {tab === 'positions' && <PositionsTab filters={params} update={update} />}
      {tab === 'orders' && <OrdersTab filters={params} update={update} />}
      {tab === 'trades' && <TradesTab filters={params} update={update} />}
      {tab === 'ledger' && <LedgerTab filters={params} update={update} />}
      {tab === 'attribution' && <AttributionTab filters={params} update={update} />}
      {tab === 'risk' && <RiskTab filters={params} update={update} />}
    </PageBody>
  );
}

function AccountsTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { t, lang } = useI18n();
  const navigate = useNavigate();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const portfolio = filters.portfolio || 'all';
  const { data, isLoading, error, refetch } = useApiQuery<any>('accounts', '/accounts', { portfolio: portfolio === 'all' ? undefined : portfolio, status: filters.status || undefined, q: qDeb || undefined, limit: 100 }, { keepPrevious: true });
  const bmQ = useApiQuery<any>('benchmark-check', '/benchmark-check');
  const items = data?.items || [];
  const tradable = items.filter((a: any) => a.account_type === 'PAPER');
  const totalEquity = tradable.reduce((s: number, a: any) => s + (a.total_equity_cny || 0), 0);
  const initial = tradable.reduce((s: number, a: any) => s + (a.initial_capital_cny || 0), 0);
  const hasHistory = tradable.some((a: any) => a.cumulative_return !== null && a.cumulative_return !== undefined);
  const paperAcctStatuses = items.filter((a: any) => a.account_type === 'PAPER').map((a: any) => a.accounting_reconciliation?.status).filter(Boolean);
  const acctBadge: { label: string; variant: 'ok' | 'warn' | 'danger' | 'neutral' } = paperAcctStatuses.length === 0
    ? { label: DASH, variant: 'neutral' }
    : paperAcctStatuses.includes('SYNTHETIC_DEMO')
      ? { label: paperAcctStatuses[0], variant: 'warn' }
      : paperAcctStatuses.every((x: string) => x === 'PASS')
        ? { label: 'PASS', variant: 'ok' }
        : paperAcctStatuses.includes('FAIL')
          ? { label: 'FAIL', variant: 'danger' }
          : { label: paperAcctStatuses[0], variant: 'neutral' };

  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'account_id', header: t('overview.accountId'), width: 80, cell: (r) => <span className="mono link" title={r.name || r.account_id}>{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'strategy_id', header: t('common.strategy'), width: 176, cell: (r) => <span className="block min-w-0" title={r.strategy_id}><span className="font-medium block truncate">{strategyDisplayName(r.strategy_id, lang)}</span><span className="mono text-[10px] text-muted block truncate">{r.strategy_id}</span></span>, accessor: (r) => r.strategy_id },
    { key: 'account_type', header: t('paper.accountType'), width: 82, cell: (r) => <StatusBadge status={r.account_type === 'PAPER' ? 'ACTIVE' : 'PENDING'} label={r.account_type === 'PAPER' ? t('paper.paper') : t('paper.benchmark')} />, accessor: (r) => r.account_type },
    { key: 'status', header: t('common.status'), width: 84, cell: (r) => <StatusBadge status={r.status} />, accessor: (r) => r.status },
    { key: 'nav', header: t('common.nav'), align: 'right', width: 78, cell: (r) => <span className="mono">{fmtNav(r.nav)}</span>, accessor: (r) => r.nav },
    { key: 'total_equity_cny', header: t('paper.totalEquity'), align: 'right', width: 100, cell: (r) => <span className="num">{fmtMoney(r.total_equity_cny)}</span>, accessor: (r) => r.total_equity_cny },
    { key: 'daily_return', header: t('paper.dailyReturn'), align: 'right', width: 76, cell: (r) => <ToneValue v={r.daily_return} />, accessor: (r) => r.daily_return },
    { key: 'cumulative_return', header: t('paper.cumulativeReturn'), align: 'right', width: 84, cell: (r) => <ToneValue v={r.cumulative_return} />, accessor: (r) => r.cumulative_return },
    { key: 'benchmark_return', header: t('paper.benchmarkReturn'), align: 'right', width: 86, cell: (r) => <span className="num" title={r.benchmark_interval || ''}>{fmtPct(r.benchmark_return)}</span>, accessor: (r) => r.benchmark_return },
    { key: 'excess_return_arithmetic', header: t('paper.arithmeticExcess'), align: 'right', width: 88, cell: (r) => <span title={r.benchmark_status || ''}><ToneValue v={r.excess_return_arithmetic} /></span>, accessor: (r) => r.excess_return_arithmetic },
    { key: 'max_drawdown', header: t('common.maxDrawdown'), align: 'right', width: 70, cell: (r) => <span className="num text-muted">{fmtPctAbs(r.max_drawdown, 2)}</span>, accessor: (r) => r.max_drawdown },
    { key: 'holdings_count', header: t('paper.holdingsCount'), align: 'right', width: 52, cell: (r) => <span className="num">{r.holdings_count}</span>, accessor: (r) => r.holdings_count },
    { key: 'cash_ratio', header: t('paper.cashRatio'), align: 'right', width: 68, cell: (r) => <span className="num">{fmtWeight(r.cash_ratio)}</span>, accessor: (r) => r.cash_ratio },
    { key: 'turnover', header: t('paper.turnover'), align: 'right', width: 58, cell: (r) => <span className="num">{fmtX(r.turnover)}</span>, accessor: (r) => r.turnover },
    { key: 'risk_state', header: t('paper.riskState'), width: 78, cell: (r) => <StatusBadge status={r.risk_state === 'NORMAL' ? 'NORMAL' : r.risk_state === 'PENDING_START' ? 'PENDING_START' : r.risk_state === 'ALERT' ? 'ALERT' : 'UNKNOWN'} />, accessor: (r) => r.risk_state },
  ], [t]);

  return (
    <div className="space-y-3.5">
      <section className="panel kpi-auto-grid divide-x divide-y divide-border">
        <Kpi label={t('paper.accounts')} value={<span className="text-left">{data?.summary?.n_accounts ?? DASH}</span>} sub={`${t('paper.paper')}: ${data?.summary?.n_tradable ?? DASH} · ${t('paper.benchmark')}: ${data?.summary?.n_benchmark ?? DASH}`} />
        <Kpi label={t('overview.totalAssets')} value={<span className="text-left">{fmtMoney(totalEquity)}</span>} sub={`${t('overview.initialCapital')}: ${fmtMoney(initial)}`} hint={t('overview.aggMethod')} />
        <Kpi label={t('paper.cumulativeReturn')} value={<span className={toneClass(hasHistory ? (initial ? totalEquity / initial - 1 : null) : null)}>{hasHistory ? fmtPct(totalEquity / initial - 1) : DASH}</span>} sub={hasHistory ? t('overview.aggregate') : t('paper.pendingStartHint')} />
        <Kpi label={t('common.status')} value={<span className="text-left text-[15px]">{Object.entries(data?.summary?.status_counts || {}).map(([s, n]) => `${s} ${n}`).join(' · ') || DASH}</span>} sub={t('common.latestTradingDay') + ': ' + (items[0]?.last_nav_date || DASH)} />
        <Kpi label={t('paper.realizedPnl')} value={<span className="text-left">{fmtMoney(tradable.reduce((s: number, a: any) => s + (a.realized_pnl_cny || 0), 0))}</span>} sub={t('overview.aggShort', { n: data?.summary?.n_tradable ?? DASH, b: data?.summary?.n_benchmark ?? DASH })} />
        <Kpi label={t('paper.marketValue')} value={<span className="text-left">{fmtMoney(tradable.reduce((s: number, a: any) => s + (a.market_value_cny || 0), 0))}</span>} sub={t('overview.aggregate')} />
      </section>
      {bmQ.data && (
        <section className="panel px-3.5 py-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px]" data-testid="paper-benchmark-strip">
          <span className="font-medium">{t('overview.benchmarkStripTitle')} <Badge variant={bmQ.data.status === 'READY' ? 'ok' : bmQ.data.status === 'SYNTHETIC_DEMO' ? 'warn' : 'neutral'}>{bmQ.data.status}</Badge></span>
          <span className="text-muted">{t('overview.benchmarkInterval')}: <span className="mono text-ink">{bmQ.data.aggregate?.benchmark_interval || DASH}</span></span>
          <span className="text-muted">{t('overview.absoluteReturn')}: <span className="mono text-ink">{fmtPct(bmQ.data.aggregate?.absolute_return)}</span></span>
          <span className="text-muted">{t('overview.benchmarkReturn')}: <span className="mono text-ink">{fmtPct(bmQ.data.aggregate?.benchmark_return)}</span></span>
          <span className="text-muted">{t('overview.arithmeticExcess')}: <span className="mono text-ink">{fmtPct(bmQ.data.aggregate?.arithmetic_excess_return)}</span></span>
          <span className="text-muted">{t('overview.geometricRelative')}: <span className="mono text-ink">{fmtPct(bmQ.data.aggregate?.geometric_relative_return)}</span></span>
          <span className="text-muted">{t('paper.accountingStatus')}: <Badge variant={acctBadge.variant}>{acctBadge.label}</Badge></span>
        </section>
      )}
      {!hasHistory && <InfoNote tone="muted">{t('paper.pendingStartHint')}</InfoNote>}
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Filter size={13} className="text-muted" />
          <Segmented size="sm" value={portfolio as any} onChange={(v) => update({ portfolio: v === 'all' ? null : v })} options={[{ value: 'all', label: t('common.all') }, { value: 'tradable', label: t('paper.paper') }, { value: 'benchmark', label: t('paper.benchmark') }]} />
          <Select className="!h-7 !text-[12px]" value={filters.status || ''} onChange={(e) => update({ status: e.target.value || null })}>
            <option value="">{t('common.status')}: {t('common.all')}</option>
            <option value="PENDING_START">PENDING_START</option>
            <option value="ACTIVE">ACTIVE</option>
            <option value="RECONCILIATION_BLOCKED">RECONCILIATION_BLOCKED</option>
          </Select>
          <div className="relative">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
            <Input className="!h-7 !text-[12px] pl-7 w-[190px]" placeholder={`${t('common.account')} / ${t('common.strategy')}`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null }); }} />
          </div>
          <div className="flex-1" />
          <Button size="sm" onClick={() => navigate('/paper?tab=positions')}><Wallet size={12} /> {t('paper.positions')}</Button>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <DataTable
            columns={columns}
            rows={items}
            rowKey={(r) => r.account_id}
            onRowClick={(r) => navigate(`/paper/accounts/${r.account_id}`)}
            loading={isLoading}
            maxHeight={560}
          />
        )}
      </Panel>
      <InfoNote>{t('overview.aggShort', { n: data?.summary?.n_tradable ?? DASH, b: data?.summary?.n_benchmark ?? DASH })} · {t('common.nullHint')}</InfoNote>
    </div>
  );
}
