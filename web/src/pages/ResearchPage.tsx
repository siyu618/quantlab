import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertTriangle, BookMarked, FlaskConical, Search, Sigma } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, Drawer, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, Kpi, LoadingPanel, Panel, Pagination, Select, StatusBadge, Tabs } from '../components/ui';
import { useI18n, useT } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { DASH, fmtDate, fmtDateTime, fmtNum, fmtPct, fmtSignedMoney, shortRunId } from '../lib/format';
import { localizeKnown } from '../lib/localize';

const TABS = ['studies', 'hypotheses', 'gaps', 'memory', 'review', 'ledger'];

export default function ResearchPage() {
  const t = useT();
  const [params, update] = useUrlParams(['tab', 'id', 'q', 'status', 'origin', 'gap_type', 'kind', 'stage', 'verdict', 'source_type', 'refuted', 'offset']);
  const tab = TABS.includes(params.tab) ? params.tab : 'studies';
  const sumQ = useApiQuery<any>('research-summary', '/research');
  const k = sumQ.data?.kpis || {};
  const budget = (k.budget_usage || [])[0] || {};
  return (
    <PageBody>
      <PageHeader title={t('research.title')} subtitle={t('research.subtitle')} meta={<span>{t('common.readOnly')} · {t('common.nullHint')}</span>} />
      <section className="panel grid grid-cols-2 md:grid-cols-4 min-[1321px]:grid-cols-8 divide-x divide-y min-[1321px]:divide-y-0 divide-border mb-3.5">
        <Kpi label={t('research.completedStudies')} value={<span className="text-left">{k.completed_studies ?? DASH}<span className="text-[14px] text-muted font-normal"> / {k.total_studies ?? DASH}</span></span>} />
        <Kpi label={t('research.discoveredGaps')} value={<span className="text-left">{k.discovered_gaps ?? DASH}</span>} sub={`${t('status.OPEN')}: ${k.open_gaps ?? DASH}`} />
        <Kpi label={t('research.hypothesesProposed')} value={<span className="text-left">{k.hypotheses_proposed ?? DASH}</span>} sub={`${t('status.DRAFT')}: ${k.hypotheses_draft ?? DASH}`} />
        <Kpi label={t('research.passed')} value={<span className="text-left text-ok">{k.hypotheses_passed ?? DASH}</span>} sub={t('research.passedSub')} />
        <Kpi label={t('research.refuted')} value={<span className="text-left text-danger">{k.hypotheses_refuted ?? DASH}</span>} sub={t('research.refutedSub')} />
        <Kpi label={t('research.insufficient')} value={<span className="text-left text-warn">{k.insufficient_evidence ?? DASH}</span>} sub={t('research.insufficientSub')} />
        <Kpi label={t('research.pendingForward')} value={<span className="text-left">{k.pending_forward_validation ?? DASH}</span>} sub={t('research.pendingForwardSub', { n: k.pending_forward_validation_detail?.true_forward_validated_alphas ?? 0 })} />
        <Kpi label={t('research.budgetUsage')} value={<span className="text-left">{budget.used_experiments ?? DASH}<span className="text-[14px] text-muted font-normal"> / {budget.max_experiments ?? DASH}</span></span>} sub={`H ${budget.used_hypotheses ?? DASH}/${budget.max_hypotheses ?? DASH} · C ${budget.used_configs ?? DASH}/${budget.max_configs ?? DASH}`} />
      </section>
      <Tabs className="mb-3.5" value={tab} onChange={(v) => update({ tab: v === 'studies' ? null : v, id: null, offset: null })} items={TABS.map((x) => ({ key: x, label: t(`research.tabs.${x}`) }))} />
      {tab === 'studies' && <StudiesTab filters={params} update={update} />}
      {tab === 'hypotheses' && <HypothesesTab filters={params} update={update} refutedList={sumQ.data?.refuted_hypotheses || []} />}
      {tab === 'gaps' && <GapsTab filters={params} update={update} />}
      {tab === 'memory' && <MemoryTab filters={params} update={update} />}
      {tab === 'review' && <ReviewTab filters={params} update={update} />}
      {tab === 'ledger' && <LedgerTab />}
    </PageBody>
  );
}

function StudiesTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const navigate = useNavigate();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('research-studies', '/research/studies', { q: qDeb || undefined, status: filters.status || undefined, origin: filters.origin || undefined, limit: 30, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`study-${filters.id}`, `/research/studies/${filters.id}`, undefined, { enabled: !!filters.id });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'study_id', header: t('research.studyId'), width: 150, cell: (r) => <span className="mono link block truncate max-w-[146px]" title={r.study_id}>{r.study_id}</span>, accessor: (r) => r.study_id },
    { key: 'title', header: t('research.titleCol'), width: 270, cell: (r) => <span className="truncate block max-w-[266px]" title={r.title}>{r.title}</span>, accessor: (r) => r.title },
    { key: 'origin', header: t('research.origin'), width: 88, cell: (r) => <Badge variant="neutral" className="mono text-[10.5px]">{r.origin}</Badge>, accessor: (r) => r.origin },
    { key: 'status', header: t('common.status'), width: 84, cell: (r) => <StatusBadge status={r.status} />, accessor: (r) => r.status },
    { key: 'acceptance', header: t('research.acceptance'), width: 80, cell: (r) => r.acceptance_status ? <StatusBadge status={r.acceptance_status} /> : <span className="text-muted">{DASH}</span>, accessor: (r) => r.acceptance_status },
    { key: 'quality_gate_status', header: t('research.qualityGate'), width: 80, cell: (r) => r.quality_gate_status ? <StatusBadge status={r.quality_gate_status} /> : <span className="text-muted">{DASH}</span>, accessor: (r) => r.quality_gate_status },
    { key: 'latest_run', header: t('research.latestRun'), width: 84, cell: (r) => r.latest_run ? <StatusBadge status={r.latest_run.status} /> : <span className="text-muted">{DASH}</span>, accessor: (r) => r.latest_run?.status },
    { key: 'n_runs', header: t('research.runs'), align: 'right', width: 48, cell: (r) => <span className="num">{r.n_runs ?? DASH}</span>, accessor: (r) => r.n_runs },
    { key: 'updated_at', header: t('research.updated'), width: 108, cell: (r) => <span className="mono text-[11px] whitespace-nowrap" title={fmtDateTime(r.updated_at)}>{fmtDateTime(r.updated_at).slice(5, 16)}</span>, accessor: (r) => r.updated_at },
  ], [t]);
  const st = detailQ.data?.study;
  const lr = detailQ.data?.latest_results;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[220px]" placeholder={t('research.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={filters.status || ''} onChange={(e) => update({ status: e.target.value || null, offset: null })}>
            <option value="">{t('research.allStatuses')}</option>
            {Object.keys(data?.facets?.statuses || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.statuses[s]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.origin || ''} onChange={(e) => update({ origin: e.target.value || null, offset: null })}>
            <option value="">{t('research.origin')}: {t('common.all')}</option>
            {Object.keys(data?.facets?.origins || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.origins[s]})</option>)}
          </Select>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable fixed columns={cols} rows={data?.items || []} rowKey={(r) => r.study_id} onRowClick={(r) => update({ id: r.study_id })} loading={isLoading} maxHeight={580} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <Drawer open={!!filters.id} onClose={() => update({ id: null })} title={`${t('research.studyDetail')} · ${filters.id || ''}`} subtitle={st?.title} width={680}>
        {detailQ.isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
        {detailQ.error && <ErrorState error={detailQ.error} onRetry={() => detailQ.refetch()} />}
        {st && (
          <div className="space-y-3.5">
            <div className="flex items-center gap-2 flex-wrap"><StatusBadge status={st.status} /><Badge variant="neutral" className="mono">{st.origin}</Badge><Badge variant="neutral">{st.research_stage}</Badge>{st.acceptance_status && <StatusBadge status={st.acceptance_status} />}</div>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
              <KeyValue label={t('research.studyId')} mono>{st.study_id}</KeyValue>
              <KeyValue label={t('research.version')} mono>v{st.version} ({st.versions_count})</KeyValue>
              <KeyValue label={t('research.dataVersion')} mono>{st.data_version || DASH}</KeyValue>
              <KeyValue label="Spec hash" mono>{st.spec_hash || DASH}</KeyValue>
              <KeyValue label="Plan hash" mono>{st.plan_hash || DASH}</KeyValue>
              <KeyValue label="Updated" mono>{fmtDateTime(st.updated_at)}</KeyValue>
              <KeyValue label="Created" mono>{fmtDateTime(st.created_at)}</KeyValue>
              <KeyValue label="Latest run">{st.latest_run?.status || DASH} · {st.latest_run?.run_id || DASH}</KeyValue>
              <KeyValue label="Elapsed">{st.latest_run?.elapsed_seconds != null ? `${fmtNum(st.latest_run.elapsed_seconds, 2)}s` : DASH}</KeyValue>
              {st.linked_hypothesis && <KeyValue label="Hypothesis"><button className="link mono" onClick={() => navigate(`/research?tab=hypotheses&id=${st.linked_hypothesis}`)}>{st.linked_hypothesis}</button></KeyValue>}
              {st.linked_alpha && <KeyValue label="Alpha" mono>{st.linked_alpha}</KeyValue>}
              {(st.linked_papers || []).length > 0 && <KeyValue label="Papers">{(st.linked_papers || []).map((p: string) => <Link key={p} to={`/papers/${p}`} className="link mono mr-2">{p}</Link>)}</KeyValue>}
            </div>
            {st.review_verdict && <InfoNote>Review verdict: {st.review_verdict}</InfoNote>}
            {lr && (
              <div>
                <div className="section-label mb-1.5">{t('research.results')}</div>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 mb-2">
                  <KeyValue label="Acceptance">{lr.acceptance_status || DASH}</KeyValue>
                  <KeyValue label="Metric passed / failed">{`${lr.n_metric_passed ?? DASH} / ${lr.n_metric_failed ?? DASH}`}</KeyValue>
                  <KeyValue label="Rejection triggered">{lr.n_rejection_triggered ?? DASH}</KeyValue>
                  <KeyValue label="Quality gate">{lr.quality_gate?.overall_status || DASH}</KeyValue>
                </div>
                <table className="table-dense w-full">
                  <thead><tr><th>Experiment</th><th className="text-right">Cum. return</th><th className="text-right">Sharpe</th><th className="text-right">Max DD</th><th className="text-right">Turnover</th></tr></thead>
                  <tbody>{(lr.experiments || []).map((e: any, i: number) => (
                    <tr key={i}><td>{e.name}</td><td className="num">{fmtPct(e.cumulative_return)}</td><td className="num">{fmtNum(e.sharpe, 2)}</td><td className="num">{fmtPct(e.max_drawdown)}</td><td className="num">{fmtNum(e.turnover, 1)}</td></tr>
                  ))}</tbody>
                </table>
                {(lr.acceptance_evaluations || []).length > 0 && <div className="mt-2"><div className="section-label mb-1">{t('research.acceptanceEval')}</div><JsonBlock value={lr.acceptance_evaluations} maxHeight={160} /></div>}
              </div>
            )}
            {detailQ.data?.spec && Object.keys(detailQ.data.spec).length > 0 && <div><div className="section-label mb-1">{t('research.spec')}</div><JsonBlock value={detailQ.data.spec} maxHeight={220} /></div>}
            {(detailQ.data?.relations || []).length > 0 && (
              <div><div className="section-label mb-1.5">{t('research.relations')}</div>
                {detailQ.data.relations.map((r: any, i: number) => (
                  <div key={i} className="flex items-center gap-2 text-[12px] py-1 border-b border-border/60 last:border-0"><Badge variant="neutral" className="mono">{r.type}</Badge><span className="text-muted">{r.target_type}</span><span className="mono">{r.target_id}</span></div>
                ))}
              </div>
            )}
            {(detailQ.data?.runs || []).length > 0 && (
              <div><div className="section-label mb-1.5">{t('research.runs')} ({detailQ.data.runs.length})</div>
                <table className="table-dense w-full"><thead><tr><th>Run</th><th>Status</th><th>Started</th><th className="text-right">Elapsed</th></tr></thead>
                  <tbody>{detailQ.data.runs.map((r: any) => <tr key={r.run_id}><td className="mono text-[11px]">{r.run_id}</td><td><StatusBadge status={r.status} /></td><td className="mono text-[11px]">{fmtDateTime(r.started_at)}</td><td className="num">{fmtNum(r.elapsed_seconds, 2)}s</td></tr>)}</tbody></table>
              </div>
            )}
            {detailQ.data?.review && <div><div className="section-label mb-1.5">V1 Review</div><div className="flex items-center gap-2 mb-1"><StatusBadge status={detailQ.data.review.verdict} /><span className="text-[11.5px] text-muted">{detailQ.data.review.reviewer_role}</span></div><JsonBlock value={detailQ.data.review.payload} maxHeight={200} /></div>}
          </div>
        )}
      </Drawer>
    </div>
  );
}

function HypothesesTab({ filters, update, refutedList }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void; refutedList: any[] }) {
  const t = useT();
  const navigate = useNavigate();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('research-hypotheses', '/research/hypotheses', { q: qDeb || undefined, status: filters.status || undefined, refuted: filters.refuted === '1' ? 'true' : undefined, limit: 30, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`hypothesis-${filters.id}`, `/research/hypotheses/${filters.id}`, undefined, { enabled: !!filters.id });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'hypothesis_id', header: t('research.hypothesisId'), cell: (r) => <span className="mono link">{r.hypothesis_id}</span>, accessor: (r) => r.hypothesis_id },
    { key: 'title', header: t('research.titleCol'), cell: (r) => <span className={r.is_refuted ? 'text-danger font-medium' : ''}>{r.title}</span>, accessor: (r) => r.title },
    { key: 'status', header: t('common.status'), cell: (r) => <StatusBadge status={r.status} />, accessor: (r) => r.status },
    { key: 'expected_direction', header: t('research.expectedDirection'), cell: (r) => <span className="mono text-[11px]">{r.expected_direction || DASH}</span>, accessor: (r) => r.expected_direction },
    { key: 'factors', header: t('research.factorDefinitions'), cell: (r) => <span className="mono text-[11px] text-muted">{(r.linked?.factors || []).join(', ') || DASH}</span>, accessor: (r) => (r.linked?.factors || []).join(',') },
    { key: 'linked_study', header: t('research.sourceStudies'), cell: (r) => <span className="mono text-[11px] text-muted">{r.linked?.study_id || DASH}</span>, accessor: (r) => r.linked?.study_id },
    { key: 'updated_at', header: t('research.updated'), cell: (r) => <span className="mono text-[11px]">{fmtDateTime(r.updated_at)}</span>, accessor: (r) => r.updated_at },
  ], [t]);
  const h = detailQ.data?.hypothesis;
  return (
    <div className="space-y-3">
      {refutedList.length > 0 && (
        <Panel title={<><AlertTriangle size={14} className="text-danger" /> {t('research.refutedTitle')} ({refutedList.length})</>} className="border-danger/30">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {refutedList.map((r: any) => (
              <button key={r.hypothesis_id} type="button" onClick={() => update({ id: r.hypothesis_id, status: null, refuted: null })} className="text-left border border-danger/25 bg-danger/5 rounded px-2.5 py-2 hover:bg-danger/10">
                <div className="flex items-center gap-2"><Badge variant="danger">REJECTED · {t('status.REJECTED')}</Badge><span className="mono text-[10.5px] text-muted">{r.hypothesis_id}</span></div>
                <div className="text-[12.5px] font-medium mt-0.5">{r.title}</div>
                <div className="text-[10.5px] text-muted mt-0.5">{fmtDateTime(r.updated_at)} · {r.linked?.study_id}</div>
              </button>
            ))}
          </div>
        </Panel>
      )}
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[220px]" placeholder={t('research.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={filters.status || ''} onChange={(e) => update({ status: e.target.value || null, offset: null })}>
            <option value="">{t('research.allStatuses')}</option>
            {['DRAFT', 'SUPPORTED', 'REJECTED', 'INCONCLUSIVE'].map((s) => <option key={s} value={s}>{t(`status.${s}`)} ({s})</option>)}
          </Select>
          <label className="inline-flex items-center gap-1.5 text-[12px] text-muted cursor-pointer"><input type="checkbox" checked={filters.refuted === '1'} onChange={(e) => update({ refuted: e.target.checked ? '1' : null, offset: null })} /> {t('research.refutedOnly')}</label>
          <span className="ml-auto text-[11px] text-muted">SUPPORTED {data?.summary?.supported_count ?? DASH} · REJECTED {data?.summary?.refuted_count ?? DASH} · INCONCLUSIVE {data?.summary?.inconclusive_count ?? DASH} · DRAFT {data?.summary?.draft_count ?? DASH}</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.hypothesis_id} onRowClick={(r) => update({ id: r.hypothesis_id })} loading={isLoading} maxHeight={540} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <Drawer open={!!filters.id} onClose={() => update({ id: null })} title={`${t('research.hypothesisId')} · ${filters.id || ''}`} subtitle={h?.title} width={700}>
        {detailQ.isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
        {detailQ.error && <ErrorState error={detailQ.error} onRetry={() => detailQ.refetch()} />}
        {h && (
          <div className="space-y-3.5">
            <div className="flex items-center gap-2 flex-wrap"><StatusBadge status={h.status} />{h.is_refuted && <Badge variant="danger">{t('research.refutedTitle')}</Badge>}<Badge variant="neutral" className="mono">v{h.version}</Badge><span className="text-[11px] text-muted">{h.source}</span></div>
            {h.is_refuted && <InfoNote tone="danger">{h.title} — {t('status.REJECTED')}</InfoNote>}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              <KeyValue label={t('research.hypothesis')} className="md:col-span-2">{h.hypothesis || DASH}</KeyValue>
              <KeyValue label={t('research.economicRationale')} className="md:col-span-2">{h.economic_rationale || DASH}</KeyValue>
              <KeyValue label={t('research.expectedDirection')}>{h.expected_direction || DASH}</KeyValue>
              <KeyValue label={t('research.parentHypothesis')} mono>{h.parent_hypothesis || DASH}</KeyValue>
              <KeyValue label={t('research.updated')} mono>{fmtDateTime(h.updated_at)}</KeyValue>
              <KeyValue label="Recorded" mono>{fmtDateTime(h.recorded_at)}</KeyValue>
              <KeyValue label="Linked study"><button className="link mono" onClick={() => navigate(`/research?tab=studies&id=${h.linked.study_id}`)}>{h.linked.study_id}</button></KeyValue>
              <KeyValue label="Linked alpha" mono>{h.linked.alpha_id || DASH}</KeyValue>
            </div>
            <div><div className="section-label mb-1">{t('research.alternativeExpl')}</div><JsonBlock value={h.alternative_explanations || []} maxHeight={120} /></div>
            <div><div className="section-label mb-1">{t('research.acceptanceCriteria')}</div><JsonBlock value={h.acceptance_criteria || []} maxHeight={160} /></div>
            <div><div className="section-label mb-1">{t('research.factorDefinitions')}</div><JsonBlock value={h.factor_definitions || []} maxHeight={160} /></div>
            <div className="grid grid-cols-2 gap-2.5">
              <KeyValue label={t('research.experimentBudget')} mono>{JSON.stringify(h.experiment_budget || {})}</KeyValue>
              <KeyValue label="Compute budget" mono>{JSON.stringify(h.compute_budget || {})}</KeyValue>
            </div>
            <div>
              <div className="section-label mb-1.5">{t('research.relations')}</div>
              {(h.relations || []).map((r: any, i: number) => (
                <div key={i} className="flex items-center gap-2 text-[12px] py-1 border-b border-border/60 last:border-0 flex-wrap">
                  <Badge variant={r.type === 'CONTRADICTS' ? 'danger' : r.type === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono">{r.type}</Badge>
                  <span className="text-muted">{r.direction}</span>
                  <span className="text-muted">{r.target_type}</span>
                  {r.target_type === 'study' && r.target_id ? <button className="link mono" onClick={() => navigate(`/research?tab=studies&id=${r.target_id}`)}>{r.target_id}</button> : <span className="mono">{r.target_id}</span>}
                  {r.target_type === 'factor' && r.target_id ? <Link className="link mono" to={`/alpha-library/factors/${r.target_id}`}>{r.target_id}</Link> : null}
                  <span className="text-muted text-[11px]">{r.note}</span>
                </div>
              ))}
            </div>
            {(h.critic_reviews || []).length > 0 && <div><div className="section-label mb-1.5">{t('research.criticReviews')} ({h.critic_reviews.length})</div>{h.critic_reviews.map((c: any) => <div key={c.review_id} className="panel p-2 mb-1.5"><div className="flex items-center gap-2"><StatusBadge status={c.verdict} /><Badge variant="neutral">{c.stage}</Badge><span className="text-[11px] text-muted">{c.reviewer} · {fmtDateTime(c.created_at)}</span></div>{c.payload?.summary && <div className="text-[11.5px] text-muted mt-1">{c.payload.summary}</div>}<JsonBlock value={c.payload} maxHeight={140} /></div>)}</div>}
            {(h.events || []).length > 0 && <div><div className="section-label mb-1.5">{t('research.events')} ({h.events.length})</div>{h.events.map((e: any, i: number) => <div key={i} className="flex gap-2 text-[11.5px] py-0.5"><span className="mono text-muted">{fmtDateTime(e.ts)}</span><span className="mono">{e.event}</span></div>)}</div>}
          </div>
        )}
      </Drawer>
    </div>
  );
}

function GapsTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('research-gaps', '/research/gaps', { q: qDeb || undefined, gap_type: filters.gap_type || undefined, status: filters.status || undefined, limit: 30, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`gap-${filters.id}`, `/research/gaps/${filters.id}`, undefined, { enabled: !!filters.id });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'gap_id', header: t('research.gapId'), cell: (r) => <span className="mono link">{r.gap_id}</span>, accessor: (r) => r.gap_id },
    { key: 'title', header: t('research.titleCol'), cell: (r) => <span className="truncate max-w-[320px] inline-block align-bottom" title={r.title}>{r.title}</span>, accessor: (r) => r.title },
    { key: 'gap_type', header: t('research.gapType'), cell: (r) => <Badge variant="neutral" className="mono text-[10.5px]">{r.gap_type}</Badge>, accessor: (r) => r.gap_type },
    { key: 'status', header: t('common.status'), cell: (r) => <StatusBadge status={r.status} />, accessor: (r) => r.status },
    { key: 'priority_score', header: t('research.priority'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.priority_score, 3)}</span>, accessor: (r) => r.priority_score },
    { key: 'confidence', header: t('research.confidence'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.confidence, 2)}</span>, accessor: (r) => r.confidence },
    { key: 'estimated_cost', header: t('research.estimatedCost'), cell: (r) => <span className="text-muted">{r.estimated_cost || DASH}</span>, accessor: (r) => r.estimated_cost },
    { key: 'affected_factors', header: t('research.affectedFactors'), cell: (r) => <span className="mono text-[11px] text-muted">{(r.affected_factors || []).join(', ') || DASH}</span>, accessor: (r) => (r.affected_factors || []).join(',') },
    { key: 'source_papers', header: t('research.sourcePapers'), cell: (r) => <span className="mono text-[11px] text-muted">{(r.source_paper_ids || []).join(', ') || DASH}</span>, accessor: (r) => (r.source_paper_ids || []).join(',') },
  ], [t]);
  const g = detailQ.data?.gap;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[220px]" placeholder={t('research.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={filters.gap_type || ''} onChange={(e) => update({ gap_type: e.target.value || null, offset: null })}>
            <option value="">{t('research.allTypes')}</option>
            {Object.keys(data?.facets?.gap_types || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.gap_types[s]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.status || ''} onChange={(e) => update({ status: e.target.value || null, offset: null })}>
            <option value="">{t('research.allStatuses')}</option>
            {Object.keys(data?.facets?.statuses || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.statuses[s]})</option>)}
          </Select>
          <span className="ml-auto text-[11px] text-muted">{t('research.discoveredGaps')}: {data?.summary?.n_gaps ?? DASH} · {t('status.OPEN')}: {data?.summary?.open ?? DASH}</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.gap_id} onRowClick={(r) => update({ id: r.gap_id })} loading={isLoading} maxHeight={580} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <Drawer open={!!filters.id} onClose={() => update({ id: null })} title={`${t('research.gapId')} · ${filters.id || ''}`} subtitle={g?.title} width={640}>
        {detailQ.isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
        {g && (
          <div className="space-y-3">
            <div className="flex items-center gap-2 flex-wrap"><Badge variant="neutral" className="mono">{g.gap_type}</Badge><StatusBadge status={g.status} /></div>
            <div className="text-[13px] font-medium">{g.title}</div>
            <div className="text-[12px] text-muted leading-5">{g.description}</div>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
              <KeyValue label={t('research.priority')}>{fmtNum(g.priority_score, 3)}</KeyValue>
              <KeyValue label={t('research.confidence')}>{fmtNum(g.confidence, 2)}</KeyValue>
              <KeyValue label={t('research.estimatedCost')}>{g.estimated_cost || DASH}</KeyValue>
              <KeyValue label="Signature" mono className="col-span-2 md:col-span-3">{g.signature}</KeyValue>
              <KeyValue label={t('research.affectedFactors')} className="col-span-2 md:col-span-3">{(g.affected_factors || []).join(', ') || DASH}</KeyValue>
              <KeyValue label={t('research.requiredData')} className="col-span-2 md:col-span-3">{(g.required_data || []).join(', ') || DASH}</KeyValue>
              <KeyValue label={t('research.sourcePapers')}>{ (g.source_paper_ids || []).length ? (g.source_paper_ids || []).map((p: string) => <Link key={p} className="link mono mr-2" to={`/papers/${p}`}>{p}</Link>) : DASH}</KeyValue>
              <KeyValue label={t('research.sourceStudies')}>{(g.source_research_ids || []).join(', ') || DASH}</KeyValue>
              <KeyValue label={t('research.resolution')}>{g.resolution || DASH}</KeyValue>
            </div>
            <div><div className="section-label mb-1">{t('research.possibleExpl')}</div><JsonBlock value={g.possible_explanations || []} maxHeight={160} /></div>
            <div><div className="section-label mb-1">Evidence refs</div><JsonBlock value={g.evidence_refs || []} maxHeight={180} /></div>
            <div><div className="section-label mb-1">Priority components</div><JsonBlock value={g.priority_components || {}} maxHeight={140} /></div>
          </div>
        )}
      </Drawer>
    </div>
  );
}

function MemoryTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('research-memory', '/research/memory', { q: qDeb || undefined, kind: filters.kind || undefined, stage: filters.stage || undefined, limit: 20, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`memory-${filters.id}`, `/research/memory/${filters.id}`, undefined, { enabled: !!filters.id });
  const m = detailQ.data?.memory;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[320px]" placeholder={t('research.memorySearch')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={filters.kind || ''} onChange={(e) => update({ kind: e.target.value || null, offset: null })}>
            <option value="">{t('research.kind')}: {t('common.all')}</option>
            {Object.keys(data?.facets?.kinds || {}).map((k) => <option key={k} value={k}>{k} ({data.facets.kinds[k]})</option>)}
          </Select>
          <span className="ml-auto text-[11px] text-muted">{t('research.memId')}: {data?.summary?.n_memories ?? DASH}</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <div className="divide-y divide-border">
            {(data?.items || []).map((item: any) => (
              <button key={item.id} type="button" onClick={() => update({ id: String(item.id) })} className="w-full text-left px-3.5 py-2.5 hover:bg-surface2">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="mono text-[10.5px] text-muted">#{item.id}</span>
                  <Badge variant="neutral" className="mono">{item.kind}</Badge>
                  <span className="text-[12.5px] font-medium">{item.title}</span>
                  <Badge variant="neutral" className="ml-auto">confidence: {item.confidence || DASH}</Badge>
                </div>
                <div className="text-[11.5px] text-muted mt-0.5 line-clamp-2">{item.conclusion || item.failure_reasons || item.question}</div>
                <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                  {(item.factors || []).map((f: string) => <span key={f} className="badge badge-neutral mono">{f}</span>)}
                  {(item.relations || []).map((r: any, i: number) => <Badge key={i} variant={r.relation === 'CONTRADICTS' ? 'danger' : r.relation === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono">{r.relation}</Badge>)}
                  {item.source_key && <span className="mono text-[10px] text-muted">{item.source_key}</span>}
                </div>
              </button>
            ))}
          </div>
        )}
        <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
      </Panel>
      <Drawer open={!!filters.id} onClose={() => update({ id: null })} title={`${t('research.memory')} · #${filters.id || ''}`} subtitle={m?.title} width={680}>
        {detailQ.isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
        {m && (
          <div className="space-y-3">
            <div className="flex items-center gap-2 flex-wrap"><Badge variant="neutral">{m.kind}</Badge><Badge variant="neutral">{m.stage}</Badge><span className="text-[11px] text-muted">confidence: {m.confidence}</span><span className="mono text-[10.5px] text-muted">{m.source_key}</span></div>
            <div className="text-[13px] font-medium">{m.title}</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              <KeyValue label={t('research.question')} className="md:col-span-2">{m.question || DASH}</KeyValue>
              <KeyValue label={t('research.hypothesis')} className="md:col-span-2">{m.hypothesis || DASH}</KeyValue>
              <KeyValue label={t('research.economicRationale')} className="md:col-span-2">{m.economic_rationale || DASH}</KeyValue>
              <KeyValue label={t('research.conclusion')} className="md:col-span-2">{m.conclusion || DASH}</KeyValue>
              <KeyValue label={t('research.failureReasons')} className="md:col-span-2">{m.failure_reasons || DASH}</KeyValue>
              <KeyValue label={t('research.dataBiases')}>{m.data_biases || DASH}</KeyValue>
              <KeyValue label={t('research.knownDefects')}>{m.known_defects || DASH}</KeyValue>
              <KeyValue label={t('research.suitableRegimes')}>{m.suitable_regimes || DASH}</KeyValue>
              <KeyValue label={t('research.unsuitableRegimes')}>{m.unsuitable_regimes || DASH}</KeyValue>
              <KeyValue label={t('research.futureSuggestions')} className="md:col-span-2">{m.future_suggestions || DASH}</KeyValue>
              <KeyValue label={t('research.updated')} mono>{fmtDateTime(m.updated_at)}</KeyValue>
              <KeyValue label="Data used">{m.data_used || DASH}</KeyValue>
            </div>
            <div><div className="section-label mb-1">{t('research.strategyParams')}</div><JsonBlock value={m.strategy_params || {}} maxHeight={120} /></div>
            <div><div className="section-label mb-1">{t('research.results')}</div><JsonBlock value={m.results || {}} maxHeight={180} /></div>
            <div><div className="section-label mb-1">{t('research.relationsM')}</div>{(m.relations || []).length === 0 ? <div className="text-[12px] text-muted">{DASH}</div> : m.relations.map((r: any, i: number) => (
              <div key={i} className="flex items-center gap-2 text-[12px] py-1 border-b border-border/60 last:border-0">
                <Badge variant={r.relation === 'CONTRADICTS' ? 'danger' : r.relation === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono">{r.relation}</Badge>
                <span className="text-muted">{r.direction}</span>
                <button className="link" onClick={() => update({ id: String(r.other_id) })}>#{r.other_id} {r.other_title}</button>
                <span className="text-muted text-[11px]">{r.note}</span>
              </div>
            ))}</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              <KeyValue label={t('research.linkedExperiments')} mono>{(m.linked_experiments || []).join(', ') || DASH}</KeyValue>
              <KeyValue label={t('research.evidenceSources')} mono>{(m.evidence_sources || []).join(', ') || DASH}</KeyValue>
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}

function ReviewTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('research-reviews', '/research/reviews', { q: qDeb || undefined, stage: filters.stage || undefined, verdict: filters.verdict || undefined, source_type: filters.source_type || undefined, limit: 30, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`review-${filters.id}`, `/research/reviews/${filters.id}`, undefined, { enabled: !!filters.id });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'review_id', header: t('research.reviewId'), cell: (r) => <span className="mono link">{r.review_id}</span>, accessor: (r) => r.review_id },
    { key: 'source_type', header: t('research.origin'), cell: (r) => <Badge variant="neutral" className="mono text-[10.5px]">{r.source_type}</Badge>, accessor: (r) => r.source_type },
    { key: 'stage', header: t('research.stage'), cell: (r) => <span className="mono">{r.stage}</span>, accessor: (r) => r.stage },
    { key: 'target_id', header: t('research.target'), cell: (r) => <span className="mono text-[11px]">{r.target_id}</span>, accessor: (r) => r.target_id },
    { key: 'reviewer', header: t('research.reviewer'), accessor: (r) => r.reviewer },
    { key: 'verdict', header: t('research.verdict'), cell: (r) => <StatusBadge status={r.verdict} />, accessor: (r) => r.verdict },
    { key: 'independent_context', header: t('research.independent'), cell: (r) => r.independent_context ? <Badge variant="ok">independent</Badge> : <Badge variant="neutral">shared</Badge>, accessor: (r) => String(r.independent_context) },
    { key: 'created_at', header: t('research.updated'), cell: (r) => <span className="mono text-[11px]">{fmtDateTime(r.created_at)}</span>, accessor: (r) => r.created_at },
  ], [t]);
  const r = detailQ.data?.review;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[200px]" placeholder={t('research.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={filters.stage || ''} onChange={(e) => update({ stage: e.target.value || null, offset: null })}>
            <option value="">{t('research.allStages')}</option>
            {Object.keys(data?.facets?.stages || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.stages[s]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.verdict || ''} onChange={(e) => update({ verdict: e.target.value || null, offset: null })}>
            <option value="">{t('research.allVerdicts')}</option>
            {Object.keys(data?.facets?.verdicts || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.verdicts[s]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.source_type || ''} onChange={(e) => update({ source_type: e.target.value || null, offset: null })}>
            <option value="">{t('research.allSources')}</option>
            {Object.keys(data?.facets?.source_types || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.source_types[s]})</option>)}
          </Select>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.review_id} onRowClick={(r) => update({ id: r.review_id })} loading={isLoading} maxHeight={580} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <Drawer open={!!filters.id} onClose={() => update({ id: null })} title={`${t('research.reviewId')} · ${filters.id || ''}`} subtitle={r?.target_id} width={660}>
        {detailQ.isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
        {r && (
          <div className="space-y-3">
            <div className="flex items-center gap-2 flex-wrap"><StatusBadge status={r.verdict} /><Badge variant="neutral" className="mono">{r.source_type}</Badge><Badge variant="neutral">{r.stage}</Badge>{r.independent_context && <Badge variant="ok">independent context</Badge>}</div>
            <div className="grid grid-cols-2 gap-2.5">
              <KeyValue label={t('research.reviewer')}>{r.reviewer}</KeyValue>
              <KeyValue label={t('research.target')} mono>{r.target_id}</KeyValue>
              <KeyValue label="Hypothesis" mono>{r.hypothesis_id || DASH}</KeyValue>
              <KeyValue label="Research" mono>{r.research_id || DASH}</KeyValue>
              <KeyValue label={t('research.updated')} mono>{fmtDateTime(r.created_at)}</KeyValue>
            </div>
            {r.summary && <div className="text-[12px] text-muted">{r.summary}</div>}
            {(r.checks || []).length > 0 && <div><div className="section-label mb-1">{t('research.checks')} ({r.checks.length})</div><JsonBlock value={r.checks} maxHeight={240} /></div>}
            {r.payload && Object.keys(r.payload).length > 0 && <div><div className="section-label mb-1">Payload</div><JsonBlock value={r.payload} maxHeight={280} /></div>}
          </div>
        )}
      </Drawer>
    </div>
  );
}

function LedgerTab() {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('research-ledger', '/research/ledger', { limit: 100, offset: 0 });
  if (isLoading) return <LoadingPanel rows={7} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  return (
    <div className="space-y-3.5">
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5 items-start">
        <Panel title={t('research.ledgerBudgets')} className="self-start">
          {(data?.budgets || []).map((b: any) => (
            <div key={`${b.scope}-${b.scope_id}`} className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
              <KeyValue label={t('research.scope')} mono>{b.scope} / {b.scope_id}</KeyValue>
              <KeyValue label={t('research.hypothesesCol')}>{b.used_hypotheses ?? DASH}/{b.max_hypotheses ?? DASH}</KeyValue>
              <KeyValue label={t('research.experimentsCol')}>{b.used_experiments ?? DASH}/{b.max_experiments ?? DASH}</KeyValue>
              <KeyValue label={t('research.configsCol')}>{b.used_configs ?? DASH}/{b.max_configs ?? DASH}</KeyValue>
              <KeyValue label={t('research.approvedBy')} className="col-span-2">{b.approved_by || DASH}</KeyValue>
              <KeyValue label={t('research.note')} className="col-span-2">{b.note || DASH}</KeyValue>
            </div>
          ))}
          {(data?.budgets || []).length === 0 && <EmptyState title={t('common.empty')} />}
        </Panel>
        <Panel title={t('research.ledgerFamilies')} noPadding>
          <div className="overflow-auto">
          <table className="table-dense w-full table-fixed">
            <colgroup><col style={{ width: 184 }} /><col /></colgroup>
            <thead><tr><th>{t('research.familyId')}</th><th>{t('research.descriptionCol')}</th></tr></thead>
            <tbody>{(data?.families || []).map((f: any) => (
              <tr key={f.family_id}>
                <td className="mono whitespace-nowrap align-top text-[9.5px]"><span className="block truncate max-w-[164px]" title={f.family_id}>{shortRunId(f.family_id, 11, 12)}</span></td>
                <td className="text-[11.5px] text-muted">
                  <div className="truncate" title={f.description || ''}>{f.description || DASH}</div>
                  <div className="text-[10.5px] text-muted mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5">
                    <span>{t('research.trials')}: <span className="mono text-ink">{f.trial_count ?? DASH}</span></span>
                    <span>{t('research.hypothesesCol')}: <span className="mono text-ink">{f.hypothesis_count ?? DASH}</span></span>
                    <span>{t('research.used')}/{t('research.limit')}: <span className="mono text-ink">{f.used ?? DASH}/{f.budget_limit ?? DASH}</span></span>
                  </div>
                </td>
              </tr>
            ))}</tbody>
          </table>
          </div>
        </Panel>
      </div>
      <Panel title={`${t('research.ledgerEvents')} (${data?.summary?.n_events ?? 0})`} noPadding>
        <div className="overflow-auto max-h-[360px]">
          <table className="table-dense w-full">
            <thead><tr><th>{t('research.ts')}</th><th>{t('research.eventKind')}</th><th>{t('research.hypothesesCol')}</th><th>{t('research.researchFamily')}</th><th>{t('research.payloadCol')}</th></tr></thead>
            <tbody>{(data?.events || []).map((e: any) => (
              <tr key={e.event_id}><td className="mono text-[11px]">{fmtDateTime(e.ts)}</td><td><Badge variant={e.kind === 'failure' ? 'danger' : e.kind === 'conclusion_change' ? 'warn' : 'neutral'} className="mono">{e.kind}</Badge></td><td className="mono text-[11px]">{e.hypothesis_id || DASH}</td><td className="mono text-[11px] text-muted">{e.research_id || e.family_id || DASH}</td><td className="mono text-[10.5px] text-muted truncate max-w-[420px]">{JSON.stringify(e.payload || {}).slice(0, 200)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Panel>
      <Panel title={`${t('research.ledgerAttempts')} (${data?.experiment_attempts?.length ?? 0})`} noPadding>
        <div className="overflow-auto max-h-[320px]">
          <table className="table-dense w-full">
            <thead><tr><th>{t('research.studyId')}</th><th>{t('research.attemptKey')}</th><th>{t('research.label')}</th><th>{t('research.statusCol')}</th><th>{t('research.startedCol')}</th><th className="text-right">{t('research.elapsed')}</th></tr></thead>
            <tbody>{(data?.experiment_attempts || []).map((a: any) => (
              <tr key={a.id}><td className="mono">{a.research_id}</td><td className="mono text-[11px]">{a.attempt_key}</td><td>{a.label || DASH}</td><td><StatusBadge status={a.status} /></td><td className="mono text-[11px]">{fmtDateTime(a.started_at)}</td><td className="num">{a.elapsed_seconds != null ? `${fmtNum(a.elapsed_seconds, 1)}s` : DASH}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Panel>
      <InfoNote>{localizeKnown(data?.note, lang)}</InfoNote>
    </div>
  );
}
