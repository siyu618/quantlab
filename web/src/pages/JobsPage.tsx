import {
  AlertTriangle, ArrowLeft, Ban, CheckCircle2, Clock3, FileText, ListChecks, Play, RefreshCw, RotateCcw, Terminal, Wrench,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { assistantFetch } from '../api/assistant';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, LoadingPanel, Panel, StatusBadge } from '../components/ui';
import { useI18n } from '../i18n';
import { fmtDateTime, fmtSeconds } from '../lib/format';
import { useAssistantOptional } from '../state/AssistantState';

function formatDagStage(key: string, value: any): string {
  if (value === null || value === undefined) return `${key}: —`;
  if (typeof value !== 'object') return `${key}: ${String(value)}`;
  if (Array.isArray(value)) return `${key}: ${value.length}`;
  const parts: string[] = [];
  if (typeof value.ok === 'boolean') parts.push(value.ok ? 'OK' : 'FAIL');
  if (typeof value.n_nodes === 'number') parts.push(`${value.n_nodes} nodes`);
  if (Array.isArray(value.referenced_operators)) parts.push(`${value.referenced_operators.length} ops`);
  if (Array.isArray(value.required_datasets)) parts.push(`${value.required_datasets.length} datasets`);
  if (value.dataset_status && typeof value.dataset_status === 'object' && value.dataset_status.datasets && typeof value.dataset_status.datasets === 'object') {
    parts.push(`${Object.keys(value.dataset_status.datasets).length} datasets`);
  }
  if (Array.isArray(value.order)) parts.push(`${value.order.length} steps`);
  if (typeof value.n_experiments === 'number') parts.push(`${value.n_experiments} exp`);
  if (typeof value.required_warmup_calendar_days === 'number') parts.push(`warmup ${value.required_warmup_calendar_days}d`);
  if (parts.length === 0) {
    const keys = Object.keys(value);
    parts.push(keys.length ? keys.slice(0, 3).join('/') : '—');
  }
  return `${key}: ${parts.join(' · ')}`;
}

const TERMINAL = ['SUCCEEDED', 'FAILED', 'CANCELLED', 'INTERRUPTED'];

function typeLabel(type: string, t: (k: string) => string): string {
  const key = `jobs.typeNames.${type}`;
  const label = t(key);
  return label === key ? type : label;
}

function stepLabel(step: string | null | undefined, t: (k: string) => string): string {
  const key = String(step || '');
  if (!key) return '—';
  const k = `jobs.stepNames.${key}`;
  const v = t(k);
  return v === k ? key : v;
}

function eventLabel(type: string | null | undefined, t: (k: string) => string): string {
  const key = String(type || '');
  const k = `jobs.eventNames.${key}`;
  const v = t(k);
  return v === k ? key : v;
}

function JobProgress({ job, t }: { job: any; t: (k: string) => string }) {
  const pct = Math.round((job.progress || 0) * 100);
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[11.5px]">
        <span className="text-muted">{stepLabel(job.current_step, t)}</span>
        <span className="mono">{pct}%</span>
      </div>
      <div className="h-1.5 rounded bg-surface2 overflow-hidden">
        <div className={`h-full transition-all ${job.status === 'FAILED' ? 'bg-danger' : job.status === 'SUCCEEDED' ? 'bg-ok' : job.status === 'WAITING_FOR_USER' ? 'bg-warn' : 'bg-brand'}`} style={{ width: pct > 0 ? `${Math.max(3, pct)}%` : '0%' }} />
      </div>
    </div>
  );
}

export default function JobsPage() {
  const t = useI18n().t;
  const { jobId: routeJobId } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const assistant = useAssistantOptional();
  const jobId = routeJobId || params.get('job_id') || null;
  const [list, setList] = useState<any | null>(null);
  const [detail, setDetail] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [typeFilter, setTypeFilter] = useState<string>('');
  const [q, setQ] = useState('');
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const timerRef = useRef<number | null>(null);

  const loadList = useCallback(async () => {
    try {
      const qs = new URLSearchParams();
      if (statusFilter) qs.set('status', statusFilter);
      if (typeFilter) qs.set('job_type', typeFilter);
      if (q.trim()) qs.set('q', q.trim());
      qs.set('limit', '100');
      const res = await assistantFetch(`/jobs?${qs.toString()}`);
      setList(res);
      setError(null);
    } catch (e: any) {
      setError(e?.message || t('common.error'));
    }
  }, [statusFilter, typeFilter, q, t]);

  const loadDetail = useCallback(async (id: string) => {
    try {
      const res = await assistantFetch(`/jobs/${encodeURIComponent(id)}`);
      setDetail(res.job);
      setError(null);
    } catch (e: any) {
      setError(e?.message || t('common.error'));
    }
  }, [t]);

  useEffect(() => {
    if (jobId) { loadDetail(jobId); } else { loadList(); }
  }, [jobId, loadList, loadDetail]);

  useEffect(() => {
    const active = jobId ? (detail && !TERMINAL.includes(detail.status)) : (list?.items || []).some((j: any) => !TERMINAL.includes(j.status) || j.status === 'WAITING_FOR_USER');
    if (!active) return;
    const tmr = window.setInterval(() => {
      if (jobId) loadDetail(jobId); else loadList();
    }, 1000);
    timerRef.current = tmr;
    return () => window.clearInterval(tmr);
  }, [jobId, detail?.status, list, loadDetail, loadList]);

  const act = async (id: string, action: 'cancel' | 'retry') => {
    setBusyAction(`${id}:${action}`);
    try {
      await assistantFetch(`/jobs/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: { reason: t('jobs.cancelReason') } });
      if (jobId) await loadDetail(jobId); else await loadList();
      assistant?.refreshJobsBadge();
      assistant?.refreshNotifications();
    } catch (e: any) {
      setError(e?.message || t('common.error'));
    } finally {
      setBusyAction(null);
    }
  };

  const columns: DataColumn<any>[] = useMemo(() => [
    { key: 'job_id', header: t('jobs.jobId'), accessor: (r) => <Link to={`/jobs/${r.job_id}`} className="mono link text-[11.5px]">{r.job_id}</Link> },
    { key: 'title', header: t('jobs.titleCol'), accessor: (r) => <div className="min-w-[140px]"><div className="font-medium truncate max-w-[260px]">{r.title}</div><div className="text-[10.5px] text-muted">{typeLabel(r.job_type, t)}</div></div> },
    { key: 'status', header: t('jobs.status'), accessor: (r) => <StatusBadge status={r.status} /> },
    { key: 'progress', header: t('jobs.progress'), accessor: (r) => <div className="w-[120px]"><JobProgress job={r} t={t} /></div> },
    { key: 'elapsed', header: t('jobs.elapsed'), align: 'right', accessor: (r) => <span className="mono text-[11.5px]">{r.elapsed_s != null ? fmtSeconds(r.elapsed_s) : '—'}</span> },
    { key: 'submitted', header: t('jobs.submitted'), accessor: (r) => <span className="mono text-[11px]">{fmtDateTime(r.submitted_at).slice(5, 16)}</span> },
    { key: 'actions', header: t('jobs.actions'), accessor: (r) => (
      <div className="flex gap-1" onClick={(e) => e.stopPropagation()}>
        {!TERMINAL.includes(r.status) && <Button size="sm" variant="danger" disabled={busyAction === `${r.job_id}:cancel`} onClick={() => act(r.job_id, 'cancel')}><Ban size={11} /> {t('jobs.cancel')}</Button>}
        {['FAILED', 'INTERRUPTED', 'CANCELLED'].includes(r.status) && <Button size="sm" disabled={busyAction === `${r.job_id}:retry`} onClick={() => act(r.job_id, 'retry')}><RotateCcw size={11} /> {t('jobs.retry')}</Button>}
      </div>
    ) },
  ], [t, busyAction]);

  if (jobId) {
    const job = detail;
    return (
      <PageBody>
        <PageHeader
          title={t('jobs.detailTitle')}
          subtitle={job ? `${job.job_id} · ${job.title}` : jobId}
          actions={(
            <div className="flex gap-1.5 flex-wrap">
              <Button size="sm" variant="ghost" onClick={() => navigate('/jobs')}><ArrowLeft size={13} /> {t('jobs.back')}</Button>
              {job && !TERMINAL.includes(job.status) && <Button size="sm" variant="danger" disabled={busyAction === `${job.job_id}:cancel`} onClick={() => act(job.job_id, 'cancel')}><Ban size={13} /> {t('jobs.cancel')}</Button>}
              {job && ['FAILED', 'INTERRUPTED', 'CANCELLED'].includes(job.status) && <Button size="sm" disabled={busyAction === `${job.job_id}:retry`} onClick={() => act(job.job_id, 'retry')}><RotateCcw size={13} /> {t('jobs.retry')}</Button>}
              <Button size="sm" variant="ghost" onClick={() => loadDetail(jobId)}><RefreshCw size={13} /> {t('jobs.refresh')}</Button>
            </div>
          )}
        />
        {error && <ErrorState error={new Error(error)} onRetry={() => loadDetail(jobId)} />}
        {!job && !error && <LoadingPanel rows={5} />}
        {job && (
          <div className="space-y-3">
            {job.status === 'WAITING_FOR_USER' && (
              <div className="rounded-md border border-warn/50 bg-warn/10 px-3 py-2.5 flex items-center gap-2" data-testid="job-waiting-banner">
                <AlertTriangle size={16} className="text-warn shrink-0" />
                <div className="flex-1 text-[12.5px]">
                  <div className="font-semibold text-warn">{t('jobs.waitingTitle')}</div>
                  <div className="text-muted">{job.error_message || job.current_step || ''}</div>
                </div>
                {job.session_id && <Button size="sm" variant="primary" onClick={() => navigate(`/assistant?session_id=${job.session_id}`)}><Play size={12} /> {t('jobs.backToChat')}</Button>}
              </div>
            )}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
              <Panel className="lg:col-span-2 min-w-0" title={<><ListChecks size={14} /> {t('jobs.detailTitle')}</>}>
                <div className="p-3 space-y-2.5">
                  <div className="flex items-center gap-2 flex-wrap">
                    <StatusBadge status={job.status} />
                    <Badge variant="blue">{typeLabel(job.job_type, t)}</Badge>
                    {job.synthetic_demo && <Badge variant="warn">DEMO</Badge>}
                    {job.error_code && <Badge variant="danger">{job.error_code}</Badge>}
                    {job.session_id && <Link className="link text-[11.5px]" to={`/assistant?session_id=${job.session_id}`}>{t('jobs.backToChat')}</Link>}
                  </div>
                  <JobProgress job={job} t={t} />
                  {job.error_message && (job.status === 'WAITING_FOR_USER'
                    ? <div className="text-[12px] text-warn rounded border border-warn/40 bg-warn/10 px-2 py-1.5">{job.error_message}</div>
                    : job.status === 'CANCELLED' ? null : <div className="text-[12px] text-danger rounded border border-danger/30 bg-danger/5 px-2 py-1.5">{job.error_message}</div>)}
                  <div className="grid grid-cols-2 md:grid-cols-3 gap-2 text-[11.5px]">
                    <div><div className="text-muted">{t('jobs.submitted')}</div><div className="mono">{fmtDateTime(job.submitted_at)}</div></div>
                    <div><div className="text-muted">{t('jobs.elapsed')}</div><div className="mono">{job.elapsed_s != null ? fmtSeconds(job.elapsed_s) : '—'}</div></div>
                    <div><div className="text-muted">{t('jobs.currentStep')}</div><div className="mono">{stepLabel(job.current_step, t)}</div></div>
                    <div><div className="text-muted">data_version</div><div className="mono">{job.data_version || '—'}</div></div>
                    <div><div className="text-muted">retry_count</div><div className="mono">{job.retry_count}/{job.max_retries}</div></div>
                    <div className="min-w-0"><div className="text-muted">{t('jobs.resources')}</div><div className="mono text-[10.5px] leading-4">{(job.resource_usage && Object.keys(job.resource_usage).length) ? Object.entries(job.resource_usage).map(([k, v]) => <span key={k} className="inline-block mr-2 whitespace-nowrap">{k}: {String(v)}</span>) : '—'}</div></div>
                  </div>
                  {job.report_link && <div><a className="btn btn-primary btn-sm" href={job.report_link} target="_blank" rel="noopener noreferrer"><FileText size={12} /> {t('jobs.openReport')}</a></div>}
                  <div className="text-[10.5px] text-muted">{t('jobs.modelNote')}</div>
                </div>
              </Panel>
              <Panel title={<><FileText size={14} /> {t('jobs.artifacts')}</>}>
                <div className="p-3 space-y-1.5 text-[11.5px]">
                  {(job.artifacts || []).length === 0 && <div className="text-muted">{t('common.noData')}</div>}
                  {(job.artifacts || []).map((art: any) => (
                    <div key={art.artifact_id} className="flex items-center gap-2 justify-between">
                      <div className="min-w-0">
                        <div className="font-medium truncate">{art.name}</div>
                        <div className="text-[10px] text-muted mono">{art.kind} · {art.size_bytes ?? '—'} B · {String(art.sha256 || '').slice(0, 12)}</div>
                      </div>
                      <a className="btn btn-sm btn-ghost !h-6 !px-1.5" href={`/api/v1/jobs/${job.job_id}/artifacts/${art.artifact_id}`} target="_blank" rel="noopener noreferrer">{t('common.open')}</a>
                    </div>
                  ))}
                </div>
              </Panel>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              <Panel title={<><Clock3 size={14} /> {t('jobs.timeline')}</>}>
                <div className="p-3 max-h-72 overflow-y-auto overflow-x-hidden space-y-1.5 text-[11.5px] min-w-0">
                  {(job.events || []).length === 0 && <div className="text-muted">{t('jobs.noEvents')}</div>}
                  {(job.events || []).map((ev: any) => (
                    <div key={ev.sequence} className="flex gap-2">
                      <span className="mono text-muted shrink-0">{String(ev.sequence).padStart(3, '0')}</span>
                      <span className="mono text-muted shrink-0">{fmtDateTime(ev.timestamp).slice(11, 19)}</span>
                      <Badge variant="neutral" title={ev.event_type}>{eventLabel(ev.event_type, t)}</Badge>
                      <span className="text-muted truncate">{ev.payload?.current_step ? stepLabel(ev.payload.current_step, t) : (ev.payload?.status || ev.payload?.warning || ev.payload?.error || '')}</span>
                    </div>
                  ))}
                </div>
              </Panel>
              <Panel title={<><Terminal size={14} /> {t('jobs.logs')}</>}>
                <div className="p-3 max-h-72 overflow-y-auto overflow-x-hidden space-y-0.5 text-[11px] mono break-all">
                  {(job.logs || []).length === 0 && <div className="text-muted font-sans">{t('jobs.noLogs')}</div>}
                  {(job.logs || []).map((l: any) => (
                    <div key={l.seq} className={l.level === 'ERROR' ? 'text-danger' : l.level === 'WARN' ? 'text-warn' : 'text-muted'}>
                      <span className="text-muted">{fmtDateTime(l.ts).slice(11, 19)}</span> [{l.level}] {l.message}
                    </div>
                  ))}
                </div>
              </Panel>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              <Panel title={<><Wrench size={14} /> {t('jobs.toolCalls')}</>}>
                <div className="p-3 max-h-64 overflow-y-auto space-y-1.5 text-[11.5px]">
                  {(job.tool_calls || []).length === 0 && <div className="text-muted">{t('common.noData')}</div>}
                  {(job.tool_calls || []).map((c: any) => (
                    <div key={c.tool_call_id} className="flex items-center gap-2">
                      <span className="mono">{c.tool_name}</span>
                      <StatusBadge status={c.status} />
                      <span className="text-muted truncate flex-1">{c.summary}</span>
                      <span className="mono text-muted">{c.duration_ms}ms</span>
                    </div>
                  ))}
                </div>
              </Panel>
              <Panel title={<><ListChecks size={14} /> {t('jobs.dag')}</>}>
                <div className="p-3 max-h-64 overflow-y-auto text-[11.5px]">
                  {(() => {
                    const dag = job.dag;
                    if (!dag) return <div className="text-muted">{t('jobs.noDag')}</div>;
                    const nodeList: any[] = Array.isArray(dag.nodes) ? dag.nodes : [];
                    const order: string[] = Array.isArray(dag.order) ? dag.order : (Array.isArray(dag.node_ids) ? dag.node_ids : nodeList.map((n: any) => (typeof n === 'string' ? n : n?.node_id)).filter(Boolean));
                    const nodeCount = Number(dag.n_nodes ?? order.length ?? nodeList.length);
                    if (!nodeCount && !order.length && !nodeList.length) return <div className="text-muted">{t('jobs.noDag')}</div>;
                    const catCounts: Record<string, number> = {};
                    for (const n of nodeList) {
                      const cat = String(n?.category || n?.stages || 'node');
                      catCounts[cat] = (catCounts[cat] || 0) + 1;
                    }
                    const stageList = dag.stages ? (Array.isArray(dag.stages) ? dag.stages.map((v: any, i: number) => formatDagStage(String(i), v)) : Object.entries(dag.stages).map(([k, v]) => formatDagStage(k, v))) : [];
                    return (
                      <div className="space-y-1.5">
                        <div className="text-[11px] text-muted break-all">plan_hash: <span className="mono">{dag.plan_hash || '—'}</span> · {t('jobs.nodesCount').replace('{n}', String(nodeCount))}{dag.data_version ? <> · data_version: <span className="mono">{dag.data_version}</span></> : null}</div>
                        {Object.keys(catCounts).length > 0 && (
                          <div className="flex flex-wrap gap-1 items-center">
                            <span className="text-[10.5px] text-muted">{t('jobs.stagesLabel')}:</span>
                            {Object.entries(catCounts).map(([k, v]) => <Badge key={k} variant="blue" className="font-mono">{k} × {v}</Badge>)}
                          </div>
                        )}
                        {stageList.length > 0 && <div className="text-[10.5px] text-muted break-all">{stageList.slice(0, 8).join(' · ')}</div>}
                        <div className="flex flex-wrap gap-1 max-h-28 overflow-y-auto">
                          {order.slice(0, 40).map((n: any) => <Badge key={String(n)} variant="neutral" className="font-mono !text-[10px]">{typeof n === 'string' ? n : (n?.node_id || JSON.stringify(n))}</Badge>)}
                        </div>
                        {dag.experiment_plan?.stats && <pre className="md-code text-[10.5px] mt-1 max-h-28 overflow-auto">{JSON.stringify(dag.experiment_plan.stats, null, 2)}</pre>}
                      </div>
                    );
                  })()}
                  <details className="mt-2">
                    <summary className="cursor-pointer text-[11px] text-muted">{t('jobs.config')}</summary>
                    <pre className="md-code text-[10.5px] mt-1 max-h-40 overflow-auto">{JSON.stringify({ plan: job.plan, params: { ...job.params, spec_yaml: job.params?.spec_yaml ? '<spec.yaml artifact>' : undefined } }, null, 2).slice(0, 4000)}</pre>
                  </details>
                </div>
              </Panel>
            </div>
          </div>
        )}
      </PageBody>
    );
  }

  const waiting = list?.waiting_for_user || [];
  const statuses = ['', 'QUEUED', 'RUNNING', 'WAITING_FOR_USER', 'SUCCEEDED', 'FAILED', 'CANCELLED', 'INTERRUPTED', 'BLOCKED'];
  return (
    <PageBody>
      <PageHeader
        title={t('jobs.title')}
        subtitle={t('jobs.subtitle')}
        actions={<Button size="sm" variant="ghost" onClick={() => loadList()}><RefreshCw size={13} /> {t('jobs.refresh')}</Button>}
      />
      {waiting.length > 0 && (
        <div className="rounded-md border border-warn/50 bg-warn/10 px-3 py-2 mb-3 flex items-center gap-2 flex-wrap" data-testid="jobs-waiting-banner">
          <AlertTriangle size={16} className="text-warn shrink-0" />
          <span className="text-[12.5px] font-medium text-warn">{t('jobs.waitingBanner').replace('{n}', String(waiting.length))}</span>
          <div className="flex gap-1.5 flex-wrap min-w-0 max-w-full">
            {waiting.slice(0, 5).map((j: any) => (
              <Link key={j.job_id} to={`/jobs/${j.job_id}`} className="btn btn-sm !h-auto min-h-6 max-w-full min-w-0 whitespace-normal break-all !justify-start py-0.5 text-left text-[11px] border-warn/40"><Play size={11} className="shrink-0" /> <span className="min-w-0 break-all">{j.title} · {j.job_id}</span></Link>
            ))}
          </div>
        </div>
      )}
      {error && <ErrorState error={new Error(error)} onRetry={() => loadList()} />}
      {!list && !error && <LoadingPanel rows={4} />}
      {list && (
        <div className="space-y-3">
          <div className="grid grid-cols-[repeat(auto-fit,minmax(108px,1fr))] gap-2">
            {['QUEUED', 'STARTING', 'RUNNING', 'WAITING_FOR_USER', 'WAITING_FOR_DATA', 'BLOCKED', 'SUCCEEDED', 'FAILED', 'CANCELLED', 'INTERRUPTED'].map((st) => (
              <button key={st} type="button" onClick={() => setStatusFilter(statusFilter === st ? '' : st)} className={`panel px-2.5 py-2 text-left hover:border-brand/40 ${statusFilter === st ? 'border-brand bg-brandweak/40' : ''}`} data-testid={`job-count-${st}`}>
                <div className="text-[10.5px] text-muted truncate">{t(`status.${st}`) === `status.${st}` ? st : t(`status.${st}`)}</div>
                <div className="mono text-[16px] font-semibold">{list.counts?.[st] || 0}</div>
              </button>
            ))}
          </div>
          <Panel
            title={<><ListChecks size={14} /> {t('jobs.listTitle')}</>}
            subtitle={`${t('jobs.listSubtitle')} · ${list.total}`}
            actions={(
              <div className="flex items-center gap-1.5 flex-wrap">
                <input className="input !h-7 !text-[11.5px] w-[160px]" placeholder={t('common.search')} value={q} onChange={(e) => setQ(e.target.value)} aria-label={t('common.search')} />
                <select className="select !h-7 !text-[11.5px]" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)} aria-label={t('jobs.filterType')}>
                  <option value="">{t('jobs.filterType')}</option>
                  {['AI_ANALYSIS', 'FACTOR_ANALYSIS', 'BACKTEST', 'RESEARCH', 'PAPER_REPLICATION', 'AUTONOMOUS_RESEARCH', 'REPORT_GENERATION'].map((jt) => <option key={jt} value={jt}>{typeLabel(jt, t)}</option>)}
                </select>
              </div>
            )}
            noPadding
          >
            {list.items.length === 0 ? (
              <EmptyState title={t('jobs.none')} hint={t('jobs.subtitle')} icon={<CheckCircle2 size={22} />} />
            ) : (
              <div>
                <div className="px-3 pt-1.5 text-[10px] text-muted md:hidden">{t('jobs.scrollHint')}</div>
                <div className="overflow-x-auto">
                  <DataTable columns={columns} rows={list.items} rowKey={(r: any) => r.job_id} onRowClick={(r: any) => navigate(`/jobs/${r.job_id}`)} empty={t('jobs.none')} />
                </div>
              </div>
            )}
          </Panel>
          <div className="text-[10.5px] text-muted">{t('jobs.modelNote')}</div>
        </div>
      )}
    </PageBody>
  );
}
