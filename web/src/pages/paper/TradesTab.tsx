import { useMemo, useState } from 'react';
import { Filter, Search } from 'lucide-react';
import { useApiQuery, useDebounced } from '../../api/hooks';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { Badge, EmptyState, ErrorState, InfoNote, Input, Panel, Pagination, Select } from '../../components/ui';
import { useT } from '../../i18n';
import { DASH, fmtDateTime, fmtInt, fmtMoney } from '../../lib/format';

export default function TradesTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 300);
  const limit = 50;
  const offset = Number(filters.offset || 0) || 0;
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const { data, isLoading, error, refetch } = useApiQuery<any>('trades', '/trades', { account_id: filters.account || undefined, side: filters.side || undefined, q: qDeb || undefined, limit, offset }, { keepPrevious: true });
  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'trade_id', header: t('paper.tradeId'), cell: (r) => <span className="mono">{r.trade_id}</span>, accessor: (r) => r.trade_id },
    { key: 'order_id', header: t('paper.orderId'), cell: (r) => <span className="mono text-muted">{r.order_id}</span>, accessor: (r) => r.order_id },
    { key: 'account_id', header: t('common.account'), cell: (r) => <span className="mono">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'symbol', header: t('common.symbol'), cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'side', header: t('paper.side'), cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side}</Badge>, accessor: (r) => r.side },
    { key: 'quantity', header: t('paper.quantity'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.quantity)}</span>, accessor: (r) => r.quantity },
    { key: 'price_cny', header: t('paper.price'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.price_cny)}</span>, accessor: (r) => r.price_cny },
    { key: 'notional_cny', header: t('paper.notional'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.notional_cny)}</span>, accessor: (r) => r.notional_cny },
    { key: 'commission_cny', header: t('paper.commission'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.commission_cny)}</span>, accessor: (r) => r.commission_cny },
    { key: 'stamp_duty_cny', header: t('paper.stampDuty'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.stamp_duty_cny)}</span>, accessor: (r) => r.stamp_duty_cny },
    { key: 'transfer_fee_cny', header: t('paper.transferFee'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.transfer_fee_cny)}</span>, accessor: (r) => r.transfer_fee_cny },
    { key: 'slippage_cost_cny', header: t('paper.slippage'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.slippage_cost_cny)}</span>, accessor: (r) => r.slippage_cost_cny },
    { key: 'total_cost_cny', header: t('paper.totalCost'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.total_cost_cny)}</span>, accessor: (r) => r.total_cost_cny },
    { key: 'trading_date', header: t('common.date'), cell: (r) => <span className="mono">{r.trading_date}</span>, accessor: (r) => r.trading_date },
    { key: 'executed_at', header: 'Executed', cell: (r) => <span className="mono text-[11px] text-muted">{fmtDateTime(r.executed_at)}</span>, accessor: (r) => r.executed_at },
  ], [t]);
  const s = data?.summary;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Filter size={13} className="text-muted" />
          <Select className="!h-7 !text-[12px]" value={filters.account || ''} onChange={(e) => update({ account: e.target.value || null, offset: null })}>
            <option value="">{t('paper.allAccounts')}</option>
            {(accountsRes.data?.items || []).map((a: any) => <option key={a.account_id} value={a.account_id}>{a.account_id} · {a.strategy_id}</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.side || ''} onChange={(e) => update({ side: e.target.value || null, offset: null })}>
            <option value="">{t('paper.allSides')}</option>
            <option value="BUY">{t('status.BUY')} BUY</option>
            <option value="SELL">{t('status.SELL')} SELL</option>
          </Select>
          <div className="relative">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
            <Input className="!h-7 !text-[12px] pl-7 w-[200px]" placeholder={`${t('paper.tradeId')} / ${t('common.symbol')}`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          </div>
        </div>
        {s && data?.total > 0 && (
          <div className="flex flex-wrap gap-x-5 gap-y-1 px-3.5 py-2 border-b border-border text-[11.5px] text-muted">
            <span>{t('paper.notional')}: <span className="mono text-ink">{fmtMoney(s.total_notional_cny)}</span></span>
            <span>{t('paper.commission')}: <span className="mono text-ink">{fmtMoney(s.total_commission_cny)}</span></span>
            <span>{t('paper.stampDuty')}: <span className="mono text-ink">{fmtMoney(s.total_stamp_duty_cny)}</span></span>
            <span>{t('paper.transferFee')}: <span className="mono text-ink">{fmtMoney(s.total_transfer_fee_cny)}</span></span>
            <span>{t('paper.slippage')}: <span className="mono text-ink">{fmtMoney(s.total_slippage_cost_cny)}</span></span>
            <span>{t('paper.totalCost')}: <span className="mono text-ink">{fmtMoney(s.total_cost_cny)}</span></span>
          </div>
        )}
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />
        ) : (
          <>
            <DataTable columns={columns} rows={data?.items || []} rowKey={(r) => r.trade_id} loading={isLoading} maxHeight={560} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <InfoNote>{data?.note || DASH} · {t('common.readOnly')}</InfoNote>
    </div>
  );
}
