import { useApiQuery } from '../api/hooks';
import { Activity, AlertTriangle, CheckCircle2 } from 'lucide-react';
import { useI18n } from '../i18n';
import { DASH, fmtBytes, fmtDateTime, fmtNum } from '../lib/format';
import { localizeKnown, localizeReason } from '../lib/localize';
import { Badge, ErrorState, InfoNote, KeyValue, LoadingPanel, Panel, StatusBadge } from './ui';
import { ForwardTracksPanel, RuntimePanel } from './OpsPanels';

const FORMAT_ZH: Record<string, string> = { hash_only_manifest: '仅哈希清单', v1_manifest: 'v1 清单', legacy: '旧格式' };

export default function HealthView() {
  const { lang, t } = useI18n();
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
      <RuntimePanel runtime={data.runtime_identity} consistencyState={data.runtime_consistency_state || data.runtime_identity?.consistency_state} warnings={data.runtime_identity?.warnings || []} />
      {data.forward_tracks && <ForwardTracksPanel tracks={data.forward_tracks} />}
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
          const reasonParts = [a.reason, a.reason_zh && lang === 'zh' ? a.reason_zh : null, a.summary?.reason, a.summary?.blocked_reason, a.summary?.error, a.error].filter((x: any) => x && String(x).trim());
          const reason = reasonParts.length ? reasonParts.map(String).join(' · ') : undefined;
          return (
            <Panel key={key} title={<>{labelFor[key] || key}</>} actions={<StatusBadge status={state} reason={reason} />}>
              {key === 'data' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('health.latestCompleteTradingDay')} mono>{a.latest_trading_day || DASH}</KeyValue>
                  <KeyValue label={t('health.stockLatest')} mono>{a.latest_stock_date || DASH}</KeyValue>
                  <KeyValue label={t('health.indexLatest')} mono>{a.latest_index_date || DASH}</KeyValue>
                  <KeyValue label={t('common.dataVersion')} mono>{a.data_version || DASH}</KeyValue>
                  <KeyValue label={t('data.readiness')}>{a.readiness?.overall_status ? t(`status.${a.readiness.overall_status}`) : DASH}</KeyValue>
                  <KeyValue label={t('data.expectedDate')} mono>{a.readiness?.expected_trading_date || DASH}</KeyValue>
                  <KeyValue label={t('data.assessedAt')} mono>{fmtDateTime(a.readiness?.assessed_at)}</KeyValue>
                </div>
              )}
              {(key === 'stock_bars' || key === 'index_bars') && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('data.expectedDate')} mono>{a.expected_trading_date || DASH}</KeyValue>
                  <KeyValue label={t('health.actualLatestDate')} mono>{a.actual_latest_date || a.latest_date || DASH}</KeyValue>
                  {a.actual_latest_date && a.latest_date && a.actual_latest_date !== a.latest_date && (
                    <KeyValue label={t('health.readinessLatestDate')} mono>{a.latest_date}</KeyValue>
                  )}
                  <KeyValue label={t('data.expectedSymbols')}>{a.expected_symbols ?? DASH}</KeyValue>
                  <KeyValue label={t('data.receivedSymbols')}>{a.received_symbols ?? DASH}</KeyValue>
                  <KeyValue label={t('data.missingCount')}>{a.missing_symbols_count ?? DASH}</KeyValue>
                  <KeyValue label={t('data.reason')} className="col-span-2">{a.reason_zh && lang === 'zh' ? a.reason_zh : localizeReason(a.reason, lang) || DASH}</KeyValue>
                </div>
              )}
              {key === 'corporate_actions' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('data.latestDate')} mono>{a.latest_date || DASH}</KeyValue>
                  <KeyValue label={t('data.expectedDate')} mono>{a.expected_trading_date || DASH}</KeyValue>
                  <KeyValue label={t('health.coverage')}>{a.coverage_ratio ?? DASH}</KeyValue>
                  <KeyValue label={t('health.missing')}>{a.missing_symbols_count ?? DASH}</KeyValue>
                  <KeyValue label={t('data.reason')} className="col-span-2">{localizeReason(a.reason, lang) || DASH}</KeyValue>
                </div>
              )}
              {key === 'trade_calendar' && (() => {
                const cal = a.calendar || {};
                const issues: any[] = Array.isArray(cal.issues) ? cal.issues : [];
                return (
                  <div className="space-y-2">
                    <div className="grid grid-cols-2 gap-2.5">
                      <KeyValue label={t('health.calendarCoverageEnd')} mono>{cal.max_date || DASH}</KeyValue>
                      <KeyValue label={t('health.calendarStart')} mono>{cal.min_date || DASH}</KeyValue>
                      <KeyValue label={t('health.tradingDaysTotal')}>{cal.n_dates ?? DASH}</KeyValue>
                      <KeyValue label={t('health.lastTradingDay2026')} mono>{cal.last_trading_day_2026 || DASH}</KeyValue>
                      <KeyValue label={t('health.firstTradingDay2027')} mono>{cal.first_trading_day_2027 || DASH}</KeyValue>
                      <KeyValue label={t('health.calendarValidation')}>
                        {cal.ok === true ? <span className="text-ok">{t('health.calendarValid')}</span> : cal.ok === false ? <span className="text-danger">{t('health.calendarInvalid')}</span> : DASH}
                      </KeyValue>
                    </div>
                    {issues.length > 0 && <div className="text-[11.5px] text-danger break-words">{t('health.calendarIssues')}: {issues.map((x: any) => typeof x === 'string' ? x : JSON.stringify(x)).join(' · ')}</div>}
                    <div className="text-[11px] text-muted leading-4">{t('health.calendarHorizonNote', { max: cal.max_date || DASH })}</div>
                  </div>
                );
              })()}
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
                  <KeyValue label={t('health.accounts')}>{a.summary?.n_accounts ?? DASH}</KeyValue>
                  <KeyValue label={t('health.paperAccounts')}>{a.summary?.n_paper_accounts ?? DASH}</KeyValue>
                  <KeyValue label={t('health.pendingAccounts')}>{Array.isArray(a.summary?.pending_accounts) ? a.summary.pending_accounts.length : DASH}</KeyValue>
                  <KeyValue label={t('health.blockedAccounts')}>{Array.isArray(a.summary?.blocked_accounts) ? a.summary.blocked_accounts.length : DASH}</KeyValue>
                  <KeyValue label={t('health.latestRun')}>{a.summary?.latest_run?.status || DASH}</KeyValue>
                  <KeyValue label={t('health.latestRunDate')} mono>{a.summary?.latest_run?.run_date || DASH}</KeyValue>
                </div>
              )}
              {key === 'account_reconciliation' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('health.anomalies')}>{a.summary?.reconciliation_anomalies ?? DASH}</KeyValue>
                  <KeyValue label={t('health.duplicateOrders')}>{a.summary?.duplicate_orders ?? DASH}</KeyValue>
                  <KeyValue label={t('health.duplicateTrades')}>{a.summary?.duplicate_trades ?? DASH}</KeyValue>
                  <KeyValue label={t('health.unsettledItems')}>{a.summary?.unsettled_items ?? DASH}</KeyValue>
                </div>
              )}
              {key === 'scheduler' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('operations.installed')}>{String(a.summary?.plist_installed ?? DASH)}</KeyValue>
                  <KeyValue label={t('health.rawState')}>{a.summary?.state || DASH}</KeyValue>
                  <KeyValue label={t('operations.heartbeat')}>{a.summary?.heartbeat?.status || DASH}</KeyValue>
                  <KeyValue label={t('health.heartbeatTime')} mono>{fmtDateTime(a.summary?.heartbeat?.time_cst || a.summary?.heartbeat?.time_utc)}</KeyValue>
                </div>
              )}
              {key === 'backup' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <KeyValue label={t('health.latestBackup')} mono>{a.latest?.name || DASH}</KeyValue>
                  <KeyValue label={t('health.verificationOk')}>{a.latest?.verification_ok === true ? t('operations.valid') : a.latest?.verification_ok === false ? t('operations.invalid') : DASH}</KeyValue>
                  <KeyValue label={t('health.formatCol')} mono>{lang === 'zh' ? (FORMAT_ZH[String(a.latest?.format)] || a.latest?.format || DASH) : (a.latest?.format || DASH)}</KeyValue>
                  <KeyValue label={t('health.modified')} mono>{fmtDateTime(a.latest?.mtime)}</KeyValue>
                </div>
              )}
            </Panel>
          );
        })}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('health.metrics')}>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
            <KeyValue label={t('health.latestCompleteTradingDay')} mono>{metrics.latest_trading_day || DASH}</KeyValue>
            <KeyValue label={t('health.stockLatest')} mono>{metrics.latest_stock_date || DASH}</KeyValue>
            <KeyValue label={t('data.missingCount')}>{metrics.missing_count ?? DASH}</KeyValue>
            <KeyValue label={t('health.consecutiveSuccessDays')}>{metrics.consecutive_success_days ?? DASH}</KeyValue>
            <KeyValue label={t('health.consecutiveFailures')}>{metrics.consecutive_failures ?? DASH}</KeyValue>
            <KeyValue label={t('health.updateDelayDays')}>{metrics.update_delay_days ?? DASH}</KeyValue>
            <KeyValue label={t('health.reconciliationAnomalies')}>{metrics.reconciliation_anomalies ?? DASH}</KeyValue>
            <KeyValue label={t('health.duplicateOrders')}>{metrics.duplicate_orders ?? DASH}</KeyValue>
            <KeyValue label={t('health.duplicateTrades')}>{metrics.duplicate_trades ?? DASH}</KeyValue>
            <KeyValue label={t('health.unsettledItems')}>{metrics.unsettled_items ?? DASH}</KeyValue>
            <KeyValue label={t('health.longSuspended')}>{metrics.long_suspended_holdings ?? DASH}</KeyValue>
            <KeyValue label={t('health.taskDuration')}>{metrics.task_duration_s != null ? `${fmtNum(metrics.task_duration_s, 2)}s` : DASH}</KeyValue>
            <KeyValue label={t('health.dbSize')}>{fmtBytes(metrics.db_size_bytes)}</KeyValue>
            <KeyValue label={t('health.diskFree')}>{fmtBytes(metrics.disk_free_bytes)}</KeyValue>
            <KeyValue label={t('health.peakMemory')}>{metrics.peak_memory_mb != null ? `${fmtNum(metrics.peak_memory_mb, 0)} MB` : DASH}</KeyValue>
          </div>
        </Panel>
        <Panel title={t('health.sections')}>
          <div className="space-y-1.5">
            {Object.entries(states).map(([k, v]) => (
              <div key={k} className="flex items-center justify-between py-1 border-b border-border/60 last:border-0">
                <span className="text-[12px] text-muted">{labelFor[k] || k}</span>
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
