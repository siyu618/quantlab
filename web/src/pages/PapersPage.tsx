import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import katex from 'katex';
import { ArrowLeft, ExternalLink, FileText, Search, ShieldAlert } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, LoadingPanel, Panel, Pagination, Select, StatusBadge } from '../components/ui';
import { useT } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { DASH, fmtDate, fmtDateTime, fmtNum, fmtPct } from '../lib/format';

export default function PapersPage() {
  const t = useT();
  const navigate = useNavigate();
  const [params, update] = useUrlParams(['q', 'status', 'topic', 'offset']);
  const [qInput, setQInput] = useState(params.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(params.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('papers', '/papers', { q: qDeb || undefined, status: params.status || undefined, topic: params.topic || undefined, limit: 20, offset }, { keepPrevious: true });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'paper_id', header: t('papers.paperId'), cell: (r) => <span className="mono link">{r.paper_id}</span>, accessor: (r) => r.paper_id, width: 190 },
    { key: 'title', header: t('papers.titleCol'), cell: (r) => <span className="font-medium">{r.title}</span>, accessor: (r) => r.title },
    { key: 'authors', header: t('papers.authors'), cell: (r) => <span className="text-muted text-[11.5px]">{(r.authors || []).join(', ') || DASH}</span>, accessor: (r) => (r.authors || []).join(',') },
    { key: 'publication_year', header: t('papers.year'), align: 'right', cell: (r) => <span className="num">{r.publication_year ?? DASH}</span>, accessor: (r) => r.publication_year },
    { key: 'journal', header: t('papers.journal'), cell: (r) => <span className="text-muted text-[11.5px] truncate max-w-[170px] inline-block align-bottom" title={r.journal}>{r.journal || DASH}</span>, accessor: (r) => r.journal },
    { key: 'market', header: t('papers.market'), cell: (r) => <span className="text-[11.5px]">{r.market || DASH}</span>, accessor: (r) => r.market },
    { key: 'sample_period', header: t('papers.samplePeriod'), cell: (r) => <span className="mono text-[11px]">{r.sample_period || DASH}</span>, accessor: (r) => r.sample_period },
    { key: 'extraction_status', header: t('papers.extractionStatus'), cell: (r) => <StatusBadge status={r.extraction_status === 'EXTRACTED' ? 'PASS' : r.extraction_status === 'NO_FILE' ? 'FAIL' : 'WARNING'} label={r.extraction_status} />, accessor: (r) => r.extraction_status },
    { key: 'replication_status', header: t('papers.replicationStatus'), cell: (r) => <Badge variant={r.replication_status === 'COMPLETED_CROSS_MARKET' ? 'blue' : r.replication_status === 'ACCESS_BLOCKED' ? 'warn' : 'neutral'} className="mono text-[10px]">{r.replication_status}</Badge>, accessor: (r) => r.replication_status },
    { key: 'evidence_count', header: t('papers.evidenceCount'), align: 'right', cell: (r) => <span className="num">{r.evidence_count}</span>, accessor: (r) => r.evidence_count },
    { key: 'document_available', header: t('papers.document'), cell: (r) => r.document_available ? <Badge variant="ok">{t('papers.available')}</Badge> : <Badge variant="neutral">{t('papers.notAvailable')}</Badge>, accessor: (r) => String(r.document_available) },
    { key: 'n_comparisons', header: t('papers.comparisonStatus'), cell: (r) => <span className="flex gap-1 flex-wrap">{Object.entries(r.comparison_statuses || {}).map(([s, n]) => <Badge key={s} variant={s === 'CONTRADICTS' ? 'danger' : s === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono text-[10px]">{s} {String(n)}</Badge>)}</span>, accessor: (r) => r.n_comparisons },
    { key: 'linked_studies', header: t('papers.linkedStudies'), cell: (r) => <span className="mono text-[10.5px] text-muted">{(r.linked_studies || []).length}</span>, accessor: (r) => (r.linked_studies || []).length },
  ], [t]);
  return (
    <PageBody>
      <PageHeader title={t('papers.title')} subtitle={t('papers.subtitle')} meta={<span>{t('common.readOnly')} · {t('papers.paperNote' in {} ? 'papers.crossMarketNote' : 'papers.crossMarketNote')}</span>} />
      <InfoNote tone="blue">{t('papers.originalNote')} {t('papers.ashareNote')} {t('papers.pdfNote')}.</InfoNote>
      <Panel noPadding className="mt-3">
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[260px]" placeholder={t('papers.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={params.status || ''} onChange={(e) => update({ status: e.target.value || null, offset: null })}>
            <option value="">{t('papers.allStatuses')}</option>
            <option value="COMPLETED_CROSS_MARKET">COMPLETED_CROSS_MARKET</option>
            <option value="ACCESS_BLOCKED">ACCESS_BLOCKED</option>
            <option value="NO_FILE">NO_FILE</option>
            <option value="EXTRACTED">EXTRACTED</option>
          </Select>
          <Select className="!h-7 !text-[12px]" value={params.topic || ''} onChange={(e) => update({ topic: e.target.value || null, offset: null })}>
            <option value="">{t('papers.allTopics')}</option>
            {Object.keys(data?.facets?.topics || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.topics[s]})</option>)}
          </Select>
          <span className="ml-auto text-[11px] text-muted">{data?.summary?.n_papers ?? DASH} papers · {data?.summary?.n_evidence ?? DASH} evidence · {data?.summary?.n_documents ?? DASH} PDFs</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.paper_id} onRowClick={(r) => navigate(`/papers/${r.paper_id}`)} loading={isLoading} maxHeight={560} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
    </PageBody>
  );
}

function looksLikeLatex(math: string): boolean {
  return /\\[a-zA-Z]+|\\frac|\\sum|\\sqrt|\\begin|\\left|\\right|\\text|_\{|\^\{/.test(math);
}

function Formula({ math }: { math: string }) {
  const isLatex = looksLikeLatex(math);
  const html = useMemo(() => {
    if (!isLatex) return null;
    try {
      return katex.renderToString(math, { throwOnError: false, strict: 'ignore', displayMode: true, trust: false });
    } catch {
      return null;
    }
  }, [math, isLatex]);
  if (!html) {
    // Mixed prose/plain-text formula from evidence extraction: preserve exact text (never mis-render prose as math)
    return <pre className="text-[12px] leading-[20px] whitespace-pre-wrap break-words font-sans text-ink bg-surface2/60 border border-border/70 rounded px-2.5 py-2">{math}</pre>;
  }
  return <div className="overflow-x-auto py-1" dangerouslySetInnerHTML={{ __html: html }} />;
}

export function PaperDetailPage() {
  const t = useT();
  const navigate = useNavigate();
  const { paperId = '' } = useParams();
  const { data, isLoading, error, refetch } = useApiQuery<any>(`paper-${paperId}`, `/papers/${paperId}`);
  if (isLoading) return <PageBody><LoadingPanel rows={10} /></PageBody>;
  if (error) return <PageBody><Panel><ErrorState error={error} onRetry={() => refetch()} /><div className="p-3"><Button onClick={() => navigate('/papers')}><ArrowLeft size={13} /> {t('common.back')}</Button></div></Panel></PageBody>;
  if (!data?.available) return <PageBody><EmptyState title={t('errors.notFound')} action={<Button onClick={() => navigate('/papers')}>{t('common.back')}</Button>} /></PageBody>;
  const p = data.paper;
  const s = data.sections || {};
  const fv = (f: any) => f ? (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5 flex-wrap"><Badge variant={f.status === 'VERIFIED' ? 'ok' : f.status === 'MISSING' ? 'warn' : 'neutral'} className="mono text-[10px]">{f.status}</Badge><span className="text-[10.5px] text-muted mono">{f.claim_type}</span></div>
      <div className="text-[12.5px] leading-5 whitespace-pre-wrap">{f.value || DASH}</div>
      {f.notes && <div className="text-[11px] text-muted">{f.notes}</div>}
    </div>
  ) : <span className="text-muted">{DASH}</span>;
  return (
    <PageBody>
      <PageHeader
        title={<span className="flex items-center gap-2 flex-wrap"><FileText size={17} /><span>{p.title}</span></span>}
        subtitle={`${(p.authors || []).join(', ') || DASH} · ${p.publication_year || DASH} · ${p.journal || DASH}`}
        meta={<><span className="mono">{p.paper_id}</span><span>·</span><span>{t('papers.doi')}: <span className="mono text-ink">{p.doi || DASH}</span></span><span>·</span><StatusBadge status={p.extraction_status === 'EXTRACTED' ? 'PASS' : p.extraction_status === 'NO_FILE' ? 'FAIL' : 'WARNING'} label={p.extraction_status} /><Badge variant="blue" className="mono">{p.replication_status}</Badge></>}
        actions={<><Button onClick={() => navigate('/papers')}><ArrowLeft size={13} /> {t('papers.title')}</Button>{p.document_available && <a className="btn btn-primary" href={`/api/v1/papers/${p.paper_id}/document`} target="_blank" rel="noopener noreferrer"><ExternalLink size={13} /> {t('papers.openPdf')}</a>}</>}
      />
      <div className="space-y-3.5">
        <InfoNote tone="blue">{t('papers.crossMarketNote')} {t('papers.pdfNote')}.</InfoNote>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
          <Panel title={t('papers.coreQuestion')}>{fv(s.core_question)}</Panel>
          <Panel title={t('papers.economicRationale')}>{fv(s.economic_rationale)}</Panel>
        </div>
        <Panel title={t('papers.mathFormulas') + ` (${(s.math_formulas || []).length})`}>
          {(s.math_formulas || []).length === 0 ? <EmptyState title={t('papers.noFormulas')} /> : (s.math_formulas || []).map((f: any) => (
            <div key={f.formula_id} className="border border-border rounded-md p-3 mb-2.5 last:mb-0">
              <div className="flex items-center gap-2 flex-wrap mb-1">
                <span className="mono text-[11.5px] font-medium">{f.formula_id}</span>
                <StatusBadge status={f.status === 'TRANSLATED' || f.status === 'VALIDATED' ? 'PASS' : f.status === 'DEMO' ? 'UNKNOWN' : 'WARNING'} label={f.status || DASH} />
                {f.page_number != null && <Badge variant="neutral" className="mono">p.{f.page_number}</Badge>}
                {f.equation_number && <Badge variant="neutral" className="mono">Eq. {f.equation_number}</Badge>}
                {f.table_number && <Badge variant="neutral" className="mono">Table {f.table_number}</Badge>}
              </div>
              {f.math && <Formula math={String(f.math)} />}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 mt-2">
                <KeyValue label={t('papers.quantlabExpr')} mono>{f.quantlab_expression || DASH}</KeyValue>
                <KeyValue label={t('papers.assumptions')}>{(f.assumptions || []).join(' · ') || DASH}</KeyValue>
                <KeyValue label={t('papers.capabilityGaps')} className="md:col-span-2">{(f.capability_gaps || []).map((g: any, i: number) => <div key={i} className="text-[11.5px] text-muted">• {typeof g === 'string' ? g : JSON.stringify(g)}</div>) || DASH}</KeyValue>
                {f.timing_notes && <KeyValue label="Timing notes" className="md:col-span-2">{f.timing_notes}</KeyValue>}
              </div>
            </div>
          ))}
        </Panel>
        <Panel title={t('papers.originalMethod')} subtitle={t('papers.originalMethodNote')}>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
            {(s.original_method || []).map((m: any) => (
              <div key={m.key} className="border border-border rounded-md p-2.5">
                <div className="flex items-center gap-1.5 mb-1"><span className="text-[11.5px] font-medium">{m.label}</span><Badge variant={m.status === 'VERIFIED' ? 'ok' : m.status === 'MISSING' ? 'warn' : 'neutral'} className="text-[10px]">{m.status}</Badge></div>
                <div className="text-[12px] leading-5 whitespace-pre-wrap">{m.value || DASH}</div>
                {m.notes && <div className="text-[10.5px] text-muted mt-1">{m.notes}</div>}
              </div>
            ))}
          </div>
        </Panel>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
          <Panel title={t('papers.localExpression')}>
            {(s.local_factor_expression || []).length === 0 ? <EmptyState title={t('papers.noFormulas')} /> : (s.local_factor_expression || []).map((f: any) => (
              <div key={f.formula_id} className="panel p-2.5 mb-2 last:mb-0">
                <div className="mono text-[11px] text-muted mb-1">{f.formula_id}</div>
                <div className="mono text-[11.5px] break-all">{f.quantlab_expression || DASH}</div>
                <div className="text-[11px] text-muted mt-1">{f.timing_notes || ''}</div>
              </div>
            ))}
          </Panel>
          <Panel title={t('papers.dataGaps')}>
            <div className="space-y-2">
              <div className="section-label">{t('papers.missingFields')}</div>
              {(s.data_gaps?.missing_fields || []).length === 0 ? <div className="text-[12px] text-muted">{DASH}</div> : (s.data_gaps?.missing_fields || []).map((m: any) => <div key={m.key} className="text-[12px]"><span className="mono">{m.key}</span> <Badge variant="warn" className="ml-1">{m.status}</Badge> <span className="text-muted">{m.notes}</span></div>)}
              <div className="section-label pt-1">{t('papers.capabilityGaps')}</div>
              {(s.data_gaps?.capability_gaps || []).map((g: any, i: number) => <div key={i} className="text-[11.5px] text-muted">• {typeof g === 'string' ? g : JSON.stringify(g)}</div>)}
              <div className="section-label pt-1">QuantLab caveats</div>
              {(s.data_gaps?.quantlab_caveats || []).map((g: string, i: number) => <div key={i} className="text-[11.5px] text-muted">• {g}</div>)}
            </div>
          </Panel>
        </div>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
          <Panel title={t('papers.originalResults')} className="border-brand/20">
            <InfoNote tone="muted" className="mb-2">{t('papers.originalNote')}</InfoNote>
            {fv(s.original_results?.original_main_results)}
            {(s.original_results?.original_results_rows || []).length > 0 && <JsonBlock value={s.original_results.original_results_rows} maxHeight={200} />}
          </Panel>
          <Panel title={t('papers.ashareResults')} className="border-warn/30">
            <InfoNote tone="warn" className="mb-2">{t('papers.ashareNote')}</InfoNote>
            {!s.ashare_results?.available ? <EmptyState title={t('papers.noComparison')} /> : (
              <div className="space-y-2">
                {(s.ashare_results.headline_metrics || []).map((h: any, i: number) => (
                  <div key={i} className="panel p-2.5">
                    <div className="flex items-center gap-2 mb-1"><Badge variant="neutral" className="mono">{h.study}</Badge><span className="text-[11px] text-muted">{h.headline_metrics?.experiment || ''}</span></div>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
                      <KeyValue label="Cum. return">{fmtPct(h.headline_metrics?.cumulative_return)}</KeyValue>
                      <KeyValue label="Sharpe">{fmtNum(h.headline_metrics?.sharpe, 2)}</KeyValue>
                      <KeyValue label={t('common.maxDrawdown')}>{fmtPct(h.headline_metrics?.max_drawdown)}</KeyValue>
                      <KeyValue label="EW cumulative">{fmtPct(h.headline_metrics?.theoretical_ew_cumulative_return)}</KeyValue>
                    </div>
                  </div>
                ))}
                <div className="flex flex-wrap gap-1.5">{Object.entries(s.ashare_results.status_counts || {}).map(([k, v]) => <Badge key={k} variant={k === 'CONTRADICTS' ? 'danger' : k === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono">{k}: {String(v)}</Badge>)}</div>
              </div>
            )}
          </Panel>
        </div>
        <Panel title={t('papers.differenceAnalysis')} noPadding>
          {s.difference_analysis?.honesty_note && <div className="px-3.5 py-2 text-[11.5px] text-muted border-b border-border">{s.difference_analysis.honesty_note}</div>}
          {(s.difference_analysis?.comparisons || []).length === 0 ? <EmptyState title={t('papers.noComparison')} /> : (
            <div className="overflow-auto">
              <table className="table-dense w-full">
                <thead><tr><th>ID</th><th>{t('papers.paperClaim')}</th><th>{t('papers.localValue')}</th><th>Status</th><th>{t('papers.reason')}</th><th>{t('papers.note')}</th></tr></thead>
                <tbody>
                  {(s.difference_analysis?.comparisons || []).map((c: any) => (
                    <tr key={c.id}>
                      <td className="mono text-[11px]">{c.id}</td>
                      <td className="num mono">{c.paper_claim_value ?? DASH} <span className="text-muted">{c.paper_claim_unit || ''}</span></td>
                      <td className="num mono">{typeof c.local_value === 'number' ? fmtNum(c.local_value, 6) : DASH}</td>
                      <td><Badge variant={c.status === 'CONTRADICTS' ? 'danger' : c.status === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono">{c.status}</Badge></td>
                      <td className="text-[11.5px]">{c.reason || DASH}</td>
                      <td className="text-[11px] text-muted max-w-[300px]">{c.note || DASH}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
          <Panel title={`${t('papers.evidencePages')} (${s.evidence_pages?.n_evidence ?? 0})`} subtitle={`Pages: ${(s.evidence_pages?.pages || []).join(', ') || '—'}`} noPadding>
            <div className="max-h-[420px] overflow-auto divide-y divide-border">
              {(s.evidence_pages?.items || []).map((e: any) => (
                <div key={e.evidence_id} className="px-3.5 py-2">
                  <div className="flex items-center gap-2 flex-wrap text-[11px]">
                    <Badge variant="neutral" className="mono">p.{e.page_number ?? DASH}</Badge>
                    <Badge variant="neutral" className="mono">{e.evidence_type}</Badge>
                    {e.table_number && <span className="mono text-muted">Table {e.table_number}</span>}
                    {e.equation_number && <span className="mono text-muted">Eq. {e.equation_number}</span>}
                    <span className="mono text-muted">{e.section}</span>
                    <StatusBadge status={e.verification_status === 'VERIFIED' ? 'PASS' : 'WARNING'} label={e.verification_status || DASH} />
                    <span className="mono text-muted ml-auto">conf: {e.confidence || DASH}</span>
                  </div>
                  <div className="text-[11.5px] text-muted mt-1 leading-[17px]">{e.source_text}</div>
                </div>
              ))}
            </div>
          </Panel>
          <div className="space-y-3.5">
            <Panel title={t('papers.limitations')}>
              <div className="space-y-2">
                {fv(s.limitations?.paper_limitations)}
                {(s.limitations?.replication_assumptions || []).length > 0 && <div><div className="section-label mb-1">Replication assumptions</div>{(s.limitations?.replication_assumptions || []).map((a: any, i: number) => <div key={i} className="text-[11.5px] text-muted">• {typeof a === 'string' ? a : JSON.stringify(a)}</div>)}</div>}
                {s.limitations?.honesty_note && <InfoNote tone="muted">{s.limitations.honesty_note}</InfoNote>}
              </div>
            </Panel>
            <Panel title={t('papers.linkedStudies')}>
              {(s.linked_studies || []).length === 0 ? <div className="text-[12px] text-muted">{t('papers.linkedStudiesNone')}</div> : (
                <div className="flex flex-wrap gap-1.5">{(s.linked_studies || []).map((sid: string) => <Link key={sid} to={`/research?tab=studies&id=${sid}`} className="badge badge-blue mono">{sid}</Link>)}</div>
              )}
              <div className="mt-2 grid grid-cols-2 gap-2">
                <KeyValue label={t('papers.doi')} mono>{p.doi || DASH}</KeyValue>
                <KeyValue label={t('papers.versionCount')}>{p.versions_count}</KeyValue>
                <KeyValue label="License" className="col-span-2">{p.license || DASH}</KeyValue>
                <KeyValue label="Content hash" mono className="col-span-2">{p.content_hash || DASH}</KeyValue>
              </div>
            </Panel>
          </div>
        </div>
        {(s.linked_entities || []).length > 0 && (
          <Panel title={t('papers.linkedEntities')} noPadding>
            <div className="max-h-[260px] overflow-auto">
              <table className="table-dense w-full">
                <thead><tr><th>{t('research.relationsM')}</th><th>Source</th><th>Target</th><th>Note</th></tr></thead>
                <tbody>{(s.linked_entities || []).map((r: any, i: number) => (
                  <tr key={i}><td><Badge variant={r.relation === 'CONTRADICTS' ? 'danger' : r.relation === 'EXTENDS' ? 'blue' : 'neutral'} className="mono">{r.relation}</Badge></td><td className="text-[11.5px]"><span className="text-muted">{r.src?.type}</span> {r.src?.name}</td><td className="text-[11.5px]"><span className="text-muted">{r.dst?.type}</span> {r.dst?.name}</td><td className="text-[11px] text-muted">{r.note}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </Panel>
        )}
        <InfoNote>{p.note}</InfoNote>
      </div>
    </PageBody>
  );
}
