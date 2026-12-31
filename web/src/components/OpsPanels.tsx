import { Cpu, GitBranch, Layers, ShieldAlert, Waypoints } from 'lucide-react';
import { useI18n } from '../i18n';
import { DASH, fmtDateTime } from '../lib/format';
import { Badge, InfoNote, KeyValue, Panel, StatusBadge } from './ui';

const CONSISTENCY_KEY: Record<string, string> = {
  CONSISTENT: 'status.CONSISTENT',
  SOURCE_AHEAD: 'status.SOURCE_AHEAD',
  RESTART_REQUIRED: 'status.RESTART_REQUIRED',
  FRONTEND_OUTDATED: 'status.FRONTEND_OUTDATED',
  MIXED_VERSION_RISK: 'status.MIXED_VERSION_RISK',
  UNKNOWN: 'status.UNKNOWN',
};

function Mono({ children, title }: { children: any; title?: string }) {
  return <span className="mono text-[11px] break-all" title={title}>{children ?? DASH}</span>;
}

export function RuntimePanel({ runtime, consistencyState, warnings, deployment }: { runtime?: any; consistencyState?: string; warnings?: string[]; deployment?: any }) {
  const { t } = useI18n();
  if (!runtime) return <Panel title={t('ops.runtimeTitle')}><div className="text-[12px] text-muted">{DASH}</div></Panel>;
  const lp = runtime.loaded_process || {};
  const src = runtime.source || {};
  const fe = runtime.frontend || {};
  const state = consistencyState || runtime.consistency_state || 'UNKNOWN';
  const dep = deployment || {};
  const depCur = dep.current || {};
  const depLast = dep.last_deploy || {};
  return (
    <Panel
      title={<><Cpu size={14} /> {t('ops.runtimeTitle')}</>}
      actions={<span className="flex items-center gap-1.5"><StatusBadge status={state} reason={(warnings && warnings.length ? warnings.join(' · ') : (state === 'CONSISTENT' ? t('ops.runtimeFootNote') : undefined))} /><Badge variant={state === 'CONSISTENT' ? 'ok' : state === 'MIXED_VERSION_RISK' || state === 'UNKNOWN' ? 'danger' : 'warn'}>{runtime.code_version || DASH}</Badge></span>}
      subtitle={t('ops.runtimeSubtitle')}
    >
      <div className="space-y-2.5">
        {(warnings && warnings.length > 0) && (
          <InfoNote tone={state === 'MIXED_VERSION_RISK' ? 'danger' : state === 'CONSISTENT' ? 'muted' : 'warn'} icon={<ShieldAlert size={13} />}>
            {warnings.map((w, i) => <div key={i}>{w}</div>)}
          </InfoNote>
        )}
        {runtime.restart_required && (
          <InfoNote tone="warn" icon={<ShieldAlert size={13} />}>{t('ops.restartRequiredNote')}</InfoNote>
        )}
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4 gap-x-4 gap-y-2.5">
          <KeyValue label={t('ops.loadedVersion')} mono><Mono title={runtime.process_start_commit}>{runtime.code_version}</Mono></KeyValue>
          <KeyValue label={t('ops.processStartCommit')} mono><Mono>{runtime.process_start_commit}</Mono></KeyValue>
          <KeyValue label={t('ops.sourceHead')} mono><Mono>{runtime.source_head_commit}</Mono></KeyValue>
          <KeyValue label={t('ops.sourceBranch')} mono><Mono>{src.source_head_branch || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.frontendBuild')} mono><Mono>{runtime.frontend_build_commit || 'UNKNOWN'}</Mono></KeyValue>
          <KeyValue label={t('ops.frontendBuildId')} mono><Mono>{fe.frontend_build_id || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.frontendBuildTime')} mono><Mono>{fmtDateTime(fe.frontend_build_timestamp)}</Mono></KeyValue>
          <KeyValue label={t('ops.processStart')} mono><Mono>{fmtDateTime(runtime.process_start_time)}</Mono></KeyValue>
          <KeyValue label={t('ops.processId')} mono><Mono>{runtime.process_id ?? DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.pythonVersion')} mono><Mono>{lp.python_version || runtime.python_version || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.backendBuildId')} mono><Mono>{runtime.build_id || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.buildCommit')} mono><Mono>{runtime.build_commit || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.backendBuildTime')} mono><Mono>{fmtDateTime(runtime.build_timestamp)}</Mono></KeyValue>
          <KeyValue label={t('ops.sourceDirty')}><span className="mono text-[11.5px]">{String(src.source_dirty ?? runtime.git_dirty ?? DASH)}</span></KeyValue>
          <KeyValue label={t('ops.lastDailyRunCode')} mono><Mono>{runtime.last_daily_run_commit || 'UNKNOWN'} <span className="text-muted">({runtime.last_daily_run_code_source || 'UNKNOWN'})</span></Mono></KeyValue>
          <KeyValue label={t('common.dataVersion')} mono><Mono>{runtime.data_version || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.executionModel')} mono><Mono>{runtime.execution_model_version || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.strategyVersion')} mono><Mono>{runtime.strategy_version || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.configHash')} mono><Mono title={runtime.config_hash}>{runtime.config_hash ? String(runtime.config_hash).slice(0, 16) : DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.restartRequired')}><Badge variant={runtime.restart_required ? 'warn' : 'ok'}>{runtime.restart_required ? t('ops.yes') : t('ops.no')}</Badge></KeyValue>
          <KeyValue label={t('ops.lastDeploy')} mono><Mono>{depLast.at ? fmtDateTime(depLast.at) : DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.currentRelease')} mono><Mono>{depCur.release_id || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.previousRelease')} mono><Mono>{dep.previous_release_id || DASH}</Mono></KeyValue>
          <KeyValue label={t('ops.deployLock')}>{dep.lock?.locked ? <Badge variant="warn">{t('operations.locked')}</Badge> : <Badge variant="ok">{t('operations.unlocked')}</Badge>}</KeyValue>
        </div>
        <div className="text-[11px] text-muted">{t('ops.runtimeFootNote')}</div>
      </div>
    </Panel>
  );
}

export function DailyOpsPanel({ daily }: { daily?: any }) {
  const { t } = useI18n();
  if (!daily) return <Panel title={t('ops.dailyTitle')}><div className="text-[12px] text-muted">{DASH}</div></Panel>;
  const recon = daily.reconciliation_result || {};
  const backup = daily.backup_status || {};
  const schedState = daily.scheduler_state || (daily.scheduler_installed ? 'INSTALLED' : 'NOT_INSTALLED');
  return (
    <Panel
      title={<><Layers size={14} /> {t('ops.dailyTitle')}</>}
      actions={<StatusBadge status={daily.scheduler_installed ? (daily.scheduler_enabled ? 'INSTALLED_ENABLED' : 'INSTALLED_DISABLED') : 'NOT_INSTALLED'} reason={daily.scheduler_note || t('operations.installedNote')} />}
      subtitle={t('ops.dailySubtitle')}
    >
      <div className="grid grid-cols-2 md:grid-cols-3 gap-x-4 gap-y-2.5">
        <KeyValue label={t('ops.schedulerState')}><span className="mono text-[11.5px]">{schedState}</span></KeyValue>
        <KeyValue label={t('ops.schedulerInstalled')}><Badge variant={daily.scheduler_installed ? 'ok' : 'warn'}>{daily.scheduler_installed ? t('ops.yes') : t('operations.notInstalled')}</Badge></KeyValue>
        <KeyValue label={t('ops.schedulerEnabled')}><Badge variant={daily.scheduler_enabled ? 'ok' : 'warn'}>{daily.scheduler_enabled ? t('ops.yes') : t('ops.notEnabled')}</Badge></KeyValue>
        <KeyValue label={t('ops.lastExecution')} mono><Mono>{fmtDateTime(daily.last_execution_time)}</Mono></KeyValue>
        <KeyValue label={t('ops.lastSuccessDay')} mono><Mono>{daily.last_successful_trading_day || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.nextPlanned')} mono><Mono>{fmtDateTime(daily.next_planned_time)} {daily.next_planned_timezone ? `(${daily.next_planned_timezone})` : ''}</Mono></KeyValue>
        <KeyValue label={t('ops.triggerSource')} mono><Mono>{daily.last_trigger_source || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.readiness')}><StatusBadge status={daily.data_readiness} /></KeyValue>
        <KeyValue label={t('ops.reconciliation')} className="col-span-2 md:col-span-3">
          <span className="flex items-start gap-2 flex-wrap">
            <StatusBadge status={recon.status} reason={recon.reason || recon.classification_note || (recon.errors_sample || []).map((e: any) => `${e.account_id} ${e.date} ${e.code}`).join(' · ') || undefined} />
            <span className="text-[11px] text-muted">{recon.date || ''}</span>
            {recon.reason && <span className="text-[11px] text-muted break-words leading-4">{recon.reason}</span>}
            {recon.error_codes && Object.keys(recon.error_codes).length > 0 && (
              <span className="flex flex-wrap gap-1">{Object.entries(recon.error_codes).map(([code, n]) => <Badge key={code} variant="danger" className="font-mono">{code}: {String(n)}</Badge>)}</span>
            )}
          </span>
        </KeyValue>
        <KeyValue label={t('ops.backupStatus')}>
          <span className="mono text-[11px]">{backup.latest_backup_id || DASH}{backup.integrity_ok === false ? ` (${t('operations.invalid')})` : backup.integrity_ok ? ` (${t('operations.valid')})` : ''}</span>
        </KeyValue>
        <KeyValue label={t('ops.lastDailyBackup')} mono><Mono>{backup.last_daily_backup || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.lastRunStatus')}><StatusBadge status={daily.last_run_status} /></KeyValue>
        <KeyValue label={t('ops.recentError')} className="col-span-2 md:col-span-3">
          {daily.recent_error ? <InfoNote tone="warn">{String(daily.recent_error.error || JSON.stringify(daily.recent_error)).slice(0, 400)}</InfoNote> : <span className="text-[12px] text-muted">{DASH}</span>}
        </KeyValue>
      </div>
      <div className="text-[11px] text-muted mt-2">{daily.scheduler_note || t('operations.installedNote')}</div>
    </Panel>
  );
}

export function DataIntegrityPanel({ integrity }: { integrity?: any }) {
  const { t } = useI18n();
  if (!integrity) return <Panel title={t('ops.integrityTitle')}><div className="text-[12px] text-muted">{DASH}</div></Panel>;
  const rows = integrity.placeholder_rows || [];
  const warnings = integrity.historical_data_quality_warnings || [];
  return (
    <Panel
      title={<><GitBranch size={14} /> {t('ops.integrityTitle')}</>}
      actions={<StatusBadge status={integrity.historical_placeholders_present ? 'WARNING' : 'READY'} label={integrity.historical_placeholders_present ? t('ops.placeholdersPresent') : t('ops.noPlaceholders')} reason={(integrity.historical_data_quality_warnings || []).join(' · ') || undefined} />}
      subtitle={t('ops.integritySubtitle')}
    >
      <div className="grid grid-cols-2 md:grid-cols-3 gap-x-4 gap-y-2.5">
        <KeyValue label={t('common.dataVersion')} mono><Mono>{integrity.data_version || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.latestMarketDate')} mono><Mono>{integrity.latest_market_date || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.benchmarkView')} mono><Mono>{integrity.benchmark_derived_view_used || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.benchmarkVersion')} mono><Mono>{integrity.benchmark_calculation_version || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.benchmarkStatus')}><StatusBadge status={integrity.benchmark_status} reason={integrity.benchmark_reason || integrity.benchmark_unavailable_reason || integrity.benchmark_restatement_reason || undefined} /></KeyValue>
        <KeyValue label={t('ops.benchmarkDate')} mono><Mono>{integrity.benchmark_trading_date || DASH}</Mono></KeyValue>
        <KeyValue label={t('ops.placeholdersCount')}><span className="mono text-[11.5px]">{integrity.benchmark_placeholders_count ?? 0}</span></KeyValue>
        <KeyValue label={t('ops.originalLedgerModified')}><Badge variant={integrity.original_paper_db_modified ? 'danger' : 'ok'}>{integrity.original_paper_db_modified ? t('ops.yes') : t('ops.no')}</Badge></KeyValue>
        <KeyValue label={t('ops.qualityWarnings')}><span className="mono text-[11.5px]">{integrity.warnings_count ?? warnings.length}</span></KeyValue>
        {(() => {
          const dq = integrity.data_quality || {};
          const val = dq.validation || {};
          return (
            <>
              <KeyValue label={t('ops.gapsTotal')} mono><Mono>{dq.gaps_total ?? DASH}</Mono></KeyValue>
              <KeyValue label={t('ops.validationFailed')} mono><Mono>{val.failed ?? DASH}</Mono></KeyValue>
              <KeyValue label={t('ops.validationWarnings')} mono><Mono>{val.passed_with_warnings ?? DASH}</Mono></KeyValue>
              <KeyValue label={t('ops.readinessDetail')}><StatusBadge status={dq.readiness_status} /></KeyValue>
              <KeyValue label={t('ops.expectedDate')} mono><Mono>{dq.expected_trading_date || DASH}</Mono></KeyValue>
              <KeyValue label={t('ops.missingSymbols')} mono><Mono>{dq.missing_count ?? DASH}</Mono></KeyValue>
            </>
          );
        })()}
      </div>
      {rows.length > 0 && (
        <div className="mt-3 overflow-auto">
          <div className="section-label mb-1">{t('ops.placeholderRows')}</div>
          <table className="w-full text-[11.5px]">
            <thead><tr className="text-muted text-left"><th className="py-1 pr-2">{t('common.account')}</th><th className="py-1 pr-2">{t('common.date')}</th><th className="py-1 pr-2">{t('ops.originalStored')}</th><th className="py-1 pr-2">{t('ops.derived')}</th><th className="py-1">{t('ops.kind')}</th></tr></thead>
            <tbody>
              {rows.map((r: any, i: number) => (
                <tr key={i} className="border-t border-border/60">
                  <td className="py-1 pr-2 mono">{r.account_id}</td>
                  <td className="py-1 pr-2 mono">{r.trading_date}</td>
                  <td className="py-1 pr-2 mono">{fmtNumSafe(r.original_stored_nav)}</td>
                  <td className="py-1 pr-2 mono">{fmtNumSafe(r.derived_nav)}</td>
                  <td className="py-1 text-muted">{r.kind}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {warnings.length > 0 && (
        <div className="mt-3 space-y-1">
          <div className="section-label">{t('ops.qualityWarnings')}</div>
          {warnings.map((w: string, i: number) => <div key={i} className="text-[11.5px] text-muted leading-4">• {w}</div>)}
        </div>
      )}
    </Panel>
  );
}

function fmtNumSafe(v: any) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return DASH;
  return Number(v).toFixed(6);
}

function TrackCard({ track, titleKey }: { track: any; titleKey: string }) {
  const { t } = useI18n();
  const days = track?.per_day || [];
  return (
    <div className="border border-border rounded-md p-3 space-y-2 min-w-0">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-[12.5px] font-semibold">{t(titleKey)}</span>
        <Badge variant={track?.synthetic_demo ? 'warn' : 'blue'} className="font-mono">{track?.track || DASH}</Badge>
        <Badge variant={track?.available ? 'ok' : 'neutral'}>{track?.available ? t('ops.available') : t('common.notAvailable')}</Badge>
        {track?.synthetic_demo && <Badge variant="warn">{t('common.synthetic')}</Badge>}
        <span className="ml-auto text-[11px] text-muted mono">{track?.proof_grade || DASH}</span>
      </div>
      <div className="text-[11px] text-muted leading-4 break-words">{track?.model || DASH} · {t('ops.cadence')}: <span className="mono">{track?.cadence || DASH}</span></div>
      <div className="grid grid-cols-3 md:grid-cols-6 gap-x-3 gap-y-1.5 text-[11.5px]">
        <div><div className="text-muted text-[10.5px]">{t('ops.frozen')}</div><div className="mono font-medium">{track?.frozen_count ?? DASH}</div></div>
        <div><div className="text-muted text-[10.5px]">{t('ops.evaluated')}</div><div className="mono font-medium">{track?.evaluated_count ?? DASH}</div></div>
        <div><div className="text-muted text-[10.5px]">{t('ops.partiallyEvaluated')}</div><div className="mono font-medium">{track?.partially_evaluated_count ?? DASH}</div></div>
        <div><div className="text-muted text-[10.5px]">{t('ops.pending')}</div><div className="mono font-medium">{track?.pending_count ?? DASH}</div></div>
        <div><div className="text-muted text-[10.5px]">{t('ops.missed')}</div><div className="mono font-medium">{track?.missed_count ?? DASH}</div></div>
        <div><div className="text-muted text-[10.5px]">{t('ops.validReturns')}</div><div className="mono font-medium">{track?.valid_realized_return_count ?? DASH}</div></div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-x-3 gap-y-1 text-[11px]">
        <div><span className="text-muted">{t('ops.latestSignal')}: </span><span className="mono">{track?.latest_signal_date || DASH}</span></div>
        <div><span className="text-muted">{t('ops.latestEvaluation')}: </span><span className="mono">{fmtDateTime(track?.latest_evaluation_date)}</span></div>
        <div><span className="text-muted">{t('ops.targetDate')}: </span><span className="mono">{track?.target_execution_date || DASH}</span></div>
        <div className="min-w-0"><span className="text-muted">{t('common.dataVersion')}: </span><span className="mono break-all">{track?.data_version || DASH}</span></div>
      </div>
      {(track?.by_provenance || track?.proof_grade_counts) && (
        <div className="flex items-center gap-1.5 flex-wrap">
          {Object.entries(track?.by_provenance || {}).map(([k, v]: any) => <Badge key={`p-${k}`} variant="neutral" className="font-mono">{k}: {v && typeof v === 'object' ? String(v.frozen ?? '') : String(v)}</Badge>)}
          {Object.entries(track?.proof_grade_counts || {}).map(([k, v]) => <Badge key={`g-${k}`} variant="neutral" className="font-mono">{k}: {String(v)}</Badge>)}
        </div>
      )}
      {days.length > 0 && (
        <div className="overflow-auto">
          <table className="w-full text-[11px]">
            <thead><tr className="text-muted text-left"><th className="py-1 pr-2">{t('forward.signalDate')}</th><th className="py-1 pr-2">{t('paper.targetDate')}</th><th className="py-1 pr-2">{t('ops.frozen')}</th><th className="py-1 pr-2">{t('ops.evaluated')}</th><th className="py-1 pr-2">{t('ops.pending')}</th><th className="py-1 pr-2">{t('ops.dataVersionCol')}</th></tr></thead>
            <tbody>
              {days.map((d: any, i: number) => (
                <tr key={i} className="border-t border-border/60">
                  <td className="py-1 pr-2 mono">{d.signal_date || DASH}</td>
                  <td className="py-1 pr-2 mono">{d.target_execution_date || DASH}</td>
                  <td className="py-1 pr-2 mono">{d.frozen ?? DASH}</td>
                  <td className="py-1 pr-2 mono">{d.evaluated ?? DASH}</td>
                  <td className="py-1 pr-2 mono">{d.pending ?? DASH}</td>
                  <td className="py-1 pr-2 mono text-muted">{d.data_version || DASH}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {track?.note && <div className="text-[11px] text-muted leading-4">{track.note}</div>}
    </div>
  );
}

export function ForwardTracksPanel({ tracks, compact = false }: { tracks?: any; compact?: boolean }) {
  const { t } = useI18n();
  const legacy = tracks?.CONTINUOUS_PAPER_ACCOUNT_FORWARD;
  const daily = tracks?.DAILY_FACTOR_OBSERVATION_V3;
  if (!legacy && !daily) return <Panel title={t('ops.forwardTitle')}><div className="text-[12px] text-muted">{DASH}</div></Panel>;
  if (compact) {
    return (
      <section className="panel px-3.5 py-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px]" data-testid="forward-tracks-strip">
        <span className="font-medium flex items-center gap-1.5"><Waypoints size={13} /> {t('ops.forwardTitle')}</span>
        <span className="text-muted">{t('ops.legacyTrack')}: <span className="mono text-ink">{legacy?.frozen_count ?? DASH}</span> {t('ops.frozen')} · <span className="mono text-ink">{legacy?.evaluated_count ?? DASH}</span> {t('ops.evaluated')} · <span className="mono text-ink">{legacy?.valid_realized_return_count ?? DASH}</span> {t('ops.validReturns')}</span>
        <span className="text-muted">{t('ops.dailyTrack')}: <span className="mono text-ink">{daily?.frozen_count ?? DASH}</span> {t('ops.frozen')} · <span className="mono text-ink">{daily?.evaluated_count ?? DASH}</span> {t('ops.evaluated')} · <span className="mono text-ink">{daily?.pending_count ?? DASH}</span> {t('ops.pending')}</span>
        {daily?.latest_signal_date && <span className="text-muted">{t('ops.latestSignal')}: <span className="mono text-ink">{daily.latest_signal_date} → {daily.target_execution_date || DASH}</span></span>}
        <span className="ml-auto text-muted">{t('ops.separationShort')}</span>
      </section>
    );
  }
  return (
    <Panel title={<><Waypoints size={14} /> {t('ops.forwardTitle')}</>} subtitle={t('ops.forwardSubtitle')} actions={<Badge variant="neutral">{(tracks?.separation?.merged_counts === false) ? t('ops.separated') : ''}</Badge>}>
      <div className="space-y-3">
        {tracks?.separation?.rule && <InfoNote tone="blue">{tracks.separation.rule}</InfoNote>}
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
          <TrackCard track={legacy} titleKey="ops.legacyTrack" />
          <TrackCard track={daily} titleKey="ops.dailyTrack" />
        </div>
      </div>
    </Panel>
  );
}

export function ManifestsPanel({ manifests }: { manifests?: any }) {
  const { t } = useI18n();
  const items = manifests?.items || [];
  return (
    <Panel title={t('ops.manifestsTitle')} subtitle={t('ops.manifestsSubtitle')} noPadding>
      <div className="overflow-auto">
        <table className="w-full text-[11px]" data-testid="manifests-table">
          <thead>
            <tr className="text-muted text-left border-b border-border">
              <th className="px-3 py-1.5">{t('ops.runId')}</th>
              <th className="px-2 py-1.5">{t('ops.runType')}</th>
              <th className="px-2 py-1.5">{t('ops.trigger')}</th>
              <th className="px-2 py-1.5">{t('common.status')}</th>
              <th className="px-2 py-1.5">{t('ops.codeVersion')}</th>
              <th className="px-2 py-1.5">{t('ops.dataVersionCol')}</th>
              <th className="px-2 py-1.5">{t('ops.versionProvenance')}</th>
              <th className="px-2 py-1.5">{t('ops.inferred')}</th>
              <th className="px-3 py-1.5">{t('ops.startTime')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((m: any, i: number) => (
              <tr key={`${m.run_id}-${i}`} className="border-b border-border/50">
                <td className="px-3 py-1 mono break-all">{m.run_id}</td>
                <td className="px-2 py-1">{m.run_type}</td>
                <td className="px-2 py-1">{m.trigger}</td>
                <td className="px-2 py-1"><StatusBadge status={m.status} /></td>
                <td className="px-2 py-1 mono">{m.code_version || DASH}</td>
                <td className="px-2 py-1 mono">{m.data_version || DASH}</td>
                <td className="px-2 py-1 mono">{m.task_execution_version_provenance || DASH}</td>
                <td className="px-2 py-1">{m.inferred ? <Badge variant="warn">{t('ops.inferred')}</Badge> : <Badge variant="ok">{t('ops.recorded')}</Badge>}</td>
                <td className="px-3 py-1 mono text-muted">{fmtDateTime(m.start_time)}</td>
              </tr>
            ))}
            {items.length === 0 && <tr><td colSpan={9} className="px-3 py-4 text-center text-muted">{t('common.empty')}</td></tr>}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

export default function OpsPanelsPlaceholder() { return null; }
