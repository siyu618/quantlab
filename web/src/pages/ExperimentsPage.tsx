import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowUpRight, GitCompareArrows, History, Search, ShieldCheck, Wallet, FlaskConical } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, LoadingPanel, Panel, Pagination, Segmented, Select, StatusBadge } from '../components/ui';
import { useI18n } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtDateTime, fmtInt, fmtNav, fmtNum, fmtPct, fmtPctAbs, shortRunId, toneClass } from '../lib/format';
import { localizeKnown } from '../lib/localize';

function formatMetricValue(key: string, v: unknown): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return DASH;
  if (/count|trades|days|n_|orders|holdings/i.test(key) || (Number.isInteger(v) && Math.abs(v) >= 1000)) return fmtInt(v);
  if (/turnover/i.test(key)) return fmtNum(v, 4);
  return fmtNum(v, 4);
}

export default function ExperimentsPage() {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const [params, update] = useUrlParams(['q', 'layer', 'strategy', 'data_version', 'offset']);
  const [qInput, setQInput] = useState(params.q || '');
  const qDeb = useDebounced(qInput, 250);
  const [selected, setSelected] = useState<string[]>([]);
  const limit = 30;
  const offset = Number(params.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('experiments', '/experiments', { q: qDeb || undefined, layer: params.layer || undefined, strategy: params.strategy || undefined, data_version: params.data_version || undefined, limit, offset }, { keepPrevious: true });
  const groups = data?.groups || {};
  const counts = groups.counts || {};
  const toggle = (id: string) => setSelected((cur) => cur.includes(id) ? cur.filter((x) => x !== id) : cur.length >= 6 ? cur : [...cur, id]);
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'select', header: '', width: 28, sortable: false, cell: (r) => <input type="checkbox" checked={selected.includes(r.run_id)} onChange={() => toggle(r.run_id)} onClick={(e) => e.stopPropagation()} aria-label={`select ${r.run_id}`} /> },
    { key: 'run_id', header: t('experiments.colRun'), cell: (r) => <span className="mono link block truncate max-w-[150px] text-[10px]" title={r.run_id}>{shortRunId(r.run_id, 14, 8)}</span>, accessor: (r) => r.run_id, width: 170 },
    { key: 'layer', header: t('experiments.colLayer'), cell: (r) => {
      const full = r.layer === 'HISTORICAL_VALIDATION' ? t('experiments.layerHistoricalValidation') : t('experiments.layerHistoricalExploratory');
      const short = r.layer === 'HISTORICAL_VALIDATION' ? t('experiments.layerValidationShort') : t('experiments.layerExploratoryShort');
      return <span title={full}><Badge variant={r.layer === 'HISTORICAL_VALIDATION' ? 'warn' : 'neutral'} className="mono text-[9.5px] px-1 whitespace-nowrap">{short}</Badge></span>;
    }, accessor: (r) => r.layer, width: 96 },
    { key: 'strategy', header: t('experiments.colStrategy'), cell: (r) => <span className="block truncate max-w-[86px] text-[11.5px]" title={`${r.strategy || ''}${r.top_n ? ` · top${r.top_n}` : ''}`}>{r.strategy || DASH}{r.top_n ? ` · top${r.top_n}` : ''}</span>, accessor: (r) => r.strategy, width: 106 },
    { key: 'window_version', header: t('experiments.colWindowVersion'), cell: (r) => (
      <div className="min-w-0 max-w-[126px]">
        <div className="mono text-[9.5px] whitespace-nowrap">{r.start_date || DASH}→{r.end_date || DASH}</div>
        <div className="mono text-[9px] text-muted whitespace-nowrap truncate" title={r.data_version || ''}>{r.data_version || DASH}</div>
      </div>
    ), accessor: (r) => `${r.start_date}-${r.end_date}`, width: 146 },
    { key: 'cum', header: t('experiments.colCum'), align: 'right', cell: (r) => <span className={`num ${toneClass(r.metrics?.cumulative_return)}`}>{fmtPct(r.metrics?.cumulative_return)}</span>, accessor: (r) => r.metrics?.cumulative_return, width: 82 },
    { key: 'sharpe', header: t('experiments.colSharpe'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.metrics?.sharpe, 2)}</span>, accessor: (r) => r.metrics?.sharpe, width: 74 },
    { key: 'mdd', header: t('experiments.colMdd'), align: 'right', cell: (r) => <span className="num text-muted">{fmtPctAbs(r.metrics?.max_drawdown)}</span>, accessor: (r) => r.metrics?.max_drawdown, width: 76 },
    { key: 'turnover', header: t('experiments.colTurnover'), align: 'right', cell: (r) => <span className="num">{fmtNum(r.metrics?.turnover, 1)}</span>, accessor: (r) => r.metrics?.turnover, width: 84 },
    { key: 'trades', header: t('experiments.colTrades'), align: 'right', cell: (r) => <span className="num">{r.metrics?.trade_count ?? DASH}</span>, accessor: (r) => r.metrics?.trade_count, width: 74 },
    { key: 'artifacts', header: t('experiments.colArtifacts'), align: 'right', cell: (r) => <span className="num">{r.n_artifacts ?? 0}</span>, accessor: (r) => r.n_artifacts, width: 66 },
  ], [t, selected]);

  const layerCards = [
    { key: 'historical_exploratory', label: t('experiments.layerHistoricalExploratory'), count: counts.historical_exploratory, icon: History, desc: t('experiments.historicalOnly'), onClick: () => update({ layer: 'HISTORICAL_EXPLORATORY', offset: null }) },
    { key: 'historical_validation', label: t('experiments.layerHistoricalValidation'), count: counts.historical_validation, icon: ShieldCheck, desc: t('experiments.layerValidationDesc'), onClick: () => update({ layer: 'HISTORICAL_VALIDATION', offset: null }) },
    { key: 'real_forward', label: t('experiments.layerRealForward'), count: DASH, icon: ArrowUpRight, desc: lang === 'zh' ? t('experiments.groupRealForwardDesc') : (groups.real_forward?.description || t('experiments.groupRealForwardDesc')), onClick: () => navigate('/forward') },
    { key: 'simulated_accounts', label: t('experiments.layerSimulatedAccounts'), count: DASH, icon: Wallet, desc: lang === 'zh' ? t('experiments.groupSimulatedDesc') : (groups.simulated_accounts?.description || t('experiments.groupSimulatedDesc')), onClick: () => navigate('/paper?tab=accounts&mode=HISTORICAL_REPLAY') },
  ];
  return (
    <PageBody>
      <PageHeader
        title={t('experiments.title')}
        subtitle={t('experiments.subtitle')}
        meta={<span>{t('common.readOnly')} · {t('common.nullHint')}</span>}
        actions={selected.length > 0 ? (
          <>
            <span className="text-[11.5px] text-muted">{selected.length}/6</span>
            <Button size="sm" variant="ghost" onClick={() => setSelected([])}>{t('alpha.clearSelection')}</Button>
            <Button size="sm" variant="primary" disabled={selected.length < 2} onClick={() => navigate(`/experiments/compare?ids=${selected.join(',')}`)}><GitCompareArrows size={12} /> {t('experiments.compareSelected')} ({selected.length})</Button>
          </>
        ) : undefined}
      />
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 mb-3.5">
        {layerCards.map((c) => (
          <button key={c.key} type="button" onClick={c.onClick} className={`panel p-3 text-left hover:border-brand transition-colors ${params.layer && ((c.key === 'historical_exploratory' && params.layer === 'HISTORICAL_EXPLORATORY') || (c.key === 'historical_validation' && params.layer === 'HISTORICAL_VALIDATION')) ? 'border-brand ring-1 ring-brand/30' : ''}`}>
            <div className="flex items-center justify-between"><span className="flex items-center gap-1.5 text-[12px] font-medium"><c.icon size={14} /> {c.label}</span><span className="mono text-[16px] font-semibold">{c.key.startsWith('historical') ? (c.count ?? DASH) : '→'}</span></div>
            <div className="text-[11px] text-muted mt-1 leading-4">{c.desc}</div>
          </button>
        ))}
      </div>
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[230px]" placeholder={`${t('experiments.runId')} / ${t('experiments.strategy')}`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <Select className="!h-7 !text-[12px]" value={params.layer || ''} onChange={(e) => update({ layer: e.target.value || null, offset: null })}>
            <option value="">{t('experiments.filterLayer')}</option>
            <option value="HISTORICAL_EXPLORATORY">{t('experiments.layerHistoricalExploratory')}</option>
            <option value="HISTORICAL_VALIDATION">{t('experiments.layerHistoricalValidation')}</option>
          </Select>
          <Select className="!h-7 !text-[12px]" value={params.strategy || ''} onChange={(e) => update({ strategy: e.target.value || null, offset: null })}>
            <option value="">{t('experiments.filterStrategy')}</option>
            {Object.keys(data?.facets?.strategies || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.strategies[s]})</option>)}
          </Select>
          <Select className="!h-7 !text-[12px]" value={params.data_version || ''} onChange={(e) => update({ data_version: e.target.value || null, offset: null })}>
            <option value="">{t('experiments.dataVersion')}: {t('common.all')}</option>
            {Object.keys(data?.facets?.data_versions || {}).map((s) => <option key={s} value={s}>{s} ({data.facets.data_versions[s]})</option>)}
          </Select>
          <span className="ml-auto text-[11px] text-muted">{t('experiments.pickTwo')}</span>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.run_id} onRowClick={(r) => navigate(`/experiments/${r.run_id}`)} loading={isLoading} maxHeight={620} fixed />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <div className="mt-3"><InfoNote>{localizeKnown(data?.note, lang)} · {t('experiments.historicalOnly')}</InfoNote></div>
    </PageBody>
  );
}

export function ExperimentComparePage() {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const theme = useChartTheme();
  const sp = new URLSearchParams(window.location.search);
  const ids = (sp.get('ids') || '').split(',').map((x) => x.trim()).filter(Boolean);
  const { data, isLoading, error, refetch } = useApiQuery<any>('experiments-compare', '/experiments/compare', { ids: ids.join(',') }, { enabled: ids.length >= 2 });
  const [diffOnly, setDiffOnly] = useState(true);
  const paramRows: any[] = data?.parameter_all || data?.parameter_diff || [];
  const diffParams = useMemo(
    () => paramRows.filter((p: any) => (typeof p.differs === 'boolean'
      ? p.differs
      : new Set((data?.runs || []).map((r: any) => JSON.stringify(p.values?.[r.run_id] ?? null))).size > 1)),
    [paramRows],
  );
  const navOption = useMemo(() => {
    if (!data?.nav) return null;
    const series: any[] = [];
    const runs = data.ids || [];
    const colorOrder = [0, 3, 2, 4, 5, 7, 8, 9];
    runs.forEach((rid: string, i: number) => {
      const pts = data.nav?.[rid]?.points || [];
      const color = theme.palette[colorOrder[i % colorOrder.length]];
      if (pts.length) series.push({ name: shortRunId(rid, 24, 8), type: 'line', showSymbol: false, data: pts.map((p: any) => p.nav), lineStyle: { width: 1.8, color }, itemStyle: { color } });
    });
    if (!series.length) return null;
    const first = runs[0];
    const pts = data.nav?.[first]?.points || [];
    return {
      animation: false,
      grid: { left: 56, right: 16, top: 44, bottom: 30 },
      legend: { top: 0, left: 0, right: 0, type: 'scroll', textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 14, itemHeight: 8 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (v == null ? DASH : fmtNav(v)) },
      xAxis: { type: 'category', data: pts.map((p: any) => p.date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', scale: true, ...baseAxis(theme) },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 12, bottom: 2, textStyle: { color: theme.text, fontSize: 10 } }],
      series,
    };
  }, [data, theme]);

  if (ids.length < 2) {
    return <PageBody><PageHeader title={t('experiments.compareTitle')} subtitle={t('experiments.pickTwo')} /><Panel><EmptyState title={t('experiments.pickTwo')} action={<Button onClick={() => navigate('/experiments')}>{t('common.back')}</Button>} /></Panel></PageBody>;
  }
  if (isLoading) return <PageBody><PageHeader title={t('experiments.compareTitle')} /><LoadingPanel rows={9} /></PageBody>;
  if (error) return <PageBody><PageHeader title={t('experiments.compareTitle')} /><Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel></PageBody>;
  const runs = data?.runs || [];
  const shownParams = diffOnly ? diffParams : paramRows;
  const same = data?.window_diff?.same_window;
  const sameDef = data?.definition_diff?.same_strategy;
  const sameDv = data?.definition_diff?.same_data_version;
  return (
    <PageBody>
      <PageHeader
        title={t('experiments.compareTitle')}
        subtitle={ids.join(' · ')}
        meta={<><Badge variant={data?.comparable ? 'ok' : 'warn'}>{data?.comparable ? t('experiments.comparable') : t('experiments.notComparable')}</Badge><span>{same ? t('experiments.windowSame') : t('experiments.windowDiffers')}</span><span>·</span><span>{sameDef ? t('experiments.strategySame') : t('experiments.strategyDiffers')}</span><span>·</span><span>{sameDv ? t('experiments.dataVersionSame') : t('experiments.dataVersionDiffers')}</span></>}
        actions={<Button onClick={() => navigate('/experiments')}>{t('common.back')}</Button>}
      />
      <div className="space-y-3.5">
        {(data?.warnings || []).length > 0 && <InfoNote tone="warn"><div className="font-semibold mb-0.5">{t('experiments.warnings')}</div>{data.warnings.map((w: string) => <div key={w}>• {localizeKnown(w, lang)}</div>)}</InfoNote>}
        {navOption ? <Panel title={t('experiments.navCompare')} subtitle={localizeKnown(data?.nav?.[ids[0]]?.normalization, lang)}><LazyChart option={navOption} height={300} /></Panel> : <Panel title={t('experiments.navCompare')}><EmptyState title={t('common.noData')} /></Panel>}
        <Panel title={t('experiments.definitionDiff')} noPadding>
          <div className="overflow-auto">
            <table className="table-dense w-full">
              <thead><tr><th>{t('alpha.metric')}</th>{runs.map((r: any) => <th key={r.run_id} className="text-right mono" title={r.run_id}>{shortRunId(r.run_id, 22, 8)}</th>)}</tr></thead>
              <tbody>
                <tr><td className="text-muted">{t('experiments.layer')}</td>{runs.map((r: any) => <td key={r.run_id} className="num"><Badge variant={r.layer === 'HISTORICAL_VALIDATION' ? 'warn' : 'neutral'}>{r.layer}</Badge></td>)}</tr>
                <tr><td className="text-muted">{t('experiments.window')}</td>{runs.map((r: any) => <td key={r.run_id} className="num mono text-[11px]">{r.start_date} → {r.end_date}</td>)}</tr>
                <tr><td className="text-muted">{t('experiments.dataVersion')}</td>{runs.map((r: any) => <td key={r.run_id} className="num mono text-[11px]">{r.data_version}</td>)}</tr>
                <tr><td className="text-muted">{t('experiments.strategy')}</td>{runs.map((r: any) => <td key={r.run_id} className="num mono">{r.strategy || DASH}</td>)}</tr>
                <tr><td className="text-muted">{t('experiments.topN')}</td>{runs.map((r: any) => <td key={r.run_id} className="num">{r.top_n ?? DASH}</td>)}</tr>
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title={t('experiments.metricDiff')} noPadding>
          <div className="overflow-auto">
            <table className="table-dense w-full">
              <thead><tr><th>{t('alpha.metric')}</th>{runs.map((r: any) => <th key={r.run_id} className="text-right mono" title={r.run_id}>{shortRunId(r.run_id, 22, 8)}</th>)}</tr></thead>
              <tbody>
                {(data?.metric_diff || []).map((m: any) => (
                  <tr key={m.metric}><td className="text-muted mono">{m.metric}</td>{runs.map((r: any) => <td key={r.run_id} className={`num mono ${toneClass(typeof m.values?.[r.run_id] === 'number' ? m.values[r.run_id] : null)}`}>{formatMetricValue(m.metric, m.values?.[r.run_id])}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel
          title={t('experiments.paramDiff')}
          noPadding
          actions={paramRows.length > 0 ? (
            <Segmented
              size="sm"
              value={diffOnly ? 'diff' : 'all'}
              onChange={(v) => setDiffOnly(v === 'diff')}
              options={[
                { value: 'diff', label: t('experiments.onlyDiff', { n: diffParams.length }) },
                { value: 'all', label: t('experiments.showAllParams', { n: paramRows.length }) },
              ]}
            />
          ) : undefined}
        >
          {paramRows.length === 0 ? <EmptyState title={t('common.noData')} /> : shownParams.length === 0 ? (
            <EmptyState title={t('experiments.noDiffParams')} hint={t('experiments.showAllParams', { n: paramRows.length })} />
          ) : (
            <div className="overflow-auto">
              <table className="table-dense w-full">
                <thead><tr><th>{t('alpha.parameters')}</th>{runs.map((r: any) => <th key={r.run_id} className="text-right mono" title={r.run_id}>{shortRunId(r.run_id, 22, 8)}</th>)}</tr></thead>
                <tbody>
                  {shownParams.map((p: any) => (
                    <tr key={p.key}><td className="mono">{p.key}</td>{runs.map((r: any) => <td key={r.run_id} className="num mono text-[11px]">{p.values?.[r.run_id] === null || p.values?.[r.run_id] === undefined ? DASH : typeof p.values?.[r.run_id] === 'object' ? JSON.stringify(p.values[r.run_id]) : String(p.values?.[r.run_id])}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <Panel title={t('experiments.artifactList')} noPadding>
          <div className="overflow-auto">
            <table className="table-dense w-full">
              <thead><tr><th>{t('alpha.metric')}</th>{runs.map((r: any) => <th key={r.run_id} title={r.run_id}>{shortRunId(r.run_id, 22, 8)}</th>)}</tr></thead>
              <tbody>
                {['metrics.json', 'config.json', 'nav.parquet', 'orders.parquet', 'trades.parquet', 'summary.md', 'report.html', 'data_quality.json'].map((fn) => (
                  <tr key={fn}><td className="mono text-[11px]">{fn}</td>
                    {runs.map((r: any) => {
                      const f = (data?.artifacts?.[r.run_id]?.files || []).find((x: any) => x.name === fn);
                      return <td key={r.run_id} className="text-center">{f ? <Badge variant="ok">✓ {f.size_bytes ? `${Math.round(f.size_bytes / 1024)}KB` : ''}</Badge> : <span className="text-muted">—</span>}</td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <InfoNote>{localizeKnown(data?.note, lang)}</InfoNote>
      </div>
    </PageBody>
  );
}

export function ExperimentDetailPage() {
  const { lang, t } = useI18n();
  const navigate = useNavigate();
  const theme = useChartTheme();
  const runId = window.location.pathname.split('/').filter(Boolean).pop() || '';
  const { data, isLoading, error, refetch } = useApiQuery<any>(`experiment-${runId}`, `/experiments/${runId}`);
  const e = data?.experiment;
  const nav = data?.nav;
  const navOption = useMemo(() => {
    const pts = nav?.points || [];
    if (!pts.length) return null;
    return {
      animation: false,
      grid: { left: 56, right: 16, top: 40, bottom: 28 },
      legend: { top: 0, right: 0, textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 14, itemHeight: 8 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (v == null ? DASH : fmtNav(v)) },
      xAxis: { type: 'category', boundaryGap: false, data: pts.map((p: any) => p.date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', scale: true, ...baseAxis(theme) },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 12, bottom: 2, textStyle: { color: theme.text, fontSize: 10 } }],
      series: [
        { name: t('experiments.navSeries'), type: 'line', showSymbol: false, data: pts.map((p: any) => p.nav), lineStyle: { width: 2, color: theme.brand }, itemStyle: { color: theme.brand } },
        { name: t('experiments.ewBenchmark'), type: 'line', showSymbol: false, data: pts.map((p: any) => p.benchmark_ew_nav), lineStyle: { width: 1.3, type: 'dashed', color: theme.palette[4] }, itemStyle: { color: theme.palette[4] } },
        { name: t('experiments.indexBenchmark'), type: 'line', showSymbol: false, data: pts.map((p: any) => p.benchmark_index_nav), lineStyle: { width: 1.3, type: 'dashed', color: theme.palette[5] }, itemStyle: { color: theme.palette[5] } },
      ],
    };
  }, [nav, theme]);
  if (isLoading) return <PageBody><LoadingPanel rows={9} /></PageBody>;
  if (error) return <PageBody><Panel><ErrorState error={error} onRetry={() => refetch()} /><div className="p-3"><Button onClick={() => navigate('/experiments')}>{t('common.back')}</Button></div></Panel></PageBody>;
  if (!e) return <PageBody><EmptyState title={t('errors.notFound')} action={<Button onClick={() => navigate('/experiments')}>{t('common.back')}</Button>} /></PageBody>;
  const m = e.metrics || {};
  const full = data.metrics_full || {};
  return (
    <PageBody>
      <PageHeader
        title={<span className="flex items-center gap-2 flex-wrap"><span className="mono">{e.run_id}</span><Badge variant={e.layer === 'HISTORICAL_VALIDATION' ? 'warn' : 'neutral'}>{e.layer}</Badge><Badge variant="neutral">{e.strategy || DASH}{e.top_n ? ` · top${e.top_n}` : ''}</Badge></span>}
        subtitle={`${e.start_date || DASH} → ${e.end_date || DASH} · ${t('experiments.dataVersion')} ${e.data_version || DASH} · ${localizeKnown(e.layer_note, lang) || ''}`}
        actions={<Button onClick={() => navigate('/experiments')}>{t('common.back')}</Button>}
      />
      <div className="space-y-3.5">
        {e.layer === 'HISTORICAL_EXPLORATORY' && <InfoNote tone="muted">{t('experiments.historicalOnly')}</InfoNote>}
        <section className="panel grid grid-cols-2 md:grid-cols-4 min-[1321px]:grid-cols-8 divide-x divide-y min-[1321px]:divide-y-0 divide-border">
          <KeyValue label={t('experiments.cumReturn')} className="p-3"><span className={`num text-[16px] font-semibold ${toneClass(m.cumulative_return)}`}>{fmtPct(m.cumulative_return)}</span></KeyValue>
          <KeyValue label={t('experiments.annualReturn')} className="p-3"><span className={`mono text-[13px] ${toneClass(m.annualized_return)}`}>{fmtPct(m.annualized_return)}</span></KeyValue>
          <KeyValue label={t('experiments.sharpe')} className="p-3"><span className="mono">{fmtNum(m.sharpe, 2)}</span></KeyValue>
          <KeyValue label={t('experiments.maxDrawdown')} className="p-3"><span className="mono">{fmtPctAbs(m.max_drawdown)}</span></KeyValue>
          <KeyValue label={t('common.nav')} className="p-3"><span className="mono">{fmtNum(m.final_nav, 4)}</span></KeyValue>
          <KeyValue label={t('experiments.turnover')} className="p-3"><span className="mono">{fmtNum(m.turnover, 1)}</span></KeyValue>
          <KeyValue label={t('experiments.trades')} className="p-3"><span className="mono">{m.trade_count ?? DASH}</span></KeyValue>
          <KeyValue label={t('experiments.costs')} className="p-3"><span className="mono">{fmtNum(m.total_costs, 2)}</span></KeyValue>
        </section>
        <Panel title={t('experiments.navCompare')} subtitle={localizeKnown(nav?.normalization, lang)}>
          {navOption ? <LazyChart option={navOption} height={300} /> : <EmptyState title={t('common.noData')} />}
        </Panel>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
          <Panel title={t('experiments.fullMetrics')}>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
              {Object.entries(full.strategy || {}).map(([k, v]) => (
                <KeyValue key={k} label={k}><span className="mono text-[11.5px] break-all">{typeof v === 'number' ? formatMetricValue(k, v) : typeof v === 'object' && v !== null ? JSON.stringify(v).slice(0, 90) : (v === null || v === undefined ? DASH : String(v))}</span></KeyValue>
              ))}
            </div>
          </Panel>
          <div className="space-y-3.5">
            <Panel title={t('experiments.benchmarkComparison')}>
              <JsonBlock value={{ benchmark_metrics: full.benchmark_metrics, comparison: full.comparison }} maxHeight={240} />
            </Panel>
            <Panel title={t('experiments.artifacts')} noPadding>
              <table className="table-dense w-full">
                <thead><tr><th>{t('experiments.fileCol')}</th><th className="text-right">{t('operations.size')}</th></tr></thead>
                <tbody>{(e.artifacts || []).map((a: any) => <tr key={a.name}><td className="mono">{a.name}</td><td className="num">{a.size_bytes ? `${Math.round(a.size_bytes / 1024)} KB` : DASH}</td></tr>)}</tbody>
              </table>
            </Panel>
          </div>
        </div>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
          <Panel title={t('experiments.config')}><JsonBlock value={e.config || {}} maxHeight={320} /></Panel>
          <Panel title={t('experiments.dataQuality')}>{data.data_quality ? <JsonBlock value={data.data_quality} maxHeight={320} /> : <EmptyState title={t('common.noData')} />}</Panel>
        </div>
        {data.summary_markdown && <Panel title={t('experiments.summaryMd')}><pre className="whitespace-pre-wrap text-[11.5px] leading-5 text-muted font-sans">{data.summary_markdown}</pre></Panel>}
        <Panel title={t('experiments.hashesLineage')}><div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
          <KeyValue label={t('experiments.configHash')} mono>{e.config_hash || DASH}</KeyValue>
          <KeyValue label={t('experiments.inputHash')} mono>{e.input_hash || DASH}</KeyValue>
          <KeyValue label={t('experiments.createdAt')} mono>{fmtDateTime(e.created_at)}</KeyValue>
          <KeyValue label={t('experiments.artifactsAvailable')}>{String(e.artifacts_available)}</KeyValue>
        </div></Panel>
      </div>
    </PageBody>
  );
}
