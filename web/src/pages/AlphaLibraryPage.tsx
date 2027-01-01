import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search, Sigma, GitCompareArrows, Info } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, Drawer, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, LoadingPanel, Panel, Pagination, Select, StatusBadge, Tabs } from '../components/ui';
import { useI18n, useT } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtNum, toneClass, fmtPct, fmtRatio } from '../lib/format';
import { localizeKnown, localizeKnownList } from '../lib/localize';

export default function AlphaLibraryPage() {
  const t = useT();
  const [params, update] = useUrlParams(['tab', 'q', 'family', 'lifecycle', 'quality', 'offset', 'alpha']);
  const tab = params.tab === 'alphas' ? 'alphas' : 'factors';
  return (
    <PageBody>
      <PageHeader title={t('alpha.title')} subtitle={t('alpha.subtitle')} meta={<span>{t('common.readOnly')} · {t('alpha.familyBrowse')}</span>} />
      <Tabs
        className="mb-3.5"
        value={tab}
        onChange={(k) => update({ tab: k === 'factors' ? null : k, offset: null })}
        items={[{ key: 'factors', label: t('alpha.factorsTab'), icon: <Sigma size={13} /> }, { key: 'alphas', label: t('alpha.alphasTab'), icon: <Info size={13} /> }]}
      />
      {tab === 'factors' ? <FactorsTab filters={params} update={update} /> : <AlphasTab filters={params} update={update} />}
    </PageBody>
  );
}

function FactorsTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const [selected, setSelected] = useState<string[]>([]);
  const limit = 30;
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('factors', '/factors', { q: qDeb || undefined, family: filters.family || undefined, lifecycle: filters.lifecycle || undefined, quality: filters.quality || undefined, limit, offset }, { keepPrevious: true });
  const families = data?.facets?.families || [];
  const toggle = (id: string) => {
    setSelected((cur) => cur.includes(id) ? cur.filter((x) => x !== id) : cur.length >= 5 ? cur : [...cur, id]);
  };
  const comparable = selected.length >= 2;
  const columns = useMemo<DataColumn<any>[]>(() => [
    {
      key: 'select', header: '', width: 30, sortable: false,
      cell: (r) => <input type="checkbox" checked={selected.includes(r.factor_id)} onChange={() => toggle(r.factor_id)} onClick={(e) => e.stopPropagation()} aria-label={`select ${r.factor_id}`} />,
    },
    { key: 'factor_id', header: t('alpha.factorId'), cell: (r) => <span><span className="mono link font-medium block">{r.factor_id}</span><span className="text-[10.5px] text-muted block truncate max-w-[130px]" title={r.name}>{r.name}</span>{r.source === 'custom_research' && <span className="inline-flex gap-1 mt-0.5"><Badge variant={r.is_agent_generated ? 'warn' : 'neutral'} className="text-[9.5px]">{r.is_agent_generated ? t('alpha.agentGenerated') : (r.source_type || 'custom')}</Badge><Badge variant="neutral" className="text-[9.5px] mono">v{r.factor_version}</Badge></span>}</span>, accessor: (r) => r.factor_id, width: 136 },
    { key: 'family', header: t('alpha.family'), cell: (r) => <Badge variant="neutral">{r.family}</Badge>, accessor: (r) => r.family, width: 92 },
    { key: 'expression', header: t('alpha.expression'), cell: (r) => <span className="mono text-[10.5px] text-muted truncate max-w-[140px] inline-block align-bottom" title={r.expression}>{r.expression || DASH}</span>, accessor: (r) => r.expression, sortable: false, width: 150 },
    { key: 'rank_ic', header: t('alpha.rankIc'), align: 'right', cell: (r) => <span className={`num ${toneClass(r.rank_ic)}`}>{fmtNum(r.rank_ic, 4)}</span>, accessor: (r) => r.rank_ic },
    { key: 'icir', header: t('alpha.icir'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.icir, 3)}</span>, accessor: (r) => r.icir },
    { key: 'hac_t', header: t('alpha.hacT'), align: 'right', cell: (r) => <span className={`num ${Math.abs(r.hac_t || 0) >= 2 ? 'font-medium' : ''}`}>{fmtNum(r.hac_t, 2)}</span>, accessor: (r) => r.hac_t },
    { key: 'coverage', header: t('alpha.coverage'), align: 'right', cell: (r) => <span className="num">{fmtPct(r.coverage, 1, false)}</span>, accessor: (r) => r.coverage },
    { key: 'turnover', header: t('alpha.turnover'), align: 'right', cell: (r) => <span className="num">{r.turnover != null ? `${fmtNum(r.turnover, 2)}x` : DASH}</span>, accessor: (r) => r.turnover },
    { key: 'correlation', header: t('alpha.correlation'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.correlation, 2)}</span>, accessor: (r) => r.correlation, width: 76 },
    { key: 'forward', header: t('alpha.forwardPerf'), cell: () => <Badge variant="neutral" className="text-[10px]">{t('common.notValidated')}</Badge>, accessor: () => 'NOT_FORWARD_VALIDATED', width: 96 },
    { key: 'quality', header: t('alpha.qualityGate'), cell: (r) => <Badge variant={(r.quality_gate?.bias_audit_overall === 'FAIL') ? 'danger' : r.quality_gate?.bias_audit_overall === 'WARNING' ? 'warn' : 'ok'}>{r.quality_gate?.bias_audit_overall || DASH}{r.quality_gate?.screening_status ? ` · ${r.quality_gate.screening_status}` : ''}</Badge>, accessor: (r) => r.quality_gate?.bias_audit_overall },
    { key: 'lifecycle', header: t('alpha.lifecycle'), cell: (r) => <span className="mono text-[10px] text-muted whitespace-nowrap">{r.lifecycle}</span>, accessor: (r) => r.lifecycle, width: 150 },
  ], [t, selected]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <button type="button" onClick={() => update({ family: null, offset: null })} className={`badge ${filters.family ? 'badge-neutral' : 'badge-blue'} cursor-pointer`}>{t('alpha.allFamilies')} {data?.summary?.n_registered ?? ''}</button>
        {families.map((f: any) => (
          <button key={f.family} type="button" onClick={() => update({ family: filters.family === f.family ? null : f.family, offset: null })} className={`badge ${filters.family === f.family ? 'badge-blue' : 'badge-neutral'} cursor-pointer`}>{f.family} <span className="mono opacity-70">{f.count}</span></button>
        ))}
      </div>
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[230px]" placeholder={t('alpha.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={filters.lifecycle || ''} onChange={(e) => update({ lifecycle: e.target.value || null, offset: null })}>
            <option value="">{t('alpha.allLifecycles')}</option>
            {Object.keys(data?.facets?.lifecycles || {}).map((l) => <option key={l} value={l}>{l} ({data.facets.lifecycles[l]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.quality || ''} onChange={(e) => update({ quality: e.target.value || null, offset: null })}>
            <option value="">{t('alpha.allQuality')}</option>
            <option value="warning">bias: WARNING</option>
            <option value="fail">bias: FAIL</option>
            <option value="valid">screening: valid</option>
            <option value="invalid">screening: invalid</option>
          </Select>
          <div className="flex-1" />
          {selected.length > 0 && <span className="text-[11.5px] text-muted">{t('alpha.compareHint')} ({selected.length}/5)</span>}
          <Button size="sm" variant="ghost" onClick={() => setSelected([])} disabled={!selected.length}>{t('alpha.clearSelection')}</Button>
          <Button size="sm" variant="primary" disabled={!comparable} onClick={() => navigate(`/alpha-library/compare?ids=${selected.join(',')}`)}>
            <GitCompareArrows size={12} /> {t('alpha.compareSelected')} ({selected.length})
          </Button>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable
              columns={columns}
              rows={data?.items || []}
              rowKey={(r) => r.factor_id}
              onRowClick={(r) => navigate(`/alpha-library/factors/${r.factor_id}`)}
              loading={isLoading}
              maxHeight={620}
            />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <InfoNote>{t('alpha.factorSummary', { registered: data?.summary?.n_registered ?? DASH, metrics: data?.summary?.n_with_research_metrics ?? DASH, detail: data?.summary?.n_with_detail ?? DASH, notValidated: t('alpha.notForwardValidated') })} · {localizeKnownList(data?.notes, lang).join(' ')}</InfoNote>
    </div>
  );
}

function AlphasTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('alphas', '/alphas', { q: qDeb || undefined, status: filters.status || undefined, family: filters.family || undefined, limit: 30, offset }, { keepPrevious: true });
  const [alphaId, setAlphaId] = useState<string | null>(filters.alpha || null);
  const detailQ = useApiQuery<any>(`alpha-${alphaId}`, `/alphas/${alphaId}`, undefined, { enabled: !!alphaId });
  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'alpha_id', header: t('alpha.alphaId'), cell: (r) => <span className="mono link">{r.alpha_id}</span>, accessor: (r) => r.alpha_id },
    { key: 'name', header: t('alpha.alphaName'), cell: (r) => <span className="truncate max-w-[200px] inline-block align-bottom" title={r.name}>{r.name}</span>, accessor: (r) => r.name },
    { key: 'family', header: t('alpha.family'), cell: (r) => <Badge variant="neutral">{r.family || DASH}</Badge>, accessor: (r) => r.family },
    { key: 'status', header: t('common.status'), cell: (r) => <StatusBadge status={r.status} />, accessor: (r) => r.status },
    { key: 'primary', header: t('alpha.alphaPrimary'), cell: (r) => r.primary_metric_status === 'CONFIRMED' ? <Badge variant="ok">{t('status.CONFIRMED')}</Badge> : <Badge variant="warn">{t('status.PENDING_CONFIRMATION')}</Badge>, accessor: (r) => r.primary_metric_status },
    { key: 'rank_ic', header: t('alpha.rankIc'), align: 'right', cell: (r) => <span className={`num ${toneClass(r.rank_ic)}`}>{fmtNum(r.rank_ic, 4)}</span>, accessor: (r) => r.rank_ic },
    { key: 'icir', header: t('alpha.icir'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.icir, 3)}</span>, accessor: (r) => r.icir },
    { key: 'hac_t', header: t('alpha.hacT'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.hac_t, 2)}</span>, accessor: (r) => r.hac_t },
    { key: 'sharpe', header: t('alpha.sharpe'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.sharpe, 2)}</span>, accessor: (r) => r.sharpe },
    { key: 'annual_return', header: t('alpha.annualReturn'), align: 'right', cell: (r) => <span className={`num ${toneClass(r.annual_return)}`}>{fmtPct(r.annual_return)}</span>, accessor: (r) => r.annual_return },
    { key: 'max_drawdown', header: t('common.maxDrawdown'), align: 'right', cell: (r) => <span className="num text-muted">{fmtPct(r.max_drawdown)}</span>, accessor: (r) => r.max_drawdown },
    { key: 'forward', header: t('alpha.forwardPerf'), cell: (r) => <Badge variant="neutral">{r.forward_validation?.status || 'NOT_VALIDATED'} · {r.forward_validation?.true_prospective_count ?? 0}</Badge>, accessor: (r) => r.forward_validation?.status },
  ], [t]);
  const item = detailQ.data?.alpha || null;
  return (
    <div className="space-y-3">
      <InfoNote tone="warn" icon={<Info size={13} />}>{t('alpha.primaryPendingNote')} {t('alpha.alphaNote')}</InfoNote>
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[230px]" placeholder={t('common.searchPlaceholder')} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={filters.status || ''} onChange={(e) => update({ status: e.target.value || null, offset: null })}>
            <option value="">{t('research.allStatuses')}</option>
            {Object.keys(data?.facets?.statuses || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.statuses[s]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={filters.family || ''} onChange={(e) => update({ family: e.target.value || null, offset: null })}>
            <option value="">{t('alpha.allFamilies')}</option>
            {Object.keys(data?.facets?.families || {}).map((f) => <option key={f} value={f}>{f} ({data.facets.families[f]})</option>)}
          </Select>
          <span className="text-[11px] text-muted ml-auto">PENDING_CONFIRMATION: {data?.facets?.primary_metric_statuses?.PENDING_CONFIRMATION ?? 0} · CONFIRMED: {data?.facets?.primary_metric_statuses?.CONFIRMED ?? 0}</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.empty')} /> : (
          <>
            <DataTable columns={columns} rows={data?.items || []} rowKey={(r) => r.alpha_id} onRowClick={(r) => { setAlphaId(r.alpha_id); update({ alpha: r.alpha_id }); }} loading={isLoading} maxHeight={560} />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <Drawer open={!!alphaId} onClose={() => { setAlphaId(null); update({ alpha: null }); }} title={`${t('alpha.candidateList')} · ${alphaId || ''}`} width={620}>
        {detailQ.isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
        {detailQ.error && <ErrorState error={detailQ.error} onRetry={() => detailQ.refetch()} />}
        {item && (
          <div className="space-y-3">
            <div className="flex items-center gap-2 flex-wrap"><StatusBadge status={item.status} /><Badge variant={item.primary_metric_status === 'CONFIRMED' ? 'ok' : 'warn'}>{item.primary_metric_status}</Badge><Badge variant="neutral">{item.family}</Badge></div>
            <div className="text-[13px] font-medium">{item.name}</div>
            {item.primary_metric_status !== 'CONFIRMED' && <InfoNote tone="warn">{t('alpha.primaryPendingNote')} — {item.primary_metric_selection?.reason}</InfoNote>}
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
              <KeyValue label={t('alpha.alphaId')} mono>{item.alpha_id}</KeyValue>
              <KeyValue label={t('research.version')} mono>{item.version}</KeyValue>
              <KeyValue label={t('alpha.primary')}>{item.primary_metric_status}</KeyValue>
              <KeyValue label={t('alpha.primarySignalId')} mono>{item.primary_signal_id || DASH}</KeyValue>
              <KeyValue label={t('alpha.primaryMetric')} mono>{item.primary_metric_selection?.primary_metric || DASH}</KeyValue>
              <KeyValue label={t('alpha.primaryHorizon')}>{item.primary_metric_selection?.primary_horizon ?? DASH}</KeyValue>
              <KeyValue label={t('alpha.rankIc')}>{fmtNum(item.rank_ic, 4)}</KeyValue>
              <KeyValue label={t('alpha.icir')}>{fmtNum(item.icir, 3)}</KeyValue>
              <KeyValue label={t('alpha.hacT')}>{fmtNum(item.hac_t, 2)}</KeyValue>
              <KeyValue label={t('alpha.annualReturn')}>{fmtPct(item.annual_return)}</KeyValue>
              <KeyValue label={t('alpha.sharpe')}>{fmtNum(item.sharpe, 2)}</KeyValue>
              <KeyValue label={t('common.maxDrawdown')}>{fmtPct(item.max_drawdown)}</KeyValue>
              <KeyValue label={t('alpha.expression')} className="col-span-2 md:col-span-3" mono>{item.factor_expression || DASH}</KeyValue>
              <KeyValue label={t('alpha.rationale')} className="col-span-2 md:col-span-3">{item.economic_rationale || DASH}</KeyValue>
              <KeyValue label={t('alpha.researchSource')} className="col-span-2 md:col-span-3">{item.research_source || DASH}</KeyValue>
              <KeyValue label={t('alpha.qualityGate')} className="col-span-2 md:col-span-3">{JSON.stringify(item.quality_gate)}</KeyValue>
              <KeyValue label={t('alpha.forwardPerf')} className="col-span-2 md:col-span-3">{JSON.stringify(item.forward_validation)}</KeyValue>
            </div>
            {item.events?.length > 0 && <div><div className="section-label mb-1">{t('alpha.events')}</div>{item.events.map((e: any, i: number) => <div key={i} className="text-[11.5px] flex gap-2 py-0.5"><span className="mono text-muted">{e.ts}</span><span className="mono">{e.event}</span><span className="text-muted">{e.from_status} → {e.to_status}</span></div>)}</div>}
            <JsonBlock value={item} maxHeight={240} />
          </div>
        )}
      </Drawer>
    </div>
  );
}

export function FactorComparePage() {
  const { lang, t } = useI18n();
  const theme = useChartTheme();
  const [sp] = [new URLSearchParams(window.location.search)];
  const ids = (sp.get('ids') || '').split(',').map((x) => x.trim()).filter(Boolean);
  const { data, isLoading, error, refetch } = useApiQuery<any>('factors-compare', '/factors/compare', { ids: ids.join(',') }, { enabled: ids.length >= 2 });
  const navigate = useNavigate();

  const heatmapOption = useMemo(() => {
    if (!data?.correlation) return null;
    const labels: string[] = data.correlation.labels;
    const matrix: (number | null)[][] = data.correlation.matrix;
    const values: [number, number, number][] = [];
    matrix.forEach((row, x) => row.forEach((v, y) => { if (typeof v === 'number' && Number.isFinite(v)) values.push([y, x, Number(v.toFixed(3))]); }));
    const items = values.map(([x, y, v]) => ({ value: [x, y, v], label: { color: Math.abs(v) > 0.55 ? '#ffffff' : '#0f172a' } }));
    return {
      animation: false,
      grid: { left: 132, right: 20, top: 20, bottom: 74 },
      tooltip: { ...baseTooltip(theme), formatter: (p: any) => { const val = Array.isArray(p.value) ? p.value : (p.value?.value || []); return `${labels[val[1]]} × ${labels[val[0]]}: ${Number(val[2]).toFixed(3)}`; } },
      xAxis: { type: 'category', data: labels, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, rotate: 30, interval: 0, hideOverlap: true } },
      yAxis: { type: 'category', data: labels, ...baseAxis(theme), splitLine: { show: false } },
      visualMap: { min: -1, max: 1, calculable: false, orient: 'horizontal', left: 'center', bottom: 4, itemWidth: 10, itemHeight: 120, textStyle: { color: theme.text, fontSize: 10 }, inRange: { color: [theme.palette[0], theme.surface, theme.palette[5]] }, text: ['+1', '-1'] },
      series: [{ type: 'heatmap', data: items, label: { show: true, fontSize: 10, formatter: (p: any) => { const val = Array.isArray(p.value) ? p.value : (p.value?.value || []); return Number(val[2]).toFixed(2); } }, emphasis: { itemStyle: { borderColor: theme.tooltipText, borderWidth: 1 } } }],
    };
  }, [data, theme]);

  const icOption = useMemo(() => {
    const rows = data?.ic_yearly_overlay || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 46, right: 12, top: 32, bottom: 26 },
      legend: { top: 0, right: 0, textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 12, itemHeight: 8 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (v == null ? DASH : Number(v).toFixed(4)) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.year), ...baseAxis(theme), splitLine: { show: false } },
      yAxis: { type: 'value', ...baseAxis(theme) },
      series: (data?.ids || []).map((id: string, i: number) => { const color = theme.palette[[0, 3, 2, 4, 5, 7, 8, 9][i % 8]]; return { name: id, type: 'line', showSymbol: true, symbolSize: 4, data: rows.map((r: any) => r[id]), lineStyle: { width: 1.8, color }, itemStyle: { color } }; }),
    };
  }, [data, theme]);

  if (ids.length < 2) {
    return <PageBody><PageHeader title={t('alpha.compareTitle')} subtitle={t('alpha.pickFactors')} /><Panel><EmptyState title={t('alpha.pickFactors')} action={<Button onClick={() => navigate('/alpha-library')}>{t('alpha.backToList')}</Button>} /></Panel></PageBody>;
  }
  if (isLoading) return <PageBody><PageHeader title={t('alpha.compareTitle')} /><LoadingPanel rows={7} /></PageBody>;
  if (error) return <PageBody><PageHeader title={t('alpha.compareTitle')} /><Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel></PageBody>;
  const metricKeys: { key: string; label: string; fmt: (v: any) => string }[] = [
    { key: 'family', label: t('alpha.family'), fmt: (v) => String(v ?? DASH) },
    { key: 'lifecycle', label: t('alpha.lifecycle'), fmt: (v) => String(v ?? DASH) },
    { key: 'rank_ic', label: t('alpha.rankIc'), fmt: (v) => fmtNum(v, 4) },
    { key: 'icir', label: t('alpha.icir'), fmt: (v) => fmtNum(v, 3) },
    { key: 'hac_t', label: t('alpha.hacT'), fmt: (v) => fmtNum(v, 2) },
    { key: 'coverage', label: t('alpha.coverage'), fmt: (v) => fmtPct(v, 1, false) },
    { key: 'turnover', label: t('alpha.turnover'), fmt: (v) => v != null ? `${fmtNum(v, 2)}x` : DASH },
    { key: 'correlation', label: t('alpha.correlation'), fmt: (v) => fmtNum(v, 2) },
    { key: 'quality_gate.bias_audit_overall', label: t('alpha.qualityGate'), fmt: (v) => String(v ?? DASH) },
  ];
  const getVal = (f: any, path: string) => path.split('.').reduce((a, k) => (a ? a[k] : undefined), f);
  return (
    <PageBody>
      <PageHeader
        title={t('alpha.compareTitle')}
        subtitle={`${data?.ids?.join(' · ')} · ${t('alpha.layer')}`}
        actions={<Button onClick={() => navigate('/alpha-library')}><Sigma size={13} /> {t('alpha.backToList')}</Button>}
      />
      <div className="space-y-3.5">
        <Panel title={t('common.details')} noPadding>
          <div className="overflow-auto">
            <table className="table-dense w-full">
              <thead><tr><th>{t('alpha.metric')}</th>{(data?.factors || []).map((f: any) => <th key={f.factor_id} className="text-right"><span className="mono">{f.factor_id}</span><div className="text-[10.5px] font-normal text-muted">{f.name}</div></th>)}</tr></thead>
              <tbody>
                {metricKeys.map((m) => (
                  <tr key={m.key}><td className="text-muted">{m.label}</td>{(data?.factors || []).map((f: any) => <td key={f.factor_id} className="num mono">{m.fmt(getVal(f, m.key))}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5 items-start">
          <Panel title={t('alpha.correlationHeatmap')} subtitle={localizeKnown(data?.correlation?.note, lang)} className="self-start">
            {heatmapOption ? <LazyChart option={heatmapOption} height={Math.max(280, ids.length * 46 + 124)} /> : <EmptyState title={t('common.noData')} />}
          </Panel>
          <div className="space-y-3.5">
            <Panel title={t('alpha.pairwise')} noPadding>
              <table className="table-dense w-full">
                <thead><tr><th>A</th><th>B</th><th className="text-right">{t('alpha.correlation')}</th><th className="text-right">{t('alpha.signalSimilarity')}</th></tr></thead>
                <tbody>{(data?.pairwise || []).map((p: any) => (
                  <tr key={`${p.a}-${p.b}`}><td className="mono">{p.a}</td><td className="mono">{p.b}</td><td className="num mono">{fmtNum(p.signal_corr, 4)}</td><td className="num mono">{fmtNum(p.signal_similarity, 4)}</td></tr>
                ))}</tbody>
              </table>
            </Panel>
            <Panel title={t('alpha.factorReturnCorr')}>
              <div className="py-1 text-center"><div className="text-[12px] font-medium text-ink">{t('alpha.unavailable')}</div><div className="text-[11px] text-muted mt-1 leading-4">{localizeKnown(data?.factor_return_correlation?.reason, lang)}</div></div>
            </Panel>
            <Panel title={t('alpha.topNOverlap')}>
              <div className="py-1 text-center"><div className="text-[12px] font-medium text-ink">{t('alpha.unavailable')}</div><div className="text-[11px] text-muted mt-1 leading-4">{localizeKnown(data?.top_n_overlap?.reason, lang)}</div></div>
            </Panel>
          </div>
        </div>
        <Panel title={t('alpha.yearlyIcOverlay')} subtitle={t('alpha.layer')}>
          {icOption ? <LazyChart option={icOption} height={240} /> : <EmptyState title={t('common.noData')} />}
        </Panel>
        <InfoNote>{t('alpha.signalSimilarity')}: {localizeKnown(data?.signal_similarity?.basis, lang)} · {t('alpha.correlation')}: {localizeKnown(data?.correlation?.kind, lang)} · {t('alpha.notForwardValidated')}</InfoNote>
      </div>
    </PageBody>
  );
}
