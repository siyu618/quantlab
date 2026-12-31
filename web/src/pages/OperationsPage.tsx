import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, AlertTriangle, ArrowRight, CheckCircle2, Clock3, DatabaseBackup, FileText, GitBranch, ListChecks, Search, ShieldCheck, Timer, XCircle } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import { DataTable, type DataColumn } from '../components/DataTable';
import HealthView from '../components/HealthView';
import { DailyOpsPanel, DataIntegrityPanel, ForwardTracksPanel, ManifestsPanel, RuntimePanel } from '../components/OpsPanels';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, Drawer, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, Kpi, LoadingPanel, Panel, Pagination, Segmented, Select, StatusBadge, SuccessIcon, Tabs } from '../components/ui';
import { useI18n, useT } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { DASH, compactLevels, fmtBytes, fmtDate, fmtDateTime, fmtInt, fmtNum, fmtPct, fmtSeconds, isNum } from '../lib/format';
import { localizeKnown, localizeReason } from '../lib/localize';

const TABS = ['overview', 'runtime', 'pipeline', 'scheduler', 'forward', 'logs', 'health', 'backups', 'parity'];

export default function OperationsPage() {
  const t = useT();
  const [params, update] = useUrlParams(['tab', 'run_id', 'step']);
  const tab = TABS.includes(params.tab) ? params.tab : 'overview';
  return (
    <PageBody>
      <PageHeader title={t('operations.title')} subtitle={t('operations.subtitle')} meta={<span>{t('common.readOnly')} · {t('common.nullHint')}</span>} />
      <Tabs
        className="mb-3.5 min-w-0 max-w-full"
        value={tab}
        onChange={(k) => update({ tab: k === 'overview' ? null : k })}
        items={TABS.map((k) => ({ key: k, label: t(`operations.tabs.${k}`) }))}
      />
      {tab === 'overview' && <OverviewTab onGo={(k) => update({ tab: k === 'overview' ? null : k })} />}
      {tab === 'runtime' && <RuntimeOpsTab />}
      {tab === 'forward' && <ForwardOpsTab />}
      {tab === 'pipeline' && <PipelineTab filters={params} update={update} />}
      {tab === 'scheduler' && <SchedulerTab />}
      {tab === 'logs' && <LogsTab />}
      {tab === 'health' && <HealthView />}
      {tab === 'backups' && <BackupsTab />}
      {tab === 'parity' && <ParityTab />}
    </PageBody>
  );
}

const HEALTH_SECTION_KEYS: Record<string, string> = { data: 'health.data', forward: 'health.forward', paper: 'health.paper', account: 'health.accountRecon', account_recon: 'health.accountRecon', scheduler: 'health.scheduler', backup: 'health.backup', backups: 'health.backup' };

function OverviewTab({ onGo }: { onGo: (tab: string) => void }) {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('operations-overview', '/operations/overview');
  if (isLoading) return <LoadingPanel rows={8} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  const health = data?.health || {};
  const sched = data?.scheduler || {};
  const backups = data?.backups || {};
  const parity = data?.parity || {};
  const runs = data?.daily_runs || {};
  return (
    <div className="space-y-3.5">
      {data?.consistency_state && data.consistency_state !== 'CONSISTENT' && (
        <InfoNote tone={data.consistency_state === 'MIXED_VERSION_RISK' ? 'danger' : 'warn'} icon={<AlertTriangle size={13} />}>
          {t('ops.runtimeWarningShort')}: <span className="mono">{data.consistency_state}</span> — {(data.runtime_warnings || []).join('; ')}
        </InfoNote>
      )}
      {data?.forward_tracks && <ForwardTracksPanel tracks={data.forward_tracks} compact />}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3.5">
        <Panel title={<><Activity size={14} /> {t('operations.health')}</>} actions={<StatusBadge status={health.overall_state} reason={health.run_state?.blocked_reason || health.run_state?.error_summary || undefined} />}>
          <div className="space-y-1.5">
            {Object.entries(health.sections || {}).map(([k, v]) => {
              const sectionState = typeof v === 'string' ? v : (v && typeof v === 'object' ? String((v as any).state ?? 'UNKNOWN') : 'UNKNOWN');
              return (
                <div key={k} className="flex justify-between items-center text-[12px]"><span className="text-muted">{HEALTH_SECTION_KEYS[k] ? t(HEALTH_SECTION_KEYS[k]) : localizeKnown(k, lang)}</span><StatusBadge status={sectionState} /></div>
              );
            })}
          </div>
          <div className="mt-2 text-[11px] text-muted mono">{health.code_version?.code_version || DASH}</div>
          <Button size="sm" variant="ghost" className="mt-1.5 -ml-1" onClick={() => onGo('health')}>{t('common.details')} <ArrowRight size={12} /></Button>
        </Panel>
        <Panel title={<><ListChecks size={14} /> {t('operations.pipeline')}</>} actions={<StatusBadge status={runs.latest?.status} />}>
          {runs.latest ? (
            <div className="space-y-1.5">
              <div className="text-[12px] font-medium mono break-all">{runs.latest.pipeline_run_id}</div>
              <KeyValue label={t('common.date')} mono>{runs.latest.trading_date}</KeyValue>
              <KeyValue label={t('operations.currentStep')}>{runs.latest.current_step ? `${runs.latest.current_step.step_no}. ${lang === 'zh' ? localizeKnown(runs.latest.current_step.step_name, lang) : runs.latest.current_step.step_name} (${runs.latest.current_step.ui_status})` : DASH}</KeyValue>
              {runs.latest.blocked_reason && <InfoNote tone="warn">{localizeReason(runs.latest.blocked_reason, lang)}</InfoNote>}
              <KeyValue label={t('operations.inputVersion')} mono>{runs.latest.data_version || DASH}</KeyValue>
              <div className="text-[11.5px] text-muted">{t('operations.stepsTimeline')}: {runs.latest.n_steps_completed ?? DASH}/17 · {t('operations.duration')}: {fmtSeconds(runs.latest.duration_s)}</div>
            </div>
          ) : <EmptyState title={t('common.noData')} />}
          <Button size="sm" variant="ghost" className="mt-1.5 -ml-1" onClick={() => onGo('pipeline')}>{t('common.details')} <ArrowRight size={12} /></Button>
        </Panel>
        <Panel title={<><Timer size={14} /> {t('operations.scheduler')}</>} actions={<StatusBadge status={sched.installed_state || 'UNKNOWN'} reason={sched.installed_note || sched.installedNote} />}>
          <div className="space-y-1.5">
            {sched.installed_state === 'NOT_INSTALLED' && <InfoNote tone="warn">{t('operations.notInstalled')} · {t('operations.installedNote')}</InfoNote>}
            <KeyValue label={t('operations.lastRun')}>{sched.last_run ? `${sched.last_run.trading_date} ${t(`status.${sched.last_run.status}`)}` : DASH}</KeyValue>
            <KeyValue label={t('operations.heartbeat')}>{sched.heartbeat?.status ? t(`status.${sched.heartbeat.status}`) : DASH} {sched.heartbeat?.time_utc ? `· ${fmtDateTime(sched.heartbeat.time_utc)}` : ''}</KeyValue>
            <KeyValue label={t('operations.nextPlan')} mono>{(sched.next_plan?.retry_times_cst || []).join(', ') || DASH}</KeyValue>
            <KeyValue label={t('operations.consecutiveFailures')}>{sched.consecutive_failures ?? DASH}</KeyValue>
          </div>
          <Button size="sm" variant="ghost" className="mt-1.5 -ml-1" onClick={() => onGo('scheduler')}>{t('common.details')} <ArrowRight size={12} /></Button>
        </Panel>
        <div className="space-y-3.5">
          <Panel title={<><DatabaseBackup size={14} /> {t('operations.backups')}</>} actions={<Badge variant={backups.latest?.integrity_ok ? 'ok' : 'warn'}>{backups.latest?.integrity_ok ? t('operations.valid') : t('operations.invalid')}</Badge>}>
            {backups.latest ? (
              <div className="space-y-1">
                <div className="mono text-[11.5px] truncate">{backups.latest.backup_id}</div>
                <div className="text-[11px] text-muted">{fmtDateTime(backups.latest.created_at)} · {fmtBytes(backups.latest.size_bytes)} · {t('operations.nFiles', { n: backups.latest.n_files })}</div>
              </div>
            ) : <div className="text-[12px] text-muted">{DASH}</div>}
            <Button size="sm" variant="ghost" className="mt-1 -ml-1" onClick={() => onGo('backups')}>{t('common.details')} <ArrowRight size={12} /></Button>
          </Panel>
          <Panel title={<><GitBranch size={14} /> {t('operations.parity')}</>} actions={<StatusBadge status={parity.all_passed ? 'PASS' : 'PARTIAL'} label={parity.overall_status || DASH} />}>
            <div className="text-[11.5px] text-muted leading-5">{t('operations.scopeWarning')}</div>
            <Button size="sm" variant="ghost" className="mt-1 -ml-1" onClick={() => onGo('parity')}>{t('common.details')} <ArrowRight size={12} /></Button>
          </Panel>
        </div>
      </div>
      <Panel title={<><FileText size={14} /> {t('operations.logs')}</>} noPadding actions={<Button size="sm" variant="ghost" onClick={() => onGo('logs')}>{t('overview.viewAll')}</Button>}>
        <div className="divide-y divide-border">
          {(data?.recent_logs || []).map((r: any, i: number) => (
            <div key={i} className="flex items-center gap-2 px-3.5 py-1.5 text-[11.5px] min-w-0 overflow-hidden">
              <span className="mono text-muted shrink-0 w-[88px] sm:w-[126px] truncate">{fmtDateTime(r.ts).slice(5)}</span>
              <Badge variant={r.level === 'ERROR' ? 'danger' : r.level === 'WARNING' ? 'warn' : 'neutral'} className="font-mono shrink-0">{r.level || 'INFO'}</Badge>
              <span className="mono text-muted shrink-0 max-w-[72px] truncate">{r.component}</span>
              <span className="mono min-w-0 flex-1 truncate" title={String(r.event || '')}>{r.event}</span>
              <span className="text-muted truncate min-w-0 max-w-[34%] hidden sm:inline">{r.run_id || r.trace_id || ''}</span>
            </div>
          ))}
          {(!data?.recent_logs || data.recent_logs.length === 0) && <EmptyState title={t('common.empty')} />}
        </div>
      </Panel>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <DailyOpsPanel daily={data?.daily_operations} />
        <DataIntegrityPanel integrity={data?.data_integrity} />
      </div>
      <ManifestsPanel manifests={data?.manifests} />
    </div>
  );
}

function RuntimeOpsTab() {
  const t = useT();
  const { data, isLoading, error, refetch } = useApiQuery<any>('ops-overview', '/ops/overview');
  if (isLoading) return <LoadingPanel rows={10} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  const d = data || {};
  return (
    <div className="space-y-3.5">
      <RuntimePanel runtime={d.runtime} consistencyState={d.consistency_state} warnings={d.runtime_warnings} deployment={d.deployment} />
      <DailyOpsPanel daily={d.daily_operations} />
      <DataIntegrityPanel integrity={d.data_integrity} />
      <ManifestsPanel manifests={d.manifests} />
    </div>
  );
}

function ForwardOpsTab() {
  const { data, isLoading, error, refetch } = useApiQuery<any>('ops-forward-tracks', '/ops/forward-tracks');
  if (isLoading) return <LoadingPanel rows={8} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  return <ForwardTracksPanel tracks={data?.tracks} />;
}

function StepGlyph({ status }: { status: string }) {
  if (status === 'SUCCESS') return <CheckCircle2 size={14} className="text-ok" />;
  if (status === 'FAILED') return <XCircle size={14} className="text-danger" />;
  if (status === 'RUNNING') return <Activity size={14} className="text-brand" />;
  if (status === 'WAITING' || status === 'DEGRADED' || status === 'BLOCKED') return <AlertTriangle size={14} className="text-warn" />;
  return <Clock3 size={14} className="text-muted" />;
}

function PipelineTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const [view, setView] = useState<'timeline' | 'dag'>('timeline');
  const [selectedStep, setSelectedStep] = useState<number | null>(filters.step ? Number(filters.step) : null);
  const runsQ = useApiQuery<any>('daily-runs', '/operations/daily-runs', { limit: 30 });
  const runs = runsQ.data?.items || [];
  const runId = filters.run_id || runs[0]?.pipeline_run_id || '';
  const detailQ = useApiQuery<any>(`daily-run-${runId}`, `/operations/daily-runs/${runId}`, undefined, { enabled: !!runId });
  const run = detailQ.data?.run;
  const steps = run?.steps || [];
  const effectiveStep = selectedStep ?? run?.current_step?.step_no ?? null;
  const step = effectiveStep != null ? steps.find((s: any) => s.step_no === effectiveStep) : null;

  return (
    <div className="grid grid-cols-1 xl:grid-cols-4 gap-3.5">
      <Panel title={t('operations.pipelineRun')} noPadding className="xl:col-span-1">
        <div className="max-h-[640px] overflow-auto divide-y divide-border">
          {runs.map((r: any) => (
            <button key={r.pipeline_run_id} type="button" onClick={() => { update({ run_id: r.pipeline_run_id, step: null }); setSelectedStep(null); }} className={`w-full text-left px-3 py-2 hover:bg-surface2 ${r.pipeline_run_id === runId ? 'bg-brandweak' : ''}`}>
              <div className="flex items-center justify-between gap-2">
                <span className="mono text-[12px]">{r.trading_date}</span>
                <StatusBadge status={r.status} />
              </div>
              <div className="text-[10.5px] text-muted mt-0.5 truncate">{r.pipeline_run_id}</div>
              <div className="text-[10.5px] text-muted mt-0.5">{t('operations.duration')}: {fmtSeconds(r.duration_s)} · {r.n_steps_completed ?? DASH}/17</div>
            </button>
          ))}
          {runs.length === 0 && !runsQ.isLoading && <EmptyState title={t('common.empty')} />}
          {runsQ.isLoading && <div className="p-3 text-[12px] text-muted">{t('common.loading')}</div>}
        </div>
      </Panel>
      <div className="xl:col-span-3 space-y-3.5">
        {!runId ? <Panel><EmptyState title={t('common.empty')} /></Panel> : detailQ.error ? <Panel><ErrorState error={detailQ.error} onRetry={() => detailQ.refetch()} /></Panel> : !run ? <LoadingPanel rows={6} /> : (
          <>
            <Panel
              title={<span className="flex items-center gap-2 flex-wrap"><span className="mono">{run.pipeline_run_id}</span><StatusBadge status={run.status} /></span>}
              subtitle={`${t('common.date')}: ${run.trading_date} · ${t('common.mode')}: ${run.mode} · ${t('operations.inputVersion')}: ${run.data_version || DASH}`}
              actions={<Segmented size="sm" value={view} onChange={setView} options={[{ value: 'timeline', label: t('operations.timelineView') }, { value: 'dag', label: t('operations.dagView') }]} />}
            >
              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2.5">
                <KeyValue label={t('operations.startedAt')} mono>{fmtDateTime(run.started_at)}</KeyValue>
                <KeyValue label={t('operations.completedAt')} mono>{fmtDateTime(run.completed_at)}</KeyValue>
                <KeyValue label={t('operations.duration')}>{fmtSeconds(run.duration_s)}</KeyValue>
                <KeyValue label={t('operations.retries')}>{run.retry_count ?? run.retries_total ?? DASH}</KeyValue>
                <KeyValue label={t('operations.stepsCompleted')}>{run.n_steps_completed ?? DASH}/17</KeyValue>
                <KeyValue label={t('operations.protocol')} mono>{run.protocol || DASH}</KeyValue>
                <KeyValue label={t('operations.currentStep')}>{run.current_step ? `#${run.current_step.step_no} ${lang === 'zh' ? localizeKnown(run.current_step.step_name, lang) : run.current_step.step_name}` : DASH}</KeyValue>
                <KeyValue label={t('operations.blockedReason')} className="col-span-2 md:col-span-3 xl:col-span-5 break-words">{run.blocked_reason ? localizeReason(run.blocked_reason, lang) : DASH}</KeyValue>
                {run.error && <KeyValue label={t('operations.error')} className="col-span-2 md:col-span-4 xl:col-span-6"><span className="text-danger">{run.error}</span></KeyValue>}
              </div>
            </Panel>
            <div className="grid grid-cols-1 xl:grid-cols-3 gap-3.5">
              <Panel className="xl:col-span-2" title={t('operations.stepsTimeline')} subtitle={view === 'timeline' ? t('operations.timelineView') : t('operations.dagView')} noPadding>
                {view === 'timeline' ? (
                  <div className="divide-y divide-border max-h-[520px] overflow-auto">
                    {steps.map((s: any) => (
                      <button key={s.step_no} type="button" onClick={() => { setSelectedStep(s.step_no); update({ step: String(s.step_no) }); }} className={`w-full text-left px-3.5 py-2 hover:bg-surface2 flex items-center gap-2.5 ${effectiveStep === s.step_no ? 'bg-brandweak' : ''}`}>
                        <StepGlyph status={s.ui_status} />
                        <span className="mono text-[11px] text-muted w-5">{s.step_no}</span>
                        <span className="text-[12.5px] font-medium flex-1 truncate" title={s.step_name}>{lang === 'zh' ? localizeKnown(s.step_name, lang) : s.step_name}</span>
                        {s.retry_count > 0 && <Badge variant="warn">retry {s.retry_count}</Badge>}
                        <span className="text-[11px] text-muted mono hidden md:inline">{fmtSeconds(s.elapsed_s)}</span>
                        <StatusBadge status={s.ui_status} />
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="p-3.5 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-1.5 max-h-[520px] overflow-auto">
                    {steps.map((s: any) => (
                      <button key={s.step_no} type="button" onClick={() => { setSelectedStep(s.step_no); update({ step: String(s.step_no) }); }} className={`relative text-left border rounded-md px-2 py-1.5 transition-colors hover:border-brand ${effectiveStep === s.step_no ? 'border-brand bg-brandweak' : 'border-border bg-surface'} ${s.is_failed ? '!border-danger/60' : ''} ${s.is_blocked ? '!border-warn/60' : ''}`}>
                        <div className="flex items-center gap-1.5">
                          <StepGlyph status={s.ui_status} />
                          <span className="mono text-[10px] text-muted">#{s.step_no}</span>
                          <span className="ml-auto text-[9.5px] mono text-muted">{fmtSeconds(s.elapsed_s)}</span>
                        </div>
                        <div className="text-[11.5px] font-medium mt-1 leading-[15px] h-[30px] overflow-hidden" title={s.step_name}>{lang === 'zh' ? localizeKnown(s.step_name, lang) : s.step_name}</div>
                        <div className="mt-1"><StatusBadge status={s.ui_status} /></div>
                      </button>
                    ))}
                  </div>
                )}
              </Panel>
              <Panel title={t('operations.stepDetail')} subtitle={step ? `#${step.step_no} ${lang === 'zh' ? localizeKnown(step.step_name, lang) : step.step_name}` : undefined}>
                {!step ? <EmptyState title={t('common.details')} hint={t('operations.stepDetail')} icon={<ListChecks size={18} />} /> : (
                  <div className="space-y-3">
                    <div className="flex items-center gap-2 flex-wrap"><StatusBadge status={step.ui_status} /><span className="mono text-[11px] text-muted">{step.status}</span></div>
                    <div className="grid grid-cols-2 gap-2.5">
                      <KeyValue label={t('operations.startedAt')} mono>{fmtDateTime(step.started_at)}</KeyValue>
                      <KeyValue label={t('operations.completedAt')} mono>{fmtDateTime(step.finished_at)}</KeyValue>
                      <KeyValue label={t('operations.duration')}>{fmtSeconds(step.elapsed_s)}</KeyValue>
                      <KeyValue label={t('operations.retries')}>{step.retry_count}</KeyValue>
                      <KeyValue label={t('operations.gateOk')}>{String(step.gate_ok ?? DASH)}</KeyValue>
                      <KeyValue label={t('operations.errorCode')} mono>{step.error_code || DASH}</KeyValue>
                      <KeyValue label={t('operations.blockedReason')} className="col-span-2 break-words">{step.reason ? localizeReason(step.reason, lang) : DASH}</KeyValue>
                    </div>
                    {step.outputs && Object.keys(step.outputs).length > 0 && <div><div className="section-label mb-1">{t('operations.outputs')}</div><JsonBlock value={step.outputs} maxHeight={220} /></div>}
                    {step.inputs && Object.keys(step.inputs).length > 0 && <div><div className="section-label mb-1">{t('operations.inputs')}</div><JsonBlock value={step.inputs} maxHeight={160} /></div>}
                  </div>
                )}
              </Panel>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function SchedulerTab() {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('scheduler', '/scheduler');
  if (isLoading) return <LoadingPanel rows={7} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  const cfg = data?.configured || {};
  const hb = data?.heartbeat || {};
  return (
    <div className="space-y-3.5">
      {data?.installed_state !== 'INSTALLED' && <InfoNote tone="warn" icon={<AlertTriangle size={13} />}><strong>{t('operations.notInstalled')}</strong> — {lang === 'zh' ? t('operations.schedulerFootnote') : (data?.installed_note || t('operations.installedNote'))}</InfoNote>}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5 items-start">
        <Panel title={t('operations.configured')} actions={<StatusBadge status={data?.installed_state || 'UNKNOWN'} />}>
          <div className="grid grid-cols-2 gap-2.5">
            <KeyValue label={t('operations.labelCol')} mono>{cfg.label || DASH}</KeyValue>
            <KeyValue label={t('operations.timezone')}>{cfg.timezone || DASH}</KeyValue>
            <KeyValue label={t('operations.times')} mono>{(cfg.times || []).join(', ') || DASH}</KeyValue>
            <KeyValue label={t('operations.maxRetriesPerDay')}>{cfg.max_retries_per_day ?? DASH}</KeyValue>
            <KeyValue label={t('operations.timeoutMinutes')}>{cfg.timeout_minutes ?? DASH}</KeyValue>
            <KeyValue label={t('operations.modeCol')} mono>{cfg.mode || DASH}</KeyValue>
            <KeyValue label={t('operations.plistPath')} className="col-span-2">{data?.launchd_plist_path || DASH}</KeyValue>
            <KeyValue label={t('operations.note')} className="col-span-2">{lang === 'zh' ? t('operations.schedulerConfiguredNote') : (cfg.note || DASH)}</KeyValue>
          </div>
        </Panel>
        <Panel title={t('operations.scheduler') + ' · ' + t('operations.lastRun')}>
          <div className="grid grid-cols-2 gap-2.5">
            <KeyValue label={t('operations.lastRun')}>{data?.last_run ? `${data.last_run.trading_date} ${t(`status.${data.last_run.status}`)}` : DASH}</KeyValue>
            <KeyValue label={t('operations.lastRunId')} mono>{data?.last_run?.pipeline_run_id || data?.last_run?.run_id || DASH}</KeyValue>
            <KeyValue label={t('operations.heartbeat')}>{hb.status ? t(`status.${hb.status}`) : DASH}</KeyValue>
            <KeyValue label={t('operations.heartbeatTime')} mono>{fmtDateTime(hb.time_utc || hb.time_cst)}</KeyValue>
            <KeyValue label={t('operations.heartbeatAge')}>{hb.age_seconds != null ? fmtSeconds(hb.age_seconds) : DASH}</KeyValue>
            <KeyValue label={t('operations.runIdCol')} mono>{hb.run_id || DASH}</KeyValue>
            <KeyValue label={t('operations.nextPlan')} className="col-span-2 mono">{(data?.next_plan?.retry_times_cst || []).join(', ') || DASH}</KeyValue>
            <KeyValue label={t('operations.consecutiveFailures')}>{data?.consecutive_failures ?? DASH}</KeyValue>
            <KeyValue label={t('operations.lastFailure')} mono>{data?.last_failure?.trading_date || DASH}</KeyValue>
          </div>
        </Panel>
        <Panel title={t('operations.autoUpdate') + ' / ' + t('operations.lock')}>
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-[12.5px] font-medium">{t('operations.autoUpdate')}</div>
                <div className="text-[11px] text-muted">{lang === 'zh' ? t('operations.schedulerAutoUpdateNote') : (data?.auto_update?.note || '')}</div>
              </div>
              <div className={`w-9 h-5 rounded-full relative shrink-0 ${data?.auto_update?.enabled ? 'bg-brand' : 'bg-borderstrong'}`} aria-label={t('operations.autoUpdateReadonly')} title={t('operations.autoUpdateReadonly')}>
                <div className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all ${data?.auto_update?.enabled ? 'left-[18px]' : 'left-0.5'}`} />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <KeyValue label={t('operations.lock')}>{data?.lock?.exists ? (data?.lock?.locked ? t('operations.locked') : t('operations.unlocked')) : DASH}</KeyValue>
              <KeyValue label={t('operations.lastHolder')} mono>{data?.lock?.last_holder?.pid ?? DASH}</KeyValue>
              <KeyValue label={t('operations.acquiredAt')} mono>{fmtDateTime(data?.lock?.last_holder?.acquired_at)}</KeyValue>
              <KeyValue label={t('operations.timezone')}>{data?.timezone?.configured || DASH}</KeyValue>
            </div>
            <div className="text-[11px] text-muted">{lang === 'zh' ? t('operations.schedulerFootnote') : (data?.note || '')}</div>
          </div>
        </Panel>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('operations.doctorChecks')} actions={<Badge variant={data?.doctor?.ok ? 'ok' : 'warn'}>{data?.doctor?.ok ? t('operations.doctorChecksOk') : t('operations.doctorChecksIssues')} · {data?.doctor?.n_failed ?? 0} {t('operations.nonOkChecks')}</Badge>}>
          <div className="space-y-1">
            {(data?.doctor?.checks || []).map((c: any) => (
              <div key={c.check} className="flex items-center justify-between py-1 text-[12px] border-b border-border/60 last:border-0">
                <span className="flex items-center gap-1.5 min-w-0"><SuccessIcon ok={c.ok} /><span className="truncate" title={c.check}>{lang === 'zh' ? localizeKnown(c.check, lang) : c.check}</span></span>
                <span className="text-[11px] text-muted shrink-0">{c.ok ? t('operations.doctorOk') : (c.severity === 'INFO' ? t('paper.sevInfo') : c.severity === 'WARN' || c.severity === 'WARNING' ? t('paper.sevWarn') : (c.severity || t('operations.doctorFail')))}</span>
              </div>
            ))}
          </div>
        </Panel>
        <Panel title={t('operations.pipeline')} noPadding>
          <div className="overflow-auto">
            <table className="table-dense w-full">
              <thead><tr><th>{t('common.date')}</th><th>{t('common.mode')}</th><th>{t('common.status')}</th><th className="text-right">{t('operations.completedAt')}</th></tr></thead>
              <tbody>
                {(data?.recent_runs || []).map((r: any) => (
                  <tr key={r.run_id}><td className="mono">{r.trading_date}</td><td className="text-muted">{r.mode}</td><td><StatusBadge status={r.status} /></td><td className="num mono">{fmtDateTime(r.finished_at).slice(5, 16)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="p-3">
            <div className="section-label mb-1">{t('operations.logTail')}</div>
            <div className="text-[10.5px] text-muted mb-1">{t('operations.logTailRawHint')}</div>
            {(data?.log_tail || []).length === 0 ? <div className="text-[11.5px] text-muted">{t('operations.schedulerLogEmpty')}</div> : (
              <div className="overflow-x-auto max-h-[200px] overflow-y-auto rounded border border-border bg-surface2/40">
                <div className="mono text-[10.5px] leading-[16px] text-muted whitespace-pre p-2">{(data?.log_tail || []).join('\n')}</div>
              </div>
            )}
          </div>
        </Panel>
      </div>
    </div>
  );
}

function LogsTab() {
  const t = useT();
  const [urlParams, updateUrl] = useUrlParams(['level', 'component', 'q', 'log_offset']);
  const level = urlParams.level || '';
  const component = urlParams.component || '';
  const offset = Math.max(0, Number(urlParams.log_offset || 0) || 0);
  const [qInput, setQInput] = useState(urlParams.q || '');
  useEffect(() => { setQInput(urlParams.q || ''); }, [urlParams.q]);
  const qDeb = useDebounced(qInput, 300);
  const [selected, setSelected] = useState<any | null>(null);
  const setLevel = (v: string) => updateUrl({ level: v || null, log_offset: null });
  const setComponent = (v: string) => updateUrl({ component: v || null, log_offset: null });
  const setOffset = (o: number) => updateUrl({ log_offset: o ? String(o) : null });
  const { data, isLoading, error, refetch } = useApiQuery<any>('logs', '/operations/logs', { level: level || undefined, component: component || undefined, q: qDeb || undefined, limit: 50, offset }, { keepPrevious: true });
  const traceQ = useApiQuery<any>(`trace-${selected?.trace_id}`, `/operations/trace/${selected?.trace_id}`, undefined, { enabled: !!selected?.trace_id });
  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'ts', header: t('operations.time'), cell: (r) => <span className="mono text-[11px]">{fmtDateTime(r.ts)}</span>, accessor: (r) => r.ts },
    { key: 'level', header: t('operations.level'), cell: (r) => <Badge variant={r.level === 'ERROR' ? 'danger' : r.level === 'WARNING' ? 'warn' : 'neutral'} className="font-mono">{r.level || 'INFO'}</Badge>, accessor: (r) => r.level },
    { key: 'component', header: t('operations.component'), cell: (r) => <span className="mono">{r.component}</span>, accessor: (r) => r.component },
    { key: 'event', header: t('operations.event'), cell: (r) => <span className="font-medium">{r.event}</span>, accessor: (r) => r.event },
    { key: 'trace_id', header: t('operations.traceId'), cell: (r) => <span className="mono text-[10.5px] text-muted">{r.trace_id || DASH}</span>, accessor: (r) => r.trace_id },
    { key: 'run_id', header: t('operations.runIdCol'), cell: (r) => <span className="mono text-[10.5px] text-muted">{r.run_id || DASH}</span>, accessor: (r) => r.run_id },
    { key: 'detail', header: t('operations.message'), cell: (r) => <span className="text-[11px] text-muted truncate max-w-[360px] inline-block">{summarizeLog(r)}</span>, accessor: (r) => summarizeLog(r), sortable: false },
  ], [t]);
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Select className="!h-7 !text-[12px]" value={level} onChange={(e) => setLevel(e.target.value)}>
            <option value="">{t('operations.level')}: {t('common.all')}</option>
            {Object.keys(data?.facets?.levels || {}).map((l) => <option key={l} value={l}>{l} ({data.facets.levels[l]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={component} onChange={(e) => setComponent(e.target.value)}>
            <option value="">{t('operations.component')}: {t('common.all')}</option>
            {Object.keys(data?.facets?.components || {}).map((c) => <option key={c} value={c}>{c}</option>)}
          </Select>
          <Input className="!h-7 !text-[12px] w-[200px]" placeholder={t('common.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); updateUrl({ q: e.target.value || null, log_offset: null }); }} />
          <div className="flex-1" />
          <Badge variant="danger">ERROR {data?.error_count ?? DASH}</Badge>
          <Badge variant="warn">WARNING {data?.warning_count ?? DASH}</Badge>
          <span className="text-[11px] text-muted">{t('operations.scanNote')}</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.empty')} /> : (
          <>
            <DataTable columns={columns} rows={data?.items || []} rowKey={(r, i) => `${r.ts}-${i}`} onRowClick={(r) => setSelected(r)} loading={isLoading} maxHeight={560} />
            {data?.filtered_out_by_mode > 0 && (
              <div className="px-3.5 py-2 text-[11px] text-muted border-t border-border">{t('operations.modeFilterNote', { n: data.filtered_out_by_mode, total: data.total_records_in_file ?? DASH })}</div>
            )}
            <Pagination page={data?.page} onChange={setOffset} />
          </>
        )}
      </Panel>
      <Drawer open={!!selected} onClose={() => setSelected(null)} title={`${t('operations.logs')} · ${selected?.event || ''}`} subtitle={selected ? `${selected.component} · ${fmtDateTime(selected.ts)}` : undefined} width={620}>
        {selected && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2.5">
              <KeyValue label={t('operations.level')}>{selected.level}</KeyValue>
              <KeyValue label={t('operations.component')} mono>{selected.component}</KeyValue>
              <KeyValue label={t('operations.traceId')} mono>{selected.trace_id || DASH}</KeyValue>
              <KeyValue label={t('operations.runIdCol')} mono>{selected.run_id || DASH}</KeyValue>
            </div>
            <div><div className="section-label mb-1">{t('operations.record')}</div><JsonBlock value={selected} maxHeight={280} /></div>
            {selected.trace_id && (
              <div>
                <div className="section-label mb-1">{t('operations.traceTimeline')} ({traceQ.data?.n_items ?? 0})</div>
                {(traceQ.data?.items || []).map((r: any, i: number) => (
                  <div key={i} className="flex gap-2 items-start py-1 border-b border-border/60 last:border-0 text-[11.5px]">
                    <span className="mono text-muted shrink-0">{fmtDateTime(r.ts).slice(11)}</span>
                    <Badge variant={r.level === 'ERROR' ? 'danger' : r.level === 'WARNING' ? 'warn' : 'neutral'} className="font-mono">{r.event}</Badge>
                    <span className="text-muted truncate">{summarizeLog(r)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Drawer>
    </div>
  );
}

function summarizeLog(r: any): string {
  const skip = new Set(['ts', 'level', 'component', 'event', 'trace_id', 'stage']);
  const parts = Object.entries(r || {}).filter(([k]) => !skip.has(k)).map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : String(v)}`);
  return parts.join(' ').slice(0, 240) || '—';
}

function BackupsTab() {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('backups', '/backups');
  const [sel, setSel] = useState<any | null>(null);
  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'backup_id', header: t('operations.backupId'), cell: (r) => <span className="mono link">{r.backup_id}</span>, accessor: (r) => r.backup_id },
    { key: 'created_at', header: t('operations.createdAt'), cell: (r) => <span className="mono">{fmtDateTime(r.created_at)}</span>, accessor: (r) => r.created_at },
    { key: 'data_version', header: t('operations.versionCol'), cell: (r) => <span className="mono">{r.data_version || DASH}</span>, accessor: (r) => r.data_version },
    { key: 'size_bytes', header: t('operations.size'), align: 'right', cell: (r) => <span className="num">{fmtBytes(r.size_bytes)}</span>, accessor: (r) => r.size_bytes },
    { key: 'n_files', header: t('data.files'), align: 'right', cell: (r) => <span className="num">{r.n_files}</span>, accessor: (r) => r.n_files },
    { key: 'legacy_format', header: t('operations.formatCol'), cell: (r) => r.legacy_format ? <Badge variant="warn">{t('operations.formatV1')}</Badge> : <Badge variant="ok">{t('operations.formatV2')}</Badge>, accessor: (r) => r.legacy_format, width: 88 },
    { key: 'integrity_ok', header: t('operations.integrity'), cell: (r) => <StatusBadge status={r.integrity_ok ? 'PASS' : 'FAIL'} label={`${r.integrity_ok ? t('operations.valid') : t('operations.invalid')} · ${t('operations.filesCheckedLabel', { n: r.n_files_checked })}`} />, accessor: (r) => r.integrity_ok, width: 160 },
    { key: 'restore_drill', header: t('operations.restoreDrill'), cell: (r) => <Badge variant={r.restore_drill?.recorded ? 'ok' : 'neutral'}>{r.restore_drill?.recorded ? t('operations.recorded') : DASH}</Badge>, accessor: (r) => r.restore_drill?.recorded },
  ], [t]);
  return (
    <div className="space-y-3">
      <InfoNote>{t('operations.backupNote')} {lang === 'zh' ? t('operations.restoreDrillNote') : (data?.restore_drill_note || '')}</InfoNote>
      <section className="panel grid grid-cols-2 md:grid-cols-4 divide-x divide-y md:divide-y-0 divide-border">
        <Kpi label={t('operations.totalBackups')} value={<span className="text-left">{data?.n_backups ?? DASH}</span>} />
        <Kpi className="[&_.kpi-value]:whitespace-normal [&_.kpi-value]:overflow-visible [&_.kpi-value]:text-[11.5px] [&_.kpi-value]:leading-4" label={t('operations.latestBackup')} value={<span className="text-left mono break-all">{data?.items?.[0]?.backup_id || DASH}</span>} sub={data?.items?.[0]?.created_at ? fmtDateTime(data.items[0].created_at) : undefined} />
        <Kpi label={t('operations.totalBackupSize')} value={<span className="text-left">{fmtBytes((data?.items || []).reduce((s: number, b: any) => s + (b.size_bytes || 0), 0))}</span>} />
        <Kpi label={t('operations.validBackups')} value={<span className="text-left">{(data?.items || []).filter((b: any) => b.integrity_ok).length} / {data?.n_backups ?? DASH}</span>} />
      </section>
      {error ? <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel> : (
        <Panel title={`${t('operations.backups')} (${data?.n_backups ?? 0})`} noPadding>
          <DataTable columns={columns} rows={data?.items || []} rowKey={(r) => r.backup_id} onRowClick={(r) => setSel(r)} loading={isLoading} empty={<EmptyState title={t('common.empty')} />} />
        </Panel>
      )}
      <Drawer open={!!sel} onClose={() => setSel(null)} title={`${t('operations.backups')} · ${sel?.backup_id || ''}`} width={640}>
        {sel && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2.5">
              <KeyValue label={t('operations.backupId')} mono>{sel.backup_id}</KeyValue>
              <KeyValue label="Label">{sel.label || DASH}</KeyValue>
              <KeyValue label={t('operations.createdAt')} mono>{fmtDateTime(sel.created_at)}</KeyValue>
              <KeyValue label={t('operations.versionCol')} mono>{sel.data_version || DASH}</KeyValue>
              <KeyValue label={t('operations.size')}>{fmtBytes(sel.size_bytes)}</KeyValue>
              <KeyValue label={t('data.files')}>{t('operations.filesCheckedSummary', { total: sel.n_files, checked: sel.n_files_checked })}</KeyValue>
              <KeyValue label={t('operations.integrity')}><StatusBadge status={sel.integrity_ok ? 'PASS' : 'FAIL'} /></KeyValue>
              <KeyValue label={t('operations.forwardPayloads')}>{sel.forward_payload_count ?? DASH}</KeyValue>
              <KeyValue label={t('operations.codeVersion')} mono>{sel.code_version?.code_version || DASH}</KeyValue>
              <KeyValue label={t('operations.commit')} mono>{sel.code_version?.git_commit || DASH}</KeyValue>
            </div>
            {sel.integrity_issues?.length > 0 && <InfoNote tone="danger">{sel.integrity_issues.join(' · ')}</InfoNote>}
            <div>
              <div className="section-label mb-1.5">{t('operations.databases')}</div>
              {Object.entries(sel.databases || {}).map(([kind, db]: [string, any]) => (
                <div key={kind} className="panel p-2.5 mb-2">
                  <div className="flex items-center justify-between mb-1"><span className="mono font-medium text-[12px]">{kind}.sqlite</span><StatusBadge status={db.integrity_check === 'ok' ? 'PASS' : 'FAIL'} label={`integrity: ${db.integrity_check || DASH}`} /></div>
                  <div className="flex flex-wrap gap-1.5">{Object.entries(db.table_counts || {}).map(([t, n]) => <span key={t} className="badge badge-neutral mono">{t}: {String(n)}</span>)}</div>
                </div>
              ))}
            </div>
            <div>
              <div className="section-label mb-1.5">{t('operations.restoreDrill')}</div>
              <div className="text-[12px] text-muted">{lang === 'zh' ? t('operations.restoreDrillNote') : (sel.restore_drill?.note || '')}</div>
              {sel.restore_drill?.recorded && <JsonBlock value={sel.restore_drill.result} maxHeight={200} />}
            </div>
            {sel.recording_verification && <div><div className="section-label mb-1.5">{t('operations.manifestVerification')}</div><JsonBlock value={sel.recording_verification} maxHeight={140} /></div>}
          </div>
        )}
      </Drawer>
    </div>
  );
}

function ParityTab() {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('parity', '/parity');
  if (isLoading) return <LoadingPanel rows={8} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  if (!data?.available) return <Panel><EmptyState title={t('common.notAvailable')} hint={data?.reason || ''} /></Panel>;
  const regs = data.regressions || {};
  const regKeys = Object.keys(regs);
  const levelCols = regKeys;
  const fmtStatus = (s: string) => s === 'PASS' ? t('operations.passed') : s === 'FAIL' ? t('operations.failedL') : s === 'PARTIAL' ? t('operations.partial') : s === 'NOT_RUN' ? t('operations.notRun') : s === 'NOT_FULL_PARITY' ? t('operations.notFull') : s;
  return (
    <div className="space-y-3.5">
      <InfoNote tone="warn" icon={<AlertTriangle size={13} />}>
        <strong>{t('operations.overallStatus')}: {fmtStatus(data.overall_status)} ({data.overall_status})</strong> · {lang === 'zh' ? (data.scope_warning_zh || t('operations.scopeWarning')) : data.scope_warning} · {t('operations.sourceDoc')}: {data.source_doc} · {t('operations.rawArtifacts')}: {data.raw_artifacts_available ? t('forward.available') : t('operations.notCommitted')}
      </InfoNote>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 items-start">
        {(['independent_reference', 'legacy_backtest_engine'] as const).map((ek) => {
          const eng = data.engines?.[ek] || {};
          return (
            <Panel key={ek} title={<>{ek === 'independent_reference' ? <ShieldCheck size={14} /> : <GitBranch size={14} />} {ek === 'independent_reference' ? t('operations.independentRef') : t('operations.legacyEngine')}</>}>
              <div className="text-[11.5px] mono break-all">{eng.modules}</div>
              <div className="text-[11.5px] text-muted mt-1">{lang === 'zh' ? (eng.scope_zh || eng.scope) : eng.scope}</div>
              {eng.note && <div className="text-[11px] text-muted mt-1.5">{lang === 'zh' ? (eng.note_zh || eng.note) : eng.note}</div>}
            </Panel>
          );
        })}
      </div>

      <Panel title={t('operations.regressions')} noPadding>
        {regKeys.length === 0 ? <EmptyState title={t('operations.parityNoRegressions')} /> : (
          <div className="divide-y divide-border">
            {regKeys.map((k) => {
              const r = regs[k];
              const localized = (en: any, zh: any) => (lang === 'zh' ? (zh || en) : en);
              return (
                <div key={k} className="p-3 space-y-1.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="mono font-medium text-[12.5px]">{k}</span>
                    <StatusBadge status={r.status === 'PASS' ? 'PASS' : r.status === 'PARTIAL' ? 'PARTIAL' : r.status === 'NOT_FULL_PARITY' ? 'NOT_FULL_PARITY' : r.status} label={fmtStatus(r.status)} />
                    <span className="text-[11px] text-muted mono">{r.window || DASH}{r.days ? ` · ${r.days}d` : ''}{r.reference ? ` · ${r.reference}` : ''}</span>
                    <span className="ml-auto text-[11.5px] text-muted">{t('operations.parityDivergent')}: <span className="mono text-ink">{r.divergent_days ?? r.divergent_days_l1_l5 ?? DASH}</span></span>
                  </div>
                  <div className="text-[11.5px] text-muted leading-5">{localized(r.scope, r.scope_zh)}</div>
                  <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11.5px]">
                    <span>{t('operations.parityPassedLevels')}: <span className="mono text-ink">{compactLevels(r.passed_levels)}</span></span>
                    <span>{t('operations.notRun')}: <span className="mono text-muted">{compactLevels(r.not_run_levels)}</span></span>
                    {localized(r.reconciliation_passes, r.reconciliation_passes_zh) && <span>{t('operations.reconciliationPasses')}: <span className="text-ink">{localized(r.reconciliation_passes, r.reconciliation_passes_zh)}</span></span>}
                  </div>
                  <div className="text-[11.5px] text-muted leading-5" title={localized(r.note, r.note_zh)}>{localized(r.note, r.note_zh)}</div>
                </div>
              );
            })}
          </div>
        )}
      </Panel>

      <Panel title={t('operations.levels')} noPadding>
        <div className="overflow-auto">
          <table className="table-dense w-full">
            <thead><tr><th>{t('operations.levelLabel')}</th><th>{t('common.name')}</th>{levelCols.map((k) => <th key={k} className="text-center mono" title={k}>{k}</th>)}</tr></thead>
            <tbody>
              {(data.levels || []).map((lv: any) => (
                <tr key={lv.id}>
                  <td className="mono font-medium">{lv.id}</td>
                  <td><span className="font-medium">{lang === 'zh' ? (lv.name_zh || lv.name) : lv.name}</span> <span className="text-muted text-[11px]">· {lang === 'zh' ? (lv.description_zh || lv.description) : lv.description}</span></td>
                  {levelCols.map((k) => {
                    const st = lv.regressions?.[k] || 'NOT_RUN';
                    return <td key={k} className="text-center"><StatusBadge status={st === 'PASS' ? 'PASS' : st === 'FAIL' ? 'FAIL' : 'NOT_RUN'} label={fmtStatus(st)} /></td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title={t('operations.beforeAfter')} noPadding>
        <div className="overflow-auto">
          <table className="table-dense w-full">
            <thead><tr><th>{t('operations.account')}</th><th>{t('operations.strategy')}</th><th className="text-right">{t('operations.preNav')}</th><th className="text-right">{t('operations.postNav')}</th><th className="text-right">{t('operations.preTrades')}</th><th className="text-right">{t('operations.postTrades')}</th><th className="text-right">{t('operations.preFees')}</th><th className="text-right">{t('operations.postFees')}</th><th className="text-center">{t('operations.changed')}</th></tr></thead>
            <tbody>
              {(data.before_after_fix_60d || []).map((r: any) => (
                <tr key={r.account_id} className={r.changed ? 'bg-warn/5' : ''}>
                  <td className="mono">{r.account_id}</td><td>{r.strategy}</td>
                  <td className="num mono">{fmtNum(r.pre_nav, 6)}</td><td className="num mono">{fmtNum(r.post_nav, 6)}</td>
                  <td className="num mono">{r.pre_trades}</td><td className="num mono">{r.post_trades}</td>
                  <td className="num mono">{fmtNum(r.pre_fees, 2)}</td><td className="num mono">{fmtNum(r.post_fees, 2)}</td>
                  <td className="text-center whitespace-nowrap">{r.changed ? <Badge variant="warn">{t('operations.changed')}</Badge> : <span className="text-muted">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={`${t('operations.before60')} (${(data.before_60d_phase7_prefix || []).length})`} noPadding>
          <div className="overflow-auto max-h-[300px]">
            <table className="table-dense w-full">
              <thead><tr><th>{t('operations.account')}</th><th>{t('operations.strategy')}</th><th className="text-right">{t('operations.divergentDays')}</th><th>{t('operations.firstDivergence')}</th><th>{t('operations.firstStage')}</th><th>{t('operations.l1l5Div')}</th></tr></thead>
              <tbody>{(data.before_60d_phase7_prefix || []).map((r: any) => (
                <tr key={r.account_id}><td className="mono">{r.account_id}</td><td>{r.strategy}</td><td className="num mono">{r.divergent_days}</td><td className="mono">{r.first_divergence || '—'}</td><td className="mono text-[11px]">{r.first_stage || '—'}</td><td className="num mono">{r.l1_l5_divergent_days}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>
        <Panel title={`${t('operations.before250')} (${(data.before_250d_phase7_prefix || []).length})`} noPadding>
          <div className="overflow-auto max-h-[300px]">
            <table className="table-dense w-full">
              <thead><tr><th>{t('operations.account')}</th><th>{t('operations.strategy')}</th><th className="text-right">{t('operations.divergentDays')}</th><th>{t('operations.firstDivergence')}</th><th>{t('operations.firstStage')}</th><th>{t('operations.l1l5Div')}</th></tr></thead>
              <tbody>{(data.before_250d_phase7_prefix || []).map((r: any) => (
                <tr key={r.account_id}><td className="mono">{r.account_id}</td><td>{r.strategy}</td><td className="num mono">{r.divergent_days}</td><td className="mono">{r.first_divergence || '—'}</td><td className="mono text-[11px]">{r.first_stage || '—'}</td><td className="num mono">{r.l1_l5_divergent_days}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('operations.rootCauses')}>
          {(data.root_causes || []).map((c: any) => (
            <div key={c.id} className="border border-border rounded-md p-3 mb-2 last:mb-0">
              <div className="flex items-center gap-2 mb-1 flex-wrap"><Badge variant="neutral" className="mono">{c.id}</Badge><span className="text-[12.5px] font-medium">{lang === 'zh' ? (c.title_zh || c.title) : c.title}</span>{c.fixed ? <Badge variant="ok">{t('operations.fixed')}</Badge> : <Badge variant="warn">{t('operations.open')}</Badge>}</div>
              <div className="text-[11.5px] text-muted leading-5">{lang === 'zh' ? (c.description_zh || c.description) : c.description}</div>
            </div>
          ))}
        </Panel>
        <Panel title={t('operations.disclosures')}>
          <ul className="space-y-1.5">
            {(lang === 'zh' ? (data.disclosures_zh || data.disclosures || []) : (data.disclosures || [])).map((d: string, i: number) => <li key={i} className="text-[12px] text-muted flex gap-2"><span>•</span><span>{d}</span></li>)}
          </ul>
        </Panel>
      </div>
      {(data.note || data.note_zh) && <InfoNote tone="muted">{lang === 'zh' ? (data.note_zh || data.note) : data.note}</InfoNote>}
    </div>
  );
}
