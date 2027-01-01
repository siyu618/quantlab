import { useMemo, useState } from 'react';
import { useNavigate, useParams, Link } from 'react-router-dom';
import { ArrowLeft, BarChart3, BookOpenText, ExternalLink, Info } from 'lucide-react';
import { useApiQuery } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, InfoNote, JsonBlock, KeyValue, LoadingPanel, Panel, StatusBadge } from '../components/ui';
import { useI18n } from '../i18n';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtNum, fmtP, fmtPct, toneClass, quantileLabel } from '../lib/format';
import { localizeKnown, localizeKnownList } from '../lib/localize';

export default function FactorDetailPage() {
  const { lang, t } = useI18n();
  const [quantileKey, setQuantileKey] = useState<string>('');
  const navigate = useNavigate();
  const { factorId = '' } = useParams();
  const theme = useChartTheme();
  const { data, isLoading, error, refetch } = useApiQuery<any>(`factor-${factorId}`, `/factors/${factorId}`);

  const icOption = useMemo(() => {
    const rows = data?.sections?.ic_series?.series || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 52, right: 12, top: 16, bottom: 24 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (v == null ? DASH : Number(v).toFixed(4)) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.year), ...baseAxis(theme), splitLine: { show: false } },
      yAxis: { type: 'value', ...baseAxis(theme) },
      series: [{ type: 'bar', barMaxWidth: 22, data: rows.map((r: any) => ({ value: r.rank_ic, itemStyle: { color: (r.rank_ic ?? 0) >= 0 ? theme.up : theme.down } })) }],
    };
  }, [data, theme]);

  const monthlyOption = useMemo(() => {
    const rows = data?.sections?.ic_series?.monthly_series || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 52, right: 12, top: 16, bottom: 24 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (v == null ? DASH : Number(v).toFixed(4)) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.month), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true } },
      yAxis: { type: 'value', ...baseAxis(theme) },
      series: [{ type: 'line', showSymbol: false, data: rows.map((r: any) => r.rank_ic), lineStyle: { width: 1.5, color: theme.brand }, areaStyle: { color: theme.brand, opacity: 0.08 } }],
    };
  }, [data, theme]);

  const quantileGroups: any[] = data?.sections?.quantile_returns?.groups || [];
  const qSelected = quantileGroups.find((g) => g.key === quantileKey)
    || quantileGroups.find((g) => g.n_groups === 10)
    || quantileGroups[0];

  const quantileOption = useMemo(() => {
    const q = qSelected;
    if (!q?.groups?.length) return null;
    const labels = q.groups.map((g: any) => quantileLabel(g.group ?? g.label));
    return {
      animation: false,
      grid: { left: 56, right: 12, top: 16, bottom: 24 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (v == null ? DASH : fmtPct(v)) },
      xAxis: { type: 'category', data: labels, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, interval: 0 } },
      yAxis: { type: 'value', ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v * 100).toFixed(2)}%` } },
      series: [{ type: 'bar', barMaxWidth: 30, data: q.groups.map((g: any) => ({ value: g.mean_forward_return, itemStyle: { color: (g.mean_forward_return ?? 0) >= 0 ? theme.up : theme.down } })) }],
    };
  }, [qSelected, theme]);

  const corrOption = useMemo(() => {
    const rows = (data?.sections?.correlation?.top_correlations || []).slice(0, 10);
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 150, right: 16, top: 8, bottom: 20 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (v == null ? DASH : Number(v).toFixed(3)) },
      xAxis: { type: 'value', min: -1, max: 1, ...baseAxis(theme) },
      yAxis: { type: 'category', data: rows.map((r: any) => r.factor_id), ...baseAxis(theme), splitLine: { show: false } },
      series: [{ type: 'bar', barMaxWidth: 12, data: rows.map((r: any) => ({ value: r.corr, itemStyle: { color: (r.corr ?? 0) >= 0 ? theme.palette[0] : theme.palette[5] } })) }],
    };
  }, [data, theme]);

  if (isLoading) return <PageBody><LoadingPanel rows={10} /></PageBody>;
  if (error) return <PageBody><Panel><ErrorState error={error} onRetry={() => refetch()} /><div className="p-3"><Button onClick={() => navigate('/alpha-library')}><ArrowLeft size={13} /> {t('alpha.backToList')}</Button></div></Panel></PageBody>;
  if (!data?.available) return <PageBody><EmptyState title={t('errors.notFound')} action={<Button onClick={() => navigate('/alpha-library')}>{t('alpha.backToList')}</Button>} /></PageBody>;

  const f = data.factor;
  const s = data.sections || {};
  const cf = s.custom_factor;
  const stVariant = (st: any) => (st === 'PASS' || st === 'SUCCEEDED' || st === 'IDENTICAL') ? 'ok' : (st === 'FAIL' || st === 'FAILED' || st === 'DIFFERENT') ? 'danger' : (st === 'WARN' || st === 'APPROVAL_REQUIRED' || st === 'UNAVAILABLE' || st === 'TIMEOUT' || st === 'VALIDATING') ? 'warn' : 'neutral';
  const sec = (title: string, icon: any, content: any) => (
    <Panel title={<>{icon} {title}</>}>{content}</Panel>
  );
  return (
    <PageBody>
      <PageHeader
        title={<span className="flex items-center gap-2 flex-wrap"><span className="mono">{f.factor_id}</span><span>{f.name}</span><Badge variant="neutral">{f.family}</Badge>{f.source === 'custom_research' && <Badge variant={f.is_agent_generated ? 'warn' : 'neutral'}>{f.is_agent_generated ? t('alpha.agentGenerated') : (f.source_type || 'CUSTOM')}</Badge>}{f.source === 'custom_research' && <Badge variant="neutral" className="mono">v{f.factor_version}</Badge>}<span className="mono text-[11px] text-muted">{f.lifecycle}</span></span>}
        subtitle={f.description}
        meta={<><span>{t('alpha.researchSource')}: <span className="mono text-ink">{f.research_source}</span></span><span>·</span><span>{t('common.dataVersion')}: <span className="mono text-ink">{f.research_data_version || DASH}</span></span><span>·</span><span>{f.research_layer}</span></>}
        actions={<Button onClick={() => navigate('/alpha-library')}><ArrowLeft size={13} /> {t('alpha.backToList')}</Button>}
      />
      {cf && (
        <div className="mb-3.5 space-y-3.5">
          <Panel title={<>{t('alpha.customFactor')} <Badge variant={cf.is_agent_generated ? 'warn' : 'neutral'} className="ml-1">{cf.is_agent_generated ? t('alpha.agentGenerated') : cf.source_type}</Badge> <Badge variant="neutral" className="mono">v{cf.factor_version}</Badge> <Badge variant={stVariant(cf.validation_status)}>{t('alpha.validationStatus')}: {cf.validation_status}</Badge> <Badge variant={stVariant(cf.lifecycle_status)}>{cf.lifecycle_status}</Badge></>}>
            <div className="space-y-2.5">
              <InfoNote>{localizeKnown(cf.honesty_note, lang)}</InfoNote>
              {cf.failure_reason && <InfoNote tone="danger">{t('alpha.failureReason')}: {cf.failure_reason}</InfoNote>}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
                <KeyValue label={t('alpha.factorVersion')} mono>{cf.factor_version || DASH}</KeyValue>
                <KeyValue label={t('alpha.definitionType')} mono>{cf.definition_type || DASH}</KeyValue>
                <KeyValue label={t('alpha.researchWorkspace')} mono>{cf.research_id || DASH}</KeyValue>
                <KeyValue label={t('alpha.sourceType') || 'Source'}>{cf.source_type || DASH}{cf.source_reference ? ` · ${cf.source_reference}` : ''}</KeyValue>
                <KeyValue label={t('alpha.codeHash')} mono>{cf.code_hash ? String(cf.code_hash).slice(0, 16) : DASH}</KeyValue>
                <KeyValue label={t('alpha.contentHash')} mono>{cf.content_hash ? String(cf.content_hash).slice(0, 16) : DASH}</KeyValue>
                <KeyValue label={t('alpha.validationStatus')}>{cf.validation_status || DASH}</KeyValue>
                <KeyValue label={t('alpha.reproductionStatus')}><Badge variant={stVariant(cf.reproduction?.status)}>{cf.reproduction?.status || DASH}</Badge></KeyValue>
              </div>
              <div className="text-[11.5px] text-muted">{t('alpha.notPromoted')}</div>
            </div>
          </Panel>
          <Panel title={<>{t('alpha.pythonDefinition')}</>}>
            <div className="space-y-2.5">
              <KeyValue label={t('alpha.formula')} className="block"><span className="mono text-[12px] whitespace-pre-wrap break-words">{cf.mathematical_definition || DASH}</span></KeyValue>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
                <KeyValue label={t('alpha.frequency')}>{cf.frequency || DASH}</KeyValue>
                <KeyValue label={t('alpha.lookback')}>{cf.lookback ?? DASH}</KeyValue>
                <KeyValue label={t('alpha.requiredFields')}>{Array.isArray(cf.required_fields) ? cf.required_fields.join(', ') : DASH}</KeyValue>
                <KeyValue label={t('alpha.parameters')} mono>{JSON.stringify(cf.parameters || {})}</KeyValue>
              </div>
              {cf.definition_type === 'expression' && (
                <pre className="mono text-[11.5px] bg-surface2 border border-border rounded px-2.5 py-2 overflow-auto max-h-48 whitespace-pre-wrap break-words">{cf.expression || DASH}</pre>
              )}
              {cf.definition_type === 'python' && (
                <details open={Boolean(cf.python_code)}>
                  <summary className="cursor-pointer text-[12px] text-muted hover:text-ink">{t('alpha.pythonDefinition')}</summary>
                  <pre className="mono text-[11.5px] bg-surface2 border border-border rounded px-2.5 py-2 overflow-auto max-h-80 whitespace-pre-wrap break-words">{cf.python_code || DASH}</pre>
                </details>
              )}
            </div>
          </Panel>
          <Panel title={<>{t('alpha.validationChecks')}</>}>
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant={stVariant(cf.validation?.status)}>{t('alpha.validationStatus')}: {cf.validation?.status || cf.validation_status || DASH}</Badge>
                {cf.validation?.summary && Object.entries(cf.validation.summary).map(([k, v]) => <Badge key={k} variant={k === 'FAIL' ? 'danger' : k === 'WARN' ? 'warn' : k === 'PASS' ? 'ok' : 'neutral'} className="mono">{k} {String(v)}</Badge>)}
              </div>
              {(cf.validation?.failed_checks || []).length > 0 && (
                <div className="space-y-1">
                  {(cf.validation.failed_checks || []).map((c: any, i: number) => (
                    <div key={i} className="text-[11.5px] text-danger">• <span className="mono">{c.check_id}</span>: {c.detail}</div>
                  ))}
                </div>
              )}
              {(cf.validation?.warning_checks || []).slice(0, 6).map((c: any, i: number) => (
                <div key={`w-${i}`} className="text-[11.5px] text-muted">• <span className="mono">{c.check_id}</span> (WARN): {c.detail}</div>
              ))}
              {(cf.validation?.checks || []).length > 0 && (
                <details>
                  <summary className="cursor-pointer text-[12px] text-muted hover:text-ink">{t('alpha.validationChecks')} ({cf.validation.checks.length})</summary>
                  <table className="table-dense w-full mt-1.5">
                    <thead><tr><th>{t('alpha.validationChecks')}</th><th>{t('common.status')}</th><th>{t('alpha.metricValue')}</th></tr></thead>
                    <tbody>{cf.validation.checks.map((c: any, i: number) => (
                      <tr key={i}><td className="mono">{c.check_id}</td><td><Badge variant={stVariant(c.status)}>{c.status}</Badge></td><td className="text-[11.5px]">{c.detail}</td></tr>
                    ))}</tbody>
                  </table>
                </details>
              )}
              {(cf.validation?.next_actions || []).length > 0 && (
                <div className="text-[11.5px] text-muted">
                  <span className="font-medium">{t('alpha.nextActions')}:</span>
                  <ul className="mt-1 space-y-0.5">{(cf.validation.next_actions || []).map((a: string, i: number) => <li key={i} className="mono break-words">• {a}</li>)}</ul>
                </div>
              )}
            </div>
          </Panel>
          <Panel title={<>{t('alpha.runs')}</>}>
            <div className="space-y-3">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
                <KeyValue label={t('alpha.runStatus')}><Badge variant={stVariant(cf.latest_execution?.status)}>{cf.latest_execution?.status || DASH}</Badge></KeyValue>
                <KeyValue label={t('alpha.backend')} mono>{cf.latest_execution?.backend || DASH}</KeyValue>
                <KeyValue label={t('alpha.wallSeconds')}>{fmtNum(cf.latest_execution?.wall_seconds, 2)}</KeyValue>
                <KeyValue label={t('alpha.peakMemoryMb')}>{fmtNum(cf.latest_execution?.peak_memory_mb, 1)}</KeyValue>
                <KeyValue label={t('alpha.cpuSeconds')}>{fmtNum(cf.latest_execution?.cpu_time_s, 2)}</KeyValue>
                <KeyValue label={t('alpha.isolationClaim')} className="col-span-2 md:col-span-3"><span className="mono text-[11px]">{cf.latest_execution?.isolation_claim || DASH}</span></KeyValue>
              </div>
              {(cf.latest_execution?.limits_not_enforced || []).length > 0 && (
                <div className="text-[11.5px] text-muted">{t('alpha.isolationClaim')}: {cf.latest_execution.limits_not_enforced.join(', ')} (not enforced)</div>
              )}
              {(cf.latest_execution?.reason || cf.latest_execution?.error) && (
                <InfoNote tone="danger">{t('alpha.failureReason')}: {cf.latest_execution?.reason || cf.latest_execution?.error}</InfoNote>
              )}
              {(cf.latest_execution?.warnings || []).slice(0, 3).map((w: string, i: number) => (
                <div key={`exec-warn-${i}`} className="text-[11.5px] text-muted">⚠ {w}</div>
              ))}
              {(cf.runs || []).length === 0 ? <div className="text-[12px] text-muted">{t('alpha.noRunsYet')}</div> : (
                <table className="table-dense w-full">
                  <thead><tr><th>{t('alpha.runs')}</th><th>{t('common.status')}</th><th>{t('alpha.backend')}</th><th className="text-right">{t('alpha.wallSeconds')}</th><th className="text-right">{t('alpha.peakMemoryMb')}</th><th className="text-right">{t('alpha.rankIc')}</th><th className="text-right">{t('alpha.hacT')}</th></tr></thead>
                  <tbody>{cf.runs.map((r: any, i: number) => (
                    <tr key={r.run_id || i}>
                      <td className="mono text-[11px]">{r.run_id}{r.created_at ? <div className="text-[10px] text-muted">{r.created_at}</div> : null}</td>
                      <td><Badge variant={stVariant(r.execution?.status || r.status)}>{r.execution?.status || r.status}</Badge></td>
                      <td className="mono text-[11px]">{r.backend || DASH}</td>
                      <td className="num">{fmtNum(r.execution?.wall_seconds, 2)}</td>
                      <td className="num">{fmtNum(r.execution?.peak_memory_mb, 1)}</td>
                      <td className="num">{fmtNum(r.metrics?.mean_rank_ic, 4)}</td>
                      <td className="num">{fmtNum(r.metrics?.hac_t, 2)}</td>
                    </tr>
                  ))}</tbody>
                </table>
              )}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div className="space-y-1">
                  <div className="section-label">{t('alpha.experimentsHistory')} ({cf.experiments?.length || 0})</div>
                  {(cf.experiments || []).length === 0 ? <div className="text-[11.5px] text-muted">{DASH}</div> : (cf.experiments || []).slice().reverse().map((e: any, i: number) => (
                    <div key={e.experiment_id || i} className="text-[11.5px]">
                      <span className="mono">{e.experiment_id}</span> · <Badge variant={stVariant(e.status)}>{e.status}</Badge>
                      <span className="text-muted"> · {e.created_at || DASH}</span>
                      {e.error && <div className="text-danger">{e.error}</div>}
                    </div>
                  ))}
                </div>
                <div className="space-y-1">
                  <div className="section-label">{t('alpha.reproduction')}</div>
                  {cf.reproduction?.latest ? (
                    <div className="text-[11.5px] space-y-0.5">
                      <div><Badge variant={stVariant(cf.reproduction.latest.classification)}>{cf.reproduction.latest.classification}</Badge> <span className="mono">{cf.reproduction.latest.run_id || ''}</span></div>
                      <div className="text-muted">{t('alpha.reproductionStatus')}: {cf.reproduction.latest.reproduced_at || DASH} · diff={fmtNum(cf.reproduction.latest.metrics_max_abs_diff, 6)}</div>
                    </div>
                  ) : <div className="text-[11.5px] text-muted">{cf.reproduction?.status || DASH}</div>}
                  <div className="text-[11.5px] text-muted break-words">{t('alpha.researchReport')}: <span className="mono">{cf.report?.result_path || DASH}</span></div>
                </div>
              </div>
            </div>
          </Panel>
        </div>
      )}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5 items-start">
        {sec(t('alpha.sectionDefinition'), <Info size={14} />, (
          <div className="space-y-3">
            <div className="text-[12px] text-muted">{f.description || DASH}</div>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
              <KeyValue label={t('alpha.direction')}>{f.direction || DASH}</KeyValue>
              <KeyValue label={t('alpha.frequency')}>{f.frequency || DASH}</KeyValue>
              <KeyValue label={t('alpha.lookback')}>{f.lookback ?? DASH}</KeyValue>
              <KeyValue label={t('alpha.minObs')}>{f.min_observations ?? DASH}</KeyValue>
              <KeyValue label={t('alpha.dataAvailability')}>{f.data_availability || DASH}</KeyValue>
              <KeyValue label={t('alpha.rationale')} className="col-span-2 md:col-span-3">{f.rationale || DASH}</KeyValue>
            </div>
          </div>
        ))}
        {sec(t('alpha.sectionPaper'), <BookOpenText size={14} />, (
          <div className="space-y-2">
            <div className="text-[12px] text-muted">{localizeKnown(s.source_paper?.note, lang)}</div>
            <div className="flex flex-wrap gap-1.5">
              {(s.source_paper?.paper_ids || []).map((pid: string) => (
                <Link key={pid} to={`/papers/${pid}`} className="badge badge-blue mono">{pid} <ExternalLink size={10} /></Link>
              ))}
              {(s.source_paper?.paper_ids || []).length === 0 && <span className="text-[12px] text-muted">{DASH}</span>}
            </div>
            <KeyValue label={t('alpha.researchSource')}>{f.research_source} · {f.author}</KeyValue>
          </div>
        ))}
        {sec(t('alpha.sectionDeps'), <Info size={14} />, (
          <div className="grid grid-cols-1 gap-2.5">
            <KeyValue label={t('alpha.requiredFields')}>{Array.isArray(f.required_fields) ? f.required_fields.join(', ') : DASH}</KeyValue>
          </div>
        ))}
        {sec(t('alpha.sectionExpression'), <Info size={14} />, (
          <div className="space-y-2">
            <div className="section-label">{t('alpha.formula')}</div>
            <div className="mono text-[12px] bg-surface2 border border-border rounded px-2.5 py-2 break-words whitespace-pre-wrap">{f.formula || DASH}</div>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
              <KeyValue label={t('alpha.implHash')} mono>{f.implementation_hash || DASH}</KeyValue>
              <KeyValue label={t('alpha.parameters')} mono>{JSON.stringify(f.parameters || {})}</KeyValue>
              <KeyValue label={t('research.version')} mono>{f.version || DASH}</KeyValue>
            </div>
          </div>
        ))}
        {sec(t('alpha.sectionHistory'), <Info size={14} />, (
          <div className="space-y-2 text-[12px]">
            <div className="flex items-center gap-2"><StatusBadge status={f.quality_gate?.screening_status === 'valid' ? 'PASS' : f.quality_gate?.screening_status === 'invalid' ? 'FAIL' : f.quality_gate?.screening_status === 'warning' ? 'WARNING' : 'UNKNOWN'} label={`screening: ${f.quality_gate?.screening_status || 'N/A'}`} /><Badge variant="neutral" className="mono">data {s.research_history?.screening_data_version || DASH}</Badge></div>
            <div className="text-muted">{s.research_history?.layer}</div>
            <div className="text-muted">{t('alpha.registered')}: {s.research_history?.screening_factors ?? DASH}</div>
            {localizeKnownList(s.research_history?.notes, lang).map((n: string, i: number) => <div key={i} className="text-[11.5px] text-muted">• {n}</div>)}
          </div>
        ))}
        {sec(t('alpha.sectionIc'), <BarChart3 size={14} />, (
          <div className="space-y-2">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
              <KeyValue label={t('alpha.rankIc')}>{fmtNum(f.rank_ic, 4)}</KeyValue>
              <KeyValue label={t('alpha.icir')}>{fmtNum(f.icir, 3)}</KeyValue>
              <KeyValue label={t('alpha.hacT')}>{fmtNum(f.hac_t, 2)}</KeyValue>
              <KeyValue label={t('alpha.hacP')}>{fmtP(f.hac_p)}</KeyValue>
              <KeyValue label={t('alpha.qValue')}>{fmtP(f.q_value_bh)}</KeyValue>
            </div>
            {icOption ? <LazyChart option={icOption} height={180} ariaLabel="yearly rank ic" /> : <EmptyState title={t('common.noData')} />}
            <div className="text-[11px] text-muted">{s.ic_series?.granularity === 'yearly' ? t('alpha.granularityYearly') : s.ic_series?.granularity} · {localizeKnown(s.ic_series?.monthly_granularity_note, lang)}</div>
            {monthlyOption && <LazyChart option={monthlyOption} height={170} ariaLabel="monthly rank ic" />}
          </div>
        ))}
        {sec(t('alpha.sectionRolling'), <BarChart3 size={14} />, (
          <EmptyState className="!py-4" title={t('common.notAvailable')} hint={localizeKnown(s.rolling_ic?.reason, lang) || ''} />
        ))}
        {sec(t('alpha.sectionQuantile'), <BarChart3 size={14} />, (
          <div className="space-y-2">
            {quantileGroups.length > 1 && (
              <div className="flex items-center gap-1.5 flex-wrap text-[11.5px] text-muted">
                <span>{t('alpha.quantileToggle')}:</span>
                {quantileGroups.map((g) => (
                  <button key={g.key || g.n_groups} type="button" onClick={() => setQuantileKey(g.key)} className={`badge ${qSelected?.key === g.key ? 'badge-blue' : 'badge-neutral'} mono cursor-pointer`}>
                    {g.n_groups || g.groups?.length} {lang === 'zh' ? '组' : 'groups'}
                  </button>
                ))}
                <span className="ml-1">{t('alpha.quantileSelected')}: {qSelected?.n_groups || qSelected?.groups?.length || DASH}</span>
              </div>
            )}
            {quantileOption ? <LazyChart option={quantileOption} height={200} ariaLabel="quantile returns" /> : <EmptyState title={t('common.notAvailable')} hint={localizeKnown(s.quantile_returns?.note, lang) || ''} />}
            {qSelected?.groups?.length > 0 ? (
              <table className="table-dense w-full">
                <thead><tr><th>{t('alpha.groupCol')}</th><th className="text-right">{t('alpha.meanFwdReturnCol')}</th><th className="text-right">{t('alpha.winRate')}</th><th className="text-right">{t('alpha.turnoverCol')}</th></tr></thead>
                <tbody>{qSelected.groups.map((g: any, i: number) => (
                  <tr key={i}><td className="mono">{quantileLabel(g.group ?? g.label)}</td><td className={`num ${toneClass(g.mean_forward_return)}`}>{fmtPct(g.mean_forward_return)}</td><td className="num">{fmtPct(g.win_rate, 1, false)}</td><td className="num">{fmtNum(g.turnover, 2)}</td></tr>
                ))}</tbody>
              </table>
            ) : <div className="text-[11.5px] text-muted">{localizeKnown(s.quantile_returns?.note, lang)}</div>}
            <div className="text-[11px] text-muted">{localizeKnown(s.quantile_returns?.note, lang)}</div>
          </div>
        ))}
        {sec(t('alpha.sectionMono'), <Info size={14} />, (
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
            <KeyValue label={t('alpha.monotonicity')}>{fmtNum(s.monotonicity?.monotonicity, 2)}</KeyValue>
            <KeyValue label={t('alpha.signConsistency')}>{fmtNum(s.monotonicity?.yearly_sign_consistency, 2)}</KeyValue>
            <KeyValue label={t('alpha.spread')}>{fmtPct(s.monotonicity?.top_minus_bottom_5d)}</KeyValue>
          </div>
        ))}
        {sec(t('alpha.sectionStyle'), <Info size={14} />, (
          <div className="space-y-2">
            <div className="text-[11.5px] text-muted">{localizeKnown(s.style_exposure?.note, lang)}</div>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
              {Object.entries(s.style_exposure?.style_rank_corr || {}).map(([k, v]) => (
                <KeyValue key={k} label={k}><span className={`mono ${toneClass(v)}`}>{fmtNum(v, 3)}</span></KeyValue>
              ))}
            </div>
            <KeyValue label={t('alpha.industryR2')}>{fmtNum(s.style_exposure?.industry_rank_r2, 3)}</KeyValue>
          </div>
        ))}
        {sec(t('alpha.sectionCost'), <Info size={14} />, (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
            <KeyValue label={t('alpha.costBps')}>{fmtNum(s.cost_sensitivity?.estimated_roundtrip_cost_bps, 1)}</KeyValue>
            <KeyValue label={t('alpha.topDecileTurnover')}>{fmtNum(s.cost_sensitivity?.top_decile_turnover_weekly, 3)}</KeyValue>
            <KeyValue label={t('alpha.bottomDecileTurnover')}>{fmtNum(s.cost_sensitivity?.bottom_decile_turnover_weekly, 3)}</KeyValue>
            <KeyValue label={t('alpha.annualizedCostDrag')}>{fmtNum(s.cost_sensitivity?.annualized_cost_drag, 3)}</KeyValue>
            <div className="text-[11px] text-muted col-span-2 md:col-span-4">{localizeKnown(s.cost_sensitivity?.note, lang)}</div>
          </div>
        ))}
        {sec(t('alpha.sectionCorr'), <BarChart3 size={14} />, (
          <div className="space-y-2">
            {corrOption ? <LazyChart option={corrOption} height={210} ariaLabel="factor correlations" /> : <EmptyState title={t('common.noData')} />}
            <div className="text-[11px] text-muted">{localizeKnown(s.correlation?.note, lang)}</div>
            <div className="flex flex-wrap gap-1.5">{(s.correlation?.high_corr_pairs || []).slice(0, 8).map((p: any, i: number) => <Badge key={i} variant="neutral" className="mono">{JSON.stringify(p)}</Badge>)}</div>
          </div>
        ))}
        {sec(t('alpha.sectionIndep'), <Info size={14} />, (
          <div className="space-y-2">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
              <KeyValue label={t('alpha.incrementalIc')}>{fmtNum(s.independent_predictive?.incremental_ic_approx, 5)}</KeyValue>
              <KeyValue label={t('alpha.qValue')}>{fmtP(s.independent_predictive?.q_value_bh_5d)}</KeyValue>
              <KeyValue label={t('alpha.hacT')}>{fmtNum(s.independent_predictive?.hac_t, 2)}</KeyValue>
              <KeyValue label={t('alpha.sameFormulaGroup')}>{(s.independent_predictive?.same_formula_window_group || []).join(', ') || DASH}</KeyValue>
            </div>
            <div className="text-[11.5px] text-muted">{localizeKnown(s.independent_predictive?.note, lang)}</div>
          </div>
        ))}
        {sec(t('alpha.sectionForward'), <Info size={14} />, (
          <div className="space-y-2">
            <div className="flex items-center gap-2"><StatusBadge status={s.forward_validation?.status || 'NOT_VALIDATED'} /><span className="mono text-[11px] text-muted">{t('alpha.trueProspective')}: {s.forward_validation?.true_prospective_records ?? 0}</span></div>
            <div className="text-[12px] text-muted">{localizeKnown(s.forward_validation?.note, lang)}</div>
            <Button size="sm" onClick={() => navigate('/forward')}>{t('nav.forward')}</Button>
          </div>
        ))}
        {sec(t('alpha.sectionLimits'), <Info size={14} />, (
          <div className="space-y-2">
            <div className="flex flex-wrap gap-1">{localizeKnownList(s.limitations?.notes, lang).map((n: string, i: number) => <div key={i} className="text-[11.5px] text-muted w-full">• {n}</div>)}</div>
            {(s.limitations?.reasons || []).length > 0 && <KeyValue label={t('alpha.reasons')}>{typeof s.limitations.reasons[0] === 'string' ? localizeKnownList(s.limitations.reasons, lang).join('；') : JSON.stringify(s.limitations.reasons)}</KeyValue>}
            {(s.limitations?.barred_reasons || []).length > 0 && <InfoNote tone="danger">{t('alpha.barredReasons')}: {s.limitations.barred_reasons.join('；')}</InfoNote>}
            {s.limitations?.bias_checks && <div className="flex flex-wrap gap-1.5">{Object.entries(s.limitations.bias_checks).map(([k, v]) => <Badge key={k} variant={v === 'FAIL' ? 'danger' : v === 'WARNING' ? 'warn' : 'ok'} className="mono">{k}: {String(v)}</Badge>)}</div>}
          </div>
        ))}
        {sec(t('alpha.sectionLinked'), <Info size={14} />, (
          <div className="space-y-2 text-[12px]">
            <KeyValue label={t('alpha.linkedAlphas')}>
              {(s.linked?.alphas || []).length === 0 ? DASH : (s.linked.alphas || []).map((a: any) => <span key={a.alpha_id} className="badge badge-neutral mono mr-1">{a.alpha_id} · {a.status} · {a.primary_metric_status}</span>)}
            </KeyValue>
            <KeyValue label={t('alpha.linkedStudies')}>{(s.linked?.studies || []).length ? JSON.stringify(s.linked.studies) : DASH}</KeyValue>
            <KeyValue label={t('alpha.linkedExperiments')}>{(s.linked?.experiments || []).length ? JSON.stringify(s.linked.experiments) : DASH}</KeyValue>
            <KeyValue label={t('alpha.linkedPapers')}>{(s.linked?.papers || []).length ? (s.linked.papers || []).map((p: string) => <Link key={p} to={`/papers/${p}`} className="link mono mr-2">{p}</Link>) : DASH}</KeyValue>
          </div>
        ))}
      </div>
      <div className="mt-3.5">
        <Panel title={t('alpha.rawMetrics')}>
          <details>
            <summary className="cursor-pointer text-[12px] text-muted hover:text-ink">{t('alpha.rawMetrics')}</summary>
            <div className="mt-2"><JsonBlock value={data.metrics || {}} maxHeight={220} /></div>
          </details>
        </Panel>
      </div>
    </PageBody>
  );
}
