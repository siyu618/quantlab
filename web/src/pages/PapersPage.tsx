import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import katex from 'katex';
import { ArrowLeft, ExternalLink, FileText, Search, ShieldAlert } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, LoadingPanel, Panel, Pagination, Select, StatusBadge } from '../components/ui';
import { useI18n } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { DASH, fmtDate, fmtDateTime, fmtNum, fmtPct, shortRunId } from '../lib/format';
import { localizeKnown } from '../lib/localize';

export default function PapersPage() {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const [params, update] = useUrlParams(['q', 'status', 'topic', 'offset']);
  const [qInput, setQInput] = useState(params.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(params.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('papers', '/papers', { q: qDeb || undefined, status: params.status || undefined, topic: params.topic || undefined, limit: 20, offset }, { keepPrevious: true });
  const compactPeriod = (v: unknown) => {
    if (!v) return DASH;
    const s0 = String(v).replace(/\s*\(.*\)\s*$/, '').replace(/\.\./g, '→').trim();
    return s0 || DASH;
  };
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'paper_id', header: t('papers.paperId'), width: 152, cell: (r) => <span className="mono link block truncate max-w-[132px] text-[9px]" title={r.paper_id}>{shortRunId(r.paper_id, 14, 8)}</span>, accessor: (r) => r.paper_id },
    { key: 'title', header: t('papers.authorsCol'), width: 192, cell: (r) => (
      <div className="min-w-0 max-w-[172px]">
        <div className="font-medium leading-[16px] line-clamp-2" title={r.title}>{r.title}</div>
        <div className="text-muted text-[10.5px] truncate mt-0.5" title={(r.authors || []).join(', ')}>{(r.authors || []).join(', ') || DASH}</div>
      </div>
    ), accessor: (r) => r.title },
    { key: 'journal', header: t('papers.journalShort'), width: 116, cell: (r) => (
      <div className="min-w-0 max-w-[96px]">
        <div className="text-[10.5px] leading-[14px] line-clamp-2" title={r.journal || ''}>{r.journal || DASH}</div>
        <div className="text-[10px] text-muted mono whitespace-nowrap">{[r.publication_year ?? DASH, r.market || DASH].join(' · ')}</div>
      </div>
    ), accessor: (r) => r.journal },
    { key: 'sample_period', header: t('papers.sampleShort'), width: 102, cell: (r) => <span className="mono text-[9px] block truncate max-w-[82px]" title={r.sample_period || ''}>{compactPeriod(r.sample_period)}</span>, accessor: (r) => r.sample_period },
    { key: 'extraction_status', header: t('papers.extractShort'), width: 84, cell: (r) => {
      const raw = r.extraction_status || DASH;
      const label = r.extraction_status === 'EXTRACTED' ? t('papers.extractExtracted') : r.extraction_status === 'NO_FILE' ? t('papers.extractNoFile') : r.extraction_status === 'SCANNED_NEEDS_OCR' ? t('papers.extractOcr') : raw;
      const cls = r.extraction_status === 'EXTRACTED' ? 'border-ok/40 text-ok bg-ok/5' : r.extraction_status === 'NO_FILE' ? 'border-danger/40 text-danger bg-danger/5' : 'border-warn/40 text-warn bg-warn/5';
      return <span title={raw} className={`inline-flex rounded border px-1 py-[1px] text-[9.5px] leading-3 font-medium whitespace-nowrap ${cls}`}>{label}</span>;
    }, accessor: (r) => r.extraction_status },
    { key: 'replication_status', header: t('papers.replShort'), width: 132, cell: (r) => <span className={`inline-flex rounded border px-1 py-[1px] text-[8.5px] leading-4 font-mono whitespace-nowrap ${r.replication_status === 'COMPLETED_CROSS_MARKET' ? 'border-brand/30 bg-brandweak text-brand' : r.replication_status === 'ACCESS_BLOCKED' ? 'border-warn/40 text-warn bg-warn/5' : 'border-border bg-surface2 text-muted'}`}>{r.replication_status}</span>, accessor: (r) => r.replication_status },
    { key: 'evidence_count', header: t('papers.evidenceShort'), align: 'right', width: 68, cell: (r) => <span className="num">{r.evidence_count}</span>, accessor: (r) => r.evidence_count },
    { key: 'document_available', header: t('papers.docShort'), width: 68, cell: (r) => r.document_available ? <Badge variant="ok">{t('papers.available')}</Badge> : <Badge variant="neutral">{t('papers.notAvailable')}</Badge>, accessor: (r) => String(r.document_available) },
    { key: 'n_comparisons', header: t('papers.comparisonShort'), width: 96, cell: (r) => (
      <div className="flex flex-col gap-0.5 max-w-[76px]">
        <div className="flex gap-1 flex-wrap">{Object.entries(r.comparison_statuses || {}).map(([s, n]) => <Badge key={s} variant={s === 'CONTRADICTS' ? 'danger' : s === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono text-[9px]">{s} {String(n)}</Badge>)}</div>
        <span className="mono text-[10px] text-muted">{t('papers.linkedCount', { n: (r.linked_studies || []).length })}</span>
      </div>
    ), accessor: (r) => r.n_comparisons },
  ], [t]);
  return (
    <PageBody>
      <PageHeader title={t('papers.title')} subtitle={t('papers.subtitle')} meta={<span>{t('common.readOnly')} · {t('papers.crossMarketNote')}</span>} />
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
          <span className="ml-auto text-[11px] text-muted">{t('papers.summaryLine', { p: data?.summary?.n_papers ?? DASH, e: data?.summary?.n_evidence ?? DASH, d: data?.summary?.n_documents ?? DASH })}</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.paper_id} onRowClick={(r) => navigate(`/papers/${r.paper_id}`)} loading={isLoading} fixed />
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
    return <div className="overflow-x-auto"><pre className="text-[12px] leading-[20px] whitespace-pre font-sans text-ink bg-surface2/60 border border-border/70 rounded px-2.5 py-2">{math}</pre></div>;
  }
  return <div className="overflow-x-auto py-1" dangerouslySetInnerHTML={{ __html: html }} />;
}

function GapList({ items, lang, t }: { items: any[] | undefined; lang: 'zh' | 'en'; t: (k: string) => string }) {
  if (!items || items.length === 0) return <span className="text-muted">{DASH}</span>;
  const labelFor: Record<string, string> = {
    missing: t('papers.gapFieldMissing'), detail: t('papers.gapFieldDetail'), note: t('papers.gapFieldNote'),
    reason: t('papers.gapFieldReason'), impact: t('papers.gapFieldImpact'), requirement: t('papers.gapFieldRequirement'),
  };
  const flat = (v: any): string => {
    if (v === null || v === undefined) return DASH;
    if (typeof v === 'string') return localizeKnown(v, lang) || '';
    if (typeof v === 'number' || typeof v === 'boolean') return String(v);
    if (Array.isArray(v)) return v.map(flat).filter((x) => x && x !== DASH).join(' · ') || DASH;
    if (typeof v === 'object') return Object.entries(v).map(([k, x]) => `${labelFor[k] || k}: ${flat(x)}`).join(' · ');
    return String(v);
  };
  const one = (g: any) => {
    if (typeof g === 'string') return localizeKnown(g, lang);
    if (g && typeof g === 'object') {
      const entries = Object.entries(g).filter(([, v]) => v !== null && v !== undefined && v !== '');
      if (entries.length) return entries.map(([k, v]) => (
        <div key={k}><span className="text-muted">{labelFor[k] || t('papers.gapFieldOther')}: </span>{flat(v)}</div>
      ));
      return DASH;
    }
    return String(g ?? DASH);
  };
  return (
    <div className="space-y-1">
      {items.map((g: any, i: number) => (
        <div key={i} className="text-[11.5px] text-muted flex gap-1.5"><span className="shrink-0">•</span><div className="min-w-0 break-words">{one(g)}</div></div>
      ))}
    </div>
  );
}

export function PaperDetailPage() {
  const { lang, t } = useI18n();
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
                <KeyValue label={t('papers.capabilityGaps')} className="md:col-span-2"><GapList items={f.capability_gaps} lang={lang} t={t} /></KeyValue>
                {f.timing_notes && <KeyValue label={t('papers.timingNotes')} className="md:col-span-2">{f.timing_notes}</KeyValue>}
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
              <GapList items={s.data_gaps?.capability_gaps} lang={lang} t={t} />
              <div className="section-label pt-1">{t('papers.quantlabCaveats')}</div>
              {(s.data_gaps?.quantlab_caveats || []).length === 0 ? <div className="text-[12px] text-muted">{DASH}</div> : (s.data_gaps?.quantlab_caveats || []).map((g: string, i: number) => <div key={i} className="text-[11.5px] text-muted">• {localizeKnown(g, lang)}</div>)}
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
                      <KeyValue label={t('papers.cumReturnCol')}>{fmtPct(h.headline_metrics?.cumulative_return)}</KeyValue>
                      <KeyValue label={t('papers.sharpeCol')}>{fmtNum(h.headline_metrics?.sharpe, 2)}</KeyValue>
                      <KeyValue label={t('common.maxDrawdown')}>{fmtPct(h.headline_metrics?.max_drawdown)}</KeyValue>
                      <KeyValue label={t('papers.ewCumulative')}>{fmtPct(h.headline_metrics?.theoretical_ew_cumulative_return)}</KeyValue>
                    </div>
                  </div>
                ))}
                <div className="flex flex-wrap gap-1.5">{Object.entries(s.ashare_results.status_counts || {}).map(([k, v]) => <Badge key={k} variant={k === 'CONTRADICTS' ? 'danger' : k === 'SUPPORTS' ? 'ok' : 'neutral'} className="mono">{k}: {String(v)}</Badge>)}</div>
              </div>
            )}
          </Panel>
        </div>
        <Panel title={t('papers.differenceAnalysis')} noPadding>
          {s.difference_analysis?.honesty_note && <div className="px-3.5 py-2 text-[11.5px] text-muted border-b border-border">{localizeKnown(s.difference_analysis.honesty_note, lang)}</div>}
          {(s.difference_analysis?.comparisons || []).length === 0 ? <EmptyState title={t('papers.noComparison')} /> : (
            <div className="overflow-auto">
              <table className="table-dense w-full">
                <thead><tr><th>{t('papers.idCol')}</th><th>{t('papers.paperClaim')}</th><th>{t('papers.localValue')}</th><th>{t('research.statusCol')}</th><th>{t('papers.reason')}</th><th>{t('papers.note')}</th></tr></thead>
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
          <Panel title={`${t('papers.evidencePages')} (${s.evidence_pages?.n_evidence ?? 0})`} subtitle={`${t('papers.pages')}: ${(s.evidence_pages?.pages || []).join(', ') || '—'}`} noPadding>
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
                    <span className="mono text-muted ml-auto">{t('papers.confidenceShort')}: {e.confidence || DASH}</span>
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
                {(s.limitations?.replication_assumptions || []).length > 0 && <div><div className="section-label mb-1">{t('papers.replicationAssumptions')}</div>{(s.limitations?.replication_assumptions || []).map((a: any, i: number) => <div key={i} className="text-[11.5px] text-muted">• {typeof a === 'string' ? a : JSON.stringify(a)}</div>)}</div>}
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
                <KeyValue label={t('papers.license')} className="col-span-2">{p.license || DASH}</KeyValue>
                <KeyValue label={t('papers.contentHash')} mono className="col-span-2">{p.content_hash || DASH}</KeyValue>
              </div>
            </Panel>
          </div>
        </div>
        {(s.linked_entities || []).length > 0 && (
          <Panel title={t('papers.linkedEntities')} noPadding>
            <div className="max-h-[260px] overflow-auto">
              <table className="table-dense w-full">
                <thead><tr><th>{t('research.relationsM')}</th><th>{t('papers.sourceCol')}</th><th>{t('papers.targetCol')}</th><th>{t('papers.relationNote')}</th></tr></thead>
                <tbody>{(s.linked_entities || []).map((r: any, i: number) => (
                  <tr key={i}><td><Badge variant={r.relation === 'CONTRADICTS' ? 'danger' : r.relation === 'EXTENDS' ? 'blue' : 'neutral'} className="mono">{r.relation}</Badge></td><td className="text-[11.5px]"><span className="text-muted">{r.src?.type}</span> {r.src?.name}</td><td className="text-[11.5px]"><span className="text-muted">{r.dst?.type}</span> {r.dst?.name}</td><td className="text-[11px] text-muted">{r.note}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </Panel>
        )}
        <InfoNote>{localizeKnown(p.note, lang)}</InfoNote>
      </div>
    </PageBody>
  );
}
