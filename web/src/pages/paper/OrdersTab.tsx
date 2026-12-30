import { useMemo, useState } from 'react';
import { Filter, Search } from 'lucide-react';
import { useApiQuery, useDebounced } from '../../api/hooks';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { Badge, Button, Drawer, EmptyState, ErrorState, InfoNote, Input, KeyValue, JsonBlock, Panel, Pagination, Select, StatusBadge } from '../../components/ui';
import { useI18n, useT } from '../../i18n';
import { DASH, fmtDateTime, fmtInt, fmtMoney, fmtPct, fmtWeight } from '../../lib/format';
import { localizeKnown } from '../../lib/localize';

const ORDER_STATUSES = ['FILLED', 'PARTIALLY_FILLED', 'REJECTED', 'DEFERRED', 'CANCELLED'];
const orderStatusLabel = (t: (k: string) => string, s: string) => t(`paper.orderStatus.${s}`) || s;

export default function OrdersTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 300);
  const [orderId, setOrderId] = useState<string | null>(null);
  const limit = 50;
  const offset = Number(filters.offset || 0) || 0;
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const params = { account_id: filters.account || undefined, status: filters.status || undefined, side: filters.side || undefined, q: qDeb || undefined, limit, offset };
  const { data, isLoading, error, refetch } = useApiQuery<any>('orders', '/orders', params, { keepPrevious: true });

  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'order_id', header: t('paper.orderId'), cell: (r) => <span className="mono link">{r.order_id}</span>, accessor: (r) => r.order_id },
    { key: 'account_id', header: t('common.account'), cell: (r) => <span className="mono">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'symbol', header: t('common.symbol'), cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'side', header: t('paper.side'), cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side === 'BUY' ? `${t('status.BUY')} BUY` : `${t('status.SELL')} SELL`}</Badge>, accessor: (r) => r.side },
    { key: 'requested_quantity', header: t('paper.requested'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.requested_quantity)}</span>, accessor: (r) => r.requested_quantity },
    { key: 'filled_quantity', header: t('paper.filled'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.filled_quantity)}</span>, accessor: (r) => r.filled_quantity },
    { key: 'remaining_quantity', header: t('paper.remaining'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.remaining_quantity)}</span>, accessor: (r) => r.remaining_quantity },
    { key: 'average_fill_price_cny', header: t('paper.fillPrice'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.average_fill_price_cny)}</span>, accessor: (r) => r.average_fill_price_cny },
    { key: 'target_weight', header: t('paper.targetWeight'), align: 'right', cell: (r) => <span className="num">{fmtWeight(r.target_weight)}</span>, accessor: (r) => r.target_weight },
    { key: 'status', header: t('common.status'), width: 88, cell: (r) => <StatusBadge status={r.status} label={orderStatusLabel(t, r.status)} />, accessor: (r) => r.status },
    { key: 'reject_reason', header: t('paper.rejectReason'), cell: (r) => <span className="text-muted text-[11.5px] truncate max-w-[120px] inline-block" title={r.reject_reason || ''}>{r.reject_reason || DASH}</span>, accessor: (r) => r.reject_reason },
    { key: 'trading_date', header: t('common.date'), cell: (r) => <span className="mono">{r.trading_date || DASH}</span>, accessor: (r) => r.trading_date },
  ], [t]);

  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Filter size={13} className="text-muted" />
          <Select className="!h-7 !text-[12px]" value={filters.account || ''} onChange={(e) => update({ account: e.target.value || null, offset: null })} aria-label={t('common.account')}>
            <option value="">{t('paper.allAccounts')}</option>
            {(accountsRes.data?.items || []).map((a: any) => <option key={a.account_id} value={a.account_id}>{a.account_id} · {a.strategy_id}</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.status || ''} onChange={(e) => update({ status: e.target.value || null, offset: null })} aria-label={t('common.status')}>
            <option value="">{t('common.status')}: {t('common.all')}</option>
            {ORDER_STATUSES.map((s) => <option key={s} value={s}>{orderStatusLabel(t, s)} ({s})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.side || ''} onChange={(e) => update({ side: e.target.value || null, offset: null })} aria-label={t('paper.side')}>
            <option value="">{t('paper.allSides')}</option>
            <option value="BUY">{t('status.BUY')} BUY</option>
            <option value="SELL">{t('status.SELL')} SELL</option>
          </Select>
          <div className="relative">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
            <Input className="!h-7 !text-[12px] pl-7 w-[190px]" placeholder={`${t('paper.orderId')} / ${t('common.symbol')}`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          </div>
          <div className="flex-1" />
          <div className="flex items-center gap-1.5 flex-wrap">
            {Object.entries(data?.status_counts || {}).map(([s, n]) => (
              <button key={s} type="button" onClick={() => update({ status: filters.status === s ? null : s, offset: null })} className="cursor-pointer">
                <StatusBadge status={s} label={`${orderStatusLabel(t, s)} ${n}`} className={filters.status === s ? 'ring-1 ring-brand' : ''} />
              </button>
            ))}
          </div>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />
        ) : (
          <>
            <DataTable columns={columns} rows={data?.items || []} rowKey={(r) => r.order_id} onRowClick={(r) => setOrderId(r.order_id)} loading={isLoading} maxHeight={560} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <InfoNote>{data?.note ? localizeKnown(data.note, lang) : t('common.readOnly')}</InfoNote>
      <OrderDrawer orderId={orderId} onClose={() => setOrderId(null)} />
    </div>
  );
}

function OrderDrawer({ orderId, onClose }: { orderId: string | null; onClose: () => void }) {
  const t = useT();
  const { data, isLoading, error, refetch } = useApiQuery<any>(`order-${orderId}`, `/orders/${orderId}`, undefined, { enabled: !!orderId });
  const order = data?.order;
  const signal = data?.signal;
  return (
    <Drawer open={!!orderId} onClose={onClose} title={`${t('paper.orderDetail')} · ${orderId || ''}`} subtitle={order ? `${order.account_id} · ${order.symbol} ${order.symbol_name || ''} · ${order.trading_date}` : undefined} width={620}>
      {isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
      {error && <ErrorState error={error} onRetry={() => refetch()} />}
      {data && order && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 flex-wrap">
            <StatusBadge status={order.status} label={orderStatusLabel(t, order.status)} />
            <Badge variant={order.side === 'BUY' ? 'up' : 'down'}>{order.side === 'BUY' ? `${t('status.BUY')} BUY` : `${t('status.SELL')} SELL`}</Badge>
            <span className="text-[11.5px] text-muted">{t('paper.brokerModel')}: <span className="mono">{order.broker_model}</span></span>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
            <KeyValue label={t('paper.orderId')} mono>{order.order_id}</KeyValue>
            <KeyValue label={t('common.account')} mono>{order.account_id}</KeyValue>
            <KeyValue label={t('common.symbol')} mono>{order.symbol} {order.symbol_name || ''}</KeyValue>
            <KeyValue label={t('paper.side')}>{order.side}</KeyValue>
            <KeyValue label={t('paper.requested')}>{fmtInt(order.requested_quantity)}</KeyValue>
            <KeyValue label={t('paper.filled')}>{fmtInt(order.filled_quantity)}</KeyValue>
            <KeyValue label={t('paper.remaining')}>{fmtInt(order.remaining_quantity)}</KeyValue>
            <KeyValue label={t('paper.fillRatio')}>{fmtPct(order.fill_ratio)}</KeyValue>
            <KeyValue label={t('paper.refPrice')}>{fmtMoney(order.reference_price_cny)}</KeyValue>
            <KeyValue label={t('paper.fillPrice')}>{fmtMoney(order.average_fill_price_cny)}</KeyValue>
            <KeyValue label={t('paper.targetWeight')}>{fmtWeight(order.target_weight)}</KeyValue>
            <KeyValue label={t('paper.fees')}>{fmtMoney(order.cost_cny)}</KeyValue>
            <KeyValue label={t('paper.rejectReason')}>{order.reject_reason || DASH}</KeyValue>
            <KeyValue label={t('paper.sourceSignal')}>{order.source_signal || DASH}</KeyValue>
            <KeyValue label={t('paper.submittedAt')}>{fmtDateTime(order.submitted_at)}</KeyValue>
          </div>
          {order.reject_reason && <InfoNote tone="warn">{t('paper.rejectReason')}: {order.reject_reason}</InfoNote>}
          {signal && (
            <div>
              <div className="section-label mb-1.5">{t('paper.originalSignal')}</div>
              <div className="panel p-2.5 grid grid-cols-2 md:grid-cols-3 gap-2.5">
                <KeyValue label={t('paper.strategy')}>{signal.strategy_id} <span className="mono text-muted">v{signal.strategy_version}</span></KeyValue>
                <KeyValue label={t('paper.signalDate')} mono>{signal.signal_date}</KeyValue>
                <KeyValue label={t('paper.targetDate')} mono>{signal.target_execution_date}</KeyValue>
                <KeyValue label={t('common.dataVersion')} mono>{signal.data_version || DASH}</KeyValue>
                <KeyValue label={t('paper.targetWeight')}>{fmtWeight(signal.target_weight_for_symbol)}</KeyValue>
                <KeyValue label={t('forward.proofGrade')}>{signal.provenance || DASH}</KeyValue>
                <KeyValue label={t('forward.contentHash')} mono>{signal.content_hash}</KeyValue>
              </div>
            </div>
          )}
          <div>
            <div className="section-label mb-1.5">{t('paper.orderTimeline')} ({data.timeline?.length || 0})</div>
            {(data.timeline || []).length === 0 ? <div className="text-[12px] text-muted">—</div> : (
              <ol className="relative border-l border-border ml-1.5 space-y-2">
                {data.timeline.map((ev: any, i: number) => (
                  <li key={i} className="pl-3">
                    <div className="absolute -left-[3.5px] w-[7px] h-[7px] rounded-full bg-brand mt-1.5" />
                    <div className="text-[12px] font-medium">{ev.event}</div>
                    <div className="text-[10.5px] text-muted mono">{fmtDateTime(ev.ts)}</div>
                    {ev.detail && Object.keys(ev.detail || {}).length > 0 && <div className="text-[11px] text-muted mt-0.5 break-all">{JSON.stringify(ev.detail)}</div>}
                  </li>
                ))}
              </ol>
            )}
          </div>
          <div>
            <div className="section-label mb-1.5">{t('paper.trades')} ({data.trades?.length || 0})</div>
            {(data.trades || []).length === 0 ? <div className="text-[12px] text-muted">{DASH}</div> : (
              <div className="space-y-1.5">
                {data.trades.map((tr: any) => (
                  <div key={tr.trade_id} className="panel p-2 grid grid-cols-2 md:grid-cols-4 gap-2">
                    <KeyValue label={t('paper.tradeId')} mono>{tr.trade_id}</KeyValue>
                    <KeyValue label={t('paper.quantity')}>{fmtInt(tr.quantity)}</KeyValue>
                    <KeyValue label={t('paper.price')}>{fmtMoney(tr.price_cny)}</KeyValue>
                    <KeyValue label={t('paper.totalCost')}>{fmtMoney(tr.total_cost_cny)}</KeyValue>
                  </div>
                ))}
              </div>
            )}
          </div>
          {order.meta && Object.keys(order.meta).length > 0 && (
            <div><div className="section-label mb-1.5">{t('paper.meta')}</div><JsonBlock value={order.meta} /></div>
          )}
        </div>
      )}
    </Drawer>
  );
}
