import { useApiQuery } from '../api/hooks';
import { Activity, AlertTriangle, CheckCircle2 } from 'lucide-react';
import { useT } from '../i18n';
import { DASH, fmtBytes, fmtDateTime, fmtNum } from '../lib/format';
import { Badge, ErrorState, InfoNote, KeyValue, LoadingPanel, Panel, StatusBadge } from './ui';

export default function HealthView() {
  const t = useT();
  const { data, isLoading, error, refetch } = useApiQuery<any>('health', '/health');

  if (isLoading) return <LoadingPanel rows={8} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  if (!data) return null;
  const areas = data.health_areas || {};
  const metrics = data.metrics || {};
  const states = data.section_states || {};
  const order = ['data', 'stock_bars', 'index_bars', 'corporate_actions', 'trade_calendar', 'forward', 'paper', 'account_reconciliation', 'scheduler', 'backup'];
  const labelFor: Record<string, string> = {
    data: t('operations.data'), stock_bars: t('operations.stockBars'), index_bars: t('operations.indexBars'),
    corporate_actions: t('operations.corporateActions'), trade_calendar: t('operations.tradeCalendar'),
    forward: t('operations.forward'), paper: t('operations.paper'), account_reconciliation: t('operations.accountRecon'),
    scheduler: t('operations.schedulerH'), backup: t('operations.backup'),
  };
  return (
    <div className="space-y-3.5">
      <section className="panel px-4 py-3 flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2">
          <Activity size={16} className="text-muted" />
          <span className="text-[12px] text-muted">{t('operations.overall')}</span>
          <StatusBadge status={data.overall_state} />
        </div>
        <span className="text-[11.5px] text-muted">{t('health.generatedAt')}: <span className="mono text-ink">{fmtDateTime(data.generated_at)}</span></span>
        <span className="text-[11.5px] text-muted">{t('health.codeVersion')}: <span className="mono text-ink">{data.code_version?.code_version || DASH}</span> <span className="mono text-[10.5px]">{data.code_version?.git_commit ? `(${String(data.code_version.git_commit).slice(0, 8)})` : ''}</span></span>
        <span className="text-[11.5px] text-muted">{t('common.dataVersion')}: <span className="mono text-ink">{data.data_version || DASH}</span></span>
      </section>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
        {order.map((key) => {
          const a = areas[key] || {};
          const state = a.state || a.readiness_status || states[key] || 'UNKNOWN';
          return (
            <Panel key={key} title={<>{labelFor[key] || key}</>} actions={<StatusBadge status={state} />}>
              {key === 'data' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('common.latestTradingDay')} mono>{a.latest_stock_date || DASH}</KeyValue>
                  <KeyValue label={t('operations.indexBars')} mono>{a.latest_index_date || DASH}</KeyValue>
                  <KeyValue label={t('common.dataVersion')} mono>{a.data_version || DASH}</KeyValue>
                  <KeyValue label={t('data.readiness')}>{a.readiness?.overall_status || DASH}</KeyValue>
                  <KeyValue label={t('data.expectedDate')} mono>{a.readiness?.expected_trading_date || DASH}</KeyValue>
                  <KeyValue label="Assessed at" mono>{fmtDateTime(a.readiness?.assessed_at)}</KeyValue>
                </div>
              )}
              {(key === 'stock_bars' || key === 'index_bars') && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('data.expectedDate')} mono>{a.expected_trading_date || DASH}</KeyValue>
                  <KeyValue label={t('data.latestDate')} mono>{a.latest_date || DASH}</KeyValue>
                  <KeyValue label="Expected symbols">{a.expected_symbols ?? DASH}</KeyValue>
                  <KeyValue label="Received symbols">{a.received_symbols ?? DASH}</KeyValue>
                  <KeyValue label={t('data.missingCount')}>{a.missing_symbols_count ?? DASH}</KeyValue>
                  <KeyValue label={t('data.reason')} className="col-span-2">{a.reason || '—'}</KeyValue>
                </div>
              )}
              {key === 'corporate_actions' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('data.latestDate')} mono>{a.latest_date || DASH}</KeyValue>
                  <KeyValue label={t('data.expectedDate')} mono>{a.expected_trading_date || DASH}</KeyValue>
                  <KeyValue label="Coverage">{a.coverage_ratio ?? DASH}</KeyValue>
                  <KeyValue label="Missing">{a.missing_symbols_count ?? DASH}</KeyValue>
                  <KeyValue label={t('data.reason')} className="col-span-2">{a.reason || '—'}</KeyValue>
                </div>
              )}
              {key === 'trade_calendar' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('data.latestDate')} mono>{a.latest_date || DASH}</KeyValue>
                  <KeyValue label="Calendar OK">{String(a.calendar?.ok ?? DASH)}</KeyValue>
                  <KeyValue label="Trading dates">{a.calendar?.n_dates ?? DASH}</KeyValue>
                  <KeyValue label="Max date" mono>{a.calendar?.max_date || DASH}</KeyValue>
                </div>
              )}
              {key === 'forward' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('forward.truePredictions')}>{a.metrics?.true_predictions ?? DASH}</KeyValue>
                  <KeyValue label={t('forward.validEvals')}>{a.metrics?.valid_evaluations ?? DASH}</KeyValue>
                  <KeyValue label={t('forward.pending')}>{a.metrics?.pending ?? DASH}</KeyValue>
                  <KeyValue label={t('forward.waitingData')}>{a.metrics?.waiting_for_data ?? DASH}</KeyValue>
                  <KeyValue label={t('forward.failed')}>{a.metrics?.failed ?? DASH}</KeyValue>
                  <KeyValue label={t('forward.insufficient')}>{a.metrics?.insufficient_data ?? DASH}</KeyValue>
                </div>
              )}
              {key === 'paper' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label="Accounts">{a.summary?.n_accounts ?? DASH}</KeyValue>
                  <KeyValue label="Paper accounts">{a.summary?.n_paper_accounts ?? DASH}</KeyValue>
                  <KeyValue label="Pending accounts">{Array.isArray(a.summary?.pending_accounts) ? a.summary.pending_accounts.length : DASH}</KeyValue>
                  <KeyValue label="Blocked accounts">{Array.isArray(a.summary?.blocked_accounts) ? a.summary.blocked_accounts.length : DASH}</KeyValue>
                  <KeyValue label="Latest run">{a.summary?.latest_run?.status || DASH}</KeyValue>
                  <KeyValue label="Latest run date" mono>{a.summary?.latest_run?.run_date || DASH}</KeyValue>
                </div>
              )}
              {key === 'account_reconciliation' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label="Anomalies">{a.summary?.reconciliation_anomalies ?? DASH}</KeyValue>
                  <KeyValue label="Duplicate orders">{a.summary?.duplicate_orders ?? DASH}</KeyValue>
                  <KeyValue label="Duplicate trades">{a.summary?.duplicate_trades ?? DASH}</KeyValue>
                  <KeyValue label="Unsettled items">{a.summary?.unsettled_items ?? DASH}</KeyValue>
                </div>
              )}
              {key === 'scheduler' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('operations.installed')}>{String(a.summary?.plist_installed ?? DASH)}</KeyValue>
                  <KeyValue label="Raw state">{a.summary?.state || DASH}</KeyValue>
                  <KeyValue label={t('operations.heartbeat')}>{a.summary?.heartbeat?.status || DASH}</KeyValue>
                  <KeyValue label="Heartbeat time" mono>{fmtDateTime(a.summary?.heartbeat?.time_cst || a.summary?.heartbeat?.time_utc)}</KeyValue>
                </div>
              )}
              {key === 'backup' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label="Latest backup" mono>{a.latest?.name || DASH}</KeyValue>
                  <KeyValue label="Verification ok">{String(a.latest?.verification_ok ?? DASH)}</KeyValue>
                  <KeyValue label="Format" mono>{a.latest?.format || DASH}</KeyValue>
                  <KeyValue label="Modified" mono>{fmtDateTime(a.latest?.mtime)}</KeyValue>
                </div>
              )}
            </Panel>
          );
        })}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('health.metrics')}>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
            <KeyValue label="Latest trading day" mono>{metrics.latest_trading_day || DASH}</KeyValue>
            <KeyValue label={t('data.latestDate')} mono>{metrics.latest_stock_date || DASH}</KeyValue>
            <KeyValue label={t('data.missingCount')}>{metrics.missing_count ?? DASH}</KeyValue>
            <KeyValue label="Consecutive success days">{metrics.consecutive_success_days ?? DASH}</KeyValue>
            <KeyValue label="Consecutive failures">{metrics.consecutive_failures ?? DASH}</KeyValue>
            <KeyValue label="Update delay days">{metrics.update_delay_days ?? DASH}</KeyValue>
            <KeyValue label="Reconciliation anomalies">{metrics.reconciliation_anomalies ?? DASH}</KeyValue>
            <KeyValue label="Duplicate orders">{metrics.duplicate_orders ?? DASH}</KeyValue>
            <KeyValue label="Duplicate trades">{metrics.duplicate_trades ?? DASH}</KeyValue>
            <KeyValue label="Unsettled items">{metrics.unsettled_items ?? DASH}</KeyValue>
            <KeyValue label="Long suspended holdings">{metrics.long_suspended_holdings ?? DASH}</KeyValue>
            <KeyValue label="Task duration">{metrics.task_duration_s != null ? `${fmtNum(metrics.task_duration_s, 2)}s` : DASH}</KeyValue>
            <KeyValue label={t('health.dbSize')}>{fmtBytes(metrics.db_size_bytes)}</KeyValue>
            <KeyValue label={t('health.diskFree')}>{fmtBytes(metrics.disk_free_bytes)}</KeyValue>
            <KeyValue label="Peak memory">{metrics.peak_memory_mb != null ? `${fmtNum(metrics.peak_memory_mb, 0)} MB` : DASH}</KeyValue>
          </div>
        </Panel>
        <Panel title={t('health.sections')}>
          <div className="space-y-1.5">
            {Object.entries(states).map(([k, v]) => (
              <div key={k} className="flex items-center justify-between py-1 border-b border-border/60 last:border-0">
                <span className="text-[12px] text-muted">{k}</span>
                <StatusBadge status={String(v)} />
              </div>
            ))}
          </div>
          {data.recent_errors != null && data.recent_errors > 0 && <InfoNote tone="warn" icon={<AlertTriangle size={13} />} className="mt-2">{t('health.recentErrors')}: {String(data.recent_errors)}</InfoNote>}
          <div className="text-[11px] text-muted mt-2 flex items-center gap-1"><CheckCircle2 size={12} /> {t('settings.readOnlyNote')}</div>
        </Panel>
      </div>
    </div>
  );
}
