import { useEffect, useMemo, useState } from 'react';
import { Filter, Search } from 'lucide-react';
import { useApiQuery, useDebounced } from '../../api/hooks';
import { DataTable, type DataColumn } from '../../components/DataTable';
import { Badge, EmptyState, ErrorState, InfoNote, Input, KeyValue, Panel, Pagination, Select } from '../../components/ui';
import { DASH, fmtDateTime, fmtInt, fmtMoney } from '../../lib/format';
import { localizeKnown } from '../../lib/localize';
import { useI18n } from '../../i18n';

export default function TradesTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const [qInput, setQInput] = useState(filters.q || '');
  const [selected, setSelected] = useState<any | null>(null);
  const qDeb = useDebounced(qInput, 300);
  useEffect(() => { setSelected(null); }, [filters.account, filters.side, qDeb, filters.offset]);
  const limit = 50;
  const offset = Number(filters.offset || 0) || 0;
  const accountsRes = useApiQuery<any>('accounts-all', '/accounts', { limit: 100 });
  const { data, isLoading, error, refetch } = useApiQuery<any>('trades', '/trades', { account_id: filters.account || undefined, side: filters.side || undefined, q: qDeb || undefined, limit, offset }, { keepPrevious: true });
  const auditQ = useApiQuery<any>('execution-audit', '/execution-audit', { account_id: filters.account || undefined });
  const audit = auditQ.data;
  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'trade_id', header: t('paper.tradeId'), width: 190, cell: (r) => (
      <div className="min-w-0 max-w-[186px]">
        <div className="mono truncate" title={r.trade_id}>{r.trade_id}</div>
        <div className="mono text-[10px] text-muted truncate" title={`${t('paper.orderId')}: ${r.order_id || ''}`}>{t('paper.orderId')}: {r.order_id || DASH}</div>
      </div>
    ), accessor: (r) => r.trade_id },
    { key: 'account_id', header: t('common.account'), width: 54, cell: (r) => <span className="mono">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'symbol', header: t('common.symbol'), width: 62, cell: (r) => <span className="mono">{r.symbol}</span>, accessor: (r) => r.symbol },
    { key: 'side', header: t('paper.side'), width: 52, cell: (r) => <Badge variant={r.side === 'BUY' ? 'up' : 'down'}>{r.side === 'BUY' ? `${t('status.BUY')} BUY` : `${t('status.SELL')} SELL`}</Badge>, accessor: (r) => r.side },
    { key: 'quantity', header: t('paper.quantity'), align: 'right', width: 72, cell: (r) => <span className="num">{fmtInt(r.quantity)}</span>, accessor: (r) => r.quantity },
    { key: 'reference_price_cny', header: t('paper.referencePrice'), align: 'right', width: 72, cell: (r) => <span className="num">{fmtMoney(r.reference_price_cny)}</span>, accessor: (r) => r.reference_price_cny },
    { key: 'execution_price_cny', header: t('paper.executionPrice'), align: 'right', width: 72, cell: (r) => <span className="num">{fmtMoney(r.execution_price_cny)}</span>, accessor: (r) => r.execution_price_cny },
    { key: 'price_cny', header: t('paper.effectivePrice'), align: 'right', width: 72, cell: (r) => <span className="num">{fmtMoney(r.price_cny)}</span>, accessor: (r) => r.price_cny },
    { key: 'notional_cny', header: t('paper.notional'), align: 'right', width: 92, cell: (r) => <span className="num">{fmtMoney(r.notional_cny)}</span>, accessor: (r) => r.notional_cny },
    { key: 'commission_cny', header: t('paper.commission'), align: 'right', width: 68, cell: (r) => <span className="num">{fmtMoney(r.commission_cny)}</span>, accessor: (r) => r.commission_cny },
    { key: 'stamp_duty_cny', header: t('paper.stampDuty'), align: 'right', width: 62, cell: (r) => <span className="num">{fmtMoney(r.stamp_duty_cny)}</span>, accessor: (r) => r.stamp_duty_cny },
    { key: 'transfer_fee_cny', header: t('paper.transferFee'), align: 'right', width: 62, cell: (r) => <span className="num">{fmtMoney(r.transfer_fee_cny)}</span>, accessor: (r) => r.transfer_fee_cny },
    { key: 'slippage_cost_cny', header: t('paper.slippage'), align: 'right', width: 62, cell: (r) => <span className="num">{fmtMoney(r.slippage_cost_cny)}</span>, accessor: (r) => r.slippage_cost_cny },
    { key: 'total_execution_cost_cny', header: t('paper.totalExecutionCost'), align: 'right', width: 82, cell: (r) => <span className="num font-medium">{fmtMoney(r.total_execution_cost_cny)}</span>, accessor: (r) => r.total_execution_cost_cny },
    { key: 'total_cost_cny', header: t('paper.totalCost'), align: 'right', width: 72, cell: (r) => <span className="num">{fmtMoney(r.total_cost_cny)}</span>, accessor: (r) => r.total_cost_cny },
    { key: 'trading_date', header: t('common.date'), width: 96, cell: (r) => (
      <div className="min-w-0 whitespace-nowrap">
        <div className="mono whitespace-nowrap">{r.trading_date}</div>
        <div className="mono text-[10px] text-muted whitespace-nowrap" title={fmtDateTime(r.executed_at)}>{fmtDateTime(r.executed_at).slice(11)}</div>
      </div>
    ), accessor: (r) => r.trading_date },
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
        {audit?.available && (
          <div className="px-3.5 py-2 border-b border-border text-[11.5px]" data-testid="execution-audit-strip">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="font-medium">{t('paper.fillAudit')} <Badge variant={audit.summary?.status === 'PASS' ? 'ok' : audit.summary?.status === 'WARNINGS' ? 'warn' : audit.summary?.status === 'SYNTHETIC_DEMO' ? 'warn' : 'neutral'}>{audit.summary?.status || audit.status}</Badge></span>
              <span className="text-muted">{t('paper.executionModel')}: <span className="mono text-ink">{audit.trades?.[0]?.execution_model_version || DASH}</span></span>
              <span className="text-muted">{t('paper.tradeCount')}: <span className="mono text-ink">{audit.summary?.n_trades}</span></span>
              <span className="text-muted">{t('paper.fillVsHighEffective')}: <span className="mono text-ink">{audit.summary?.n_above_day_high_effective}</span></span>
              <span className="text-muted">{t('paper.fillVsHighExecution')}: <span className="mono text-ink">{audit.summary?.n_above_day_high_execution}</span></span>
              <span className="text-muted">{t('paper.fillBelowLow')}: <span className="mono text-ink">{audit.summary?.n_below_day_low_effective}</span></span>
            </div>
            <div className="text-[10.5px] text-muted mt-1">{t('paper.abnormalFillNote')}</div>
            <details className="mt-1">
              <summary className="cursor-pointer text-muted">{t('paper.abnormalFills')} ({audit.summary?.abnormal_fills?.n_events ?? 0})</summary>
              <div className="mt-1 text-[10.5px] text-muted break-words">{audit.summary?.abnormal_fills?.explanation}</div>
              <div className="mt-1 overflow-x-auto max-h-32 overflow-y-auto">
                <table className="table-dense w-full text-[10.5px]">
                  <thead><tr><th>account</th><th>symbol</th><th>side</th><th>qty</th><th>open</th><th>high</th><th>low</th><th>ref</th><th>exec</th><th>effective</th></tr></thead>
                  <tbody>{(audit.summary?.abnormal_fills?.events || []).slice(0, 20).map((e: any) => (
                    <tr key={e.trade_id}><td>{e.account_id}</td><td className="mono">{e.symbol}</td><td>{e.side}</td><td className="num">{e.quantity}</td><td className="num">{e.bar_open}</td><td className="num">{e.bar_high}</td><td className="num">{e.bar_low}</td><td className="num">{e.reference_price}</td><td className="num">{e.execution_price}</td><td className="num">{e.effective_price}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            </details>
          </div>
        )}
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? (
          <EmptyState title={t('common.empty')} hint={t('paper.pendingStartHint')} />
        ) : (
          <>
            <div className="px-3.5 pt-1.5 text-[10.5px] text-muted">{t('paper.selectTradeHint')}</div>
            <DataTable columns={columns} rows={data?.items || []} rowKey={(r) => r.trade_id} loading={isLoading} maxHeight={520} onRowClick={(r) => setSelected(r)} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      {selected && (
        <Panel title={`${t('paper.tradeDetail')} · ${selected.trade_id}`} actions={<button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelected(null)}>{t('paper.collapse')}</button>}>
          <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3" data-testid="trade-execution-detail">
            <KeyValue label={t('paper.executionModelVersion')} mono>{selected.execution_model_version || DASH}</KeyValue>
            <KeyValue label={t('paper.referencePrice')} mono>{fmtMoney(selected.reference_price_cny)}</KeyValue>
            <KeyValue label={t('paper.executionPrice')} mono>{fmtMoney(selected.execution_price_cny)}</KeyValue>
            <KeyValue label={t('paper.effectivePrice')} mono>{fmtMoney(selected.effective_price_cny)}</KeyValue>
            <KeyValue label={t('paper.executionNotional')} mono>{fmtMoney(selected.execution_notional_cny)}</KeyValue>
            <KeyValue label={t('paper.effectiveNotional')} mono>{fmtMoney(selected.effective_notional_cny)}</KeyValue>
            <KeyValue label={t('paper.commission')} mono>{fmtMoney(selected.commission_cny)}</KeyValue>
            <KeyValue label={t('paper.stampDuty')} mono>{fmtMoney(selected.stamp_duty_cny)}</KeyValue>
            <KeyValue label={t('paper.transferFee')} mono>{fmtMoney(selected.transfer_fee_cny)}</KeyValue>
            <KeyValue label={t('paper.slippage')} mono>{fmtMoney(selected.slippage_cost_cny)}</KeyValue>
            <KeyValue label={t('paper.marketImpact')} mono>{fmtMoney(selected.impact_cost_cny)}</KeyValue>
            <KeyValue label={t('paper.totalExecutionCost')} mono>{fmtMoney(selected.total_execution_cost_cny)}</KeyValue>
          </div>
          {String(selected.execution_model_version || '').endsWith('_V1') && <div className="text-[10.5px] text-warn mt-2" data-testid="v1-legacy-note">{t('paper.v1LegacyNote')}</div>}
          <div className="text-[10.5px] text-muted mt-2">{t('paper.abnormalFillNote')} · {selected.fee_basis || ''}</div>
        </Panel>
      )}
      <InfoNote>{data?.note ? localizeKnown(data.note, lang) : DASH} · {t('common.readOnly')}</InfoNote>
    </div>
  );
}
