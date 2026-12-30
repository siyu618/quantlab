import { useMemo, useState } from 'react';
import { Filter, Search, ShieldCheck, ShieldAlert } from 'lucide-react';
import { useApiQuery, useDebounced } from '../../api/hooks';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { Badge, EmptyState, ErrorState, InfoNote, Input, KeyValue, Panel, Pagination, Select, StatusBadge, SuccessIcon } from '../../components/ui';
import { DASH, fmtInt, fmtMoney, fmtSignedMoney } from '../../lib/format';
import { localizeKnown } from '../../lib/localize';
import { useI18n } from '../../i18n';

export default function LedgerTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 300);
  const limit = 50;
  const offset = Number(filters.offset || 0) || 0;
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const { data, isLoading, error, refetch } = useApiQuery<any>('ledger', '/ledger', { account_id: filters.account || undefined, event_type: filters.event || undefined, q: qDeb || undefined, limit, offset }, { keepPrevious: true });

  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'trading_date', header: t('common.date'), cell: (r) => <span className="mono">{r.trading_date}</span>, accessor: (r) => r.trading_date },
    { key: 'account_id', header: t('common.account'), cell: (r) => <span className="mono">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'event_type', header: t('paper.eventType'), cell: (r) => <Badge variant="neutral" className="font-mono">{r.event_type}</Badge>, accessor: (r) => r.event_type },
    { key: 'symbol', header: t('common.symbol'), cell: (r) => <span className="mono">{r.symbol || DASH}</span>, accessor: (r) => r.symbol },
    { key: 'quantity', header: t('paper.quantity'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.quantity)}</span>, accessor: (r) => r.quantity },
    { key: 'amount_cny', header: t('paper.amount'), align: 'right', cell: (r) => <span className="num">{fmtSignedMoney(r.amount_cny)}</span>, accessor: (r) => r.amount_cny },
    { key: 'fee_cny', header: t('paper.fees'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.fee_cny)}</span>, accessor: (r) => r.fee_cny },
    { key: 'cash_before_cny', header: t('paper.cashBefore'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.cash_before_cny)}</span>, accessor: (r) => r.cash_before_cny },
    { key: 'cash_after_cny', header: t('paper.cashAfter'), align: 'right', cell: (r) => <span className="num">{fmtMoney(r.cash_after_cny)}</span>, accessor: (r) => r.cash_after_cny },
    { key: 'position_before', header: t('paper.positionBefore'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.position_before)}</span>, accessor: (r) => r.position_before },
    { key: 'position_after', header: t('paper.positionAfter'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.position_after)}</span>, accessor: (r) => r.position_after },
    { key: 'source_event', header: t('paper.sourceCol'), cell: (r) => <span className="text-muted text-[11.5px] block max-w-[180px] truncate" title={r.source_event || ''}>{r.source_event || DASH}</span>, accessor: (r) => r.source_event },
    { key: 'order_id', header: t('paper.orderId'), cell: (r) => <span className="mono text-[11px] text-muted">{r.order_id || DASH}</span>, accessor: (r) => r.order_id },
  ], [t]);

  const recon = data?.reconciliation || [];
  return (
    <div className="space-y-3">
      {recon.length > 0 && (
        <Panel title={<><ShieldCheck size={14} /> {t('paper.reconciliationTitle')}</>} subtitle={t('common.readOnly')} noPadding>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 divide-x divide-y divide-border">
            {recon.map((r: any) => (
              <div key={r.account_id} className="p-3">
                <div className="flex items-center gap-2 mb-1.5">
                  <span className="mono text-[12.5px] font-semibold">{r.account_id}</span>
                  {r.ok ? <Badge variant="ok"><ShieldCheck size={11} /> {t('paper.reconOk')}</Badge> : <Badge variant="danger"><ShieldAlert size={11} /> {t('paper.reconFail')}</Badge>}
                  <span className="text-[11px] text-muted">{r.status}</span>
                </div>
                <div className="space-y-1">
                  {(r.checks || []).map((c: any, i: number) => (
                    <div key={i} className="flex items-start justify-between gap-2 text-[11.5px]">
                      <span className="flex items-center gap-1.5 text-muted min-w-0"><SuccessIcon ok={c.ok} /><span className="truncate" title={c.name}>{localizeKnown(c.name, lang)}</span></span>
                      <span className="mono text-[11px] text-muted shrink-0">
                        {c.ok ? t('paper.reconLabelOk') : (typeof c.diff === 'number' ? `diff ${fmtSignedMoney(c.diff, 2)}` : `diff ${fmtInt(c.broken_transitions ?? c.diff)}`)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Panel>
      )}
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Filter size={13} className="text-muted" />
          <Select className="!h-7 !text-[12px]" value={filters.account || ''} onChange={(e) => update({ account: e.target.value || null, offset: null })}>
            <option value="">{t('paper.allAccounts')}</option>
            {(accountsRes.data?.items || []).map((a: any) => <option key={a.account_id} value={a.account_id}>{a.account_id} · {a.strategy_id}</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.event || ''} onChange={(e) => update({ event: e.target.value || null, offset: null })}>
            <option value="">{t('paper.eventType')}: {t('common.all')}</option>
            {Object.keys(data?.event_types || {}).map((et) => <option key={et} value={et}>{et} ({data.event_types[et]})</option>)}
          </Select>
          <div className="relative">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
            <Input className="!h-7 !text-[12px] pl-7 w-[190px]" placeholder={`${t('common.symbol')} / ${t('paper.orderId')}`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          </div>
          <div className="flex-1" />
          <div className="flex items-center gap-1.5 flex-wrap max-w-full">
            {Object.entries(data?.event_types || {}).slice(0, 8).map(([et, n]) => (
              <button key={et} type="button" onClick={() => update({ event: filters.event === et ? null : et, offset: null })} className={`badge badge-neutral mono ${filters.event === et ? 'ring-1 ring-brand' : ''}`}>{et} {String(n)}</button>
            ))}
          </div>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />
        ) : (
          <>
            <DataTable columns={columns} rows={data?.items || []} rowKey={(r) => r.event_id} loading={isLoading} maxHeight={600} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
    </div>
  );
}
