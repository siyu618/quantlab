import { useEffect, useMemo, useState } from 'react';
import { Activity, BarChart3, Filter, LineChart, Search, ShieldCheck } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { ForwardTracksPanel } from '../components/OpsPanels';
import { Badge, Button, Drawer, EmptyState, ErrorState, InfoNote, Input, KeyValue, Kpi, LoadingPanel, Panel, Pagination, Select, StatusBadge, Tabs, ToneValue } from '../components/ui';
import { useI18n } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtDate, fmtDateTime, fmtHash, fmtPct, fmtSignedMoney, isNum } from '../lib/format';
import { localizeKnown } from '../lib/localize';

const PROOF_KEYS: Record<string, string> = {
  LEGACY_V1: 'forward.proofV1Desc',
  LEGACY_V2: 'forward.proofV2Desc',
  PERSISTENCE_CONFIRMED_V3: 'forward.proofV3Desc',
};

export default function ForwardPage() {
  const { lang, t } = useI18n();
  const theme = useChartTheme();
  const [urlParams, updateUrl] = useUrlParams(['tab', 'provenance', 'strategy', 'status', 'q', 'offset', 'obs']);
  const tab = urlParams.tab === 'observations' ? 'observations' : 'charts';
  const provenance = urlParams.provenance || '';
  const strategy = urlParams.strategy || '';
  const status = urlParams.status || '';
  const offset = Math.max(0, Number(urlParams.offset || 0) || 0);
  const obsId = urlParams.obs || null;
  const [qInput, setQInput] = useState(urlParams.q || '');
  useEffect(() => { setQInput(urlParams.q || ''); }, [urlParams.q]);
  const qDeb = useDebounced(qInput, 250);
  const setTab = (v: string) => updateUrl({ tab: v === 'charts' ? null : v });
  const setProvenance = (v: string) => updateUrl({ provenance: v || null, offset: null });
  const setStrategy = (v: string) => updateUrl({ strategy: v || null, offset: null });
  const setStatus = (v: string) => updateUrl({ status: v || null, offset: null });
  const setOffset = (o: number) => updateUrl({ offset: o ? String(o) : null });
  const setObsId = (id: string | null) => updateUrl({ obs: id || null });

  const sumQ = useApiQuery<any>('forward-summary', '/forward');
  const perfQ = useApiQuery<any>('forward-performance', '/forward/performance');
  const obsQ = useApiQuery<any>('forward-obs', '/forward/observations', { provenance: provenance || undefined, strategy_id: strategy || undefined, status: status || undefined, q: qDeb || undefined, limit: 50, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`forward-obs-${obsId}`, `/forward/observations/${obsId}`, undefined, { enabled: !!obsId });

  const m = sumQ.data?.metrics || {};
  const series = perfQ.data?.series || {};
  const cross = perfQ.data?.cross_section || {};
  const strategies = sumQ.data?.strategies || [];

  const dailyOption = useMemo(() => {
    const rows = series.daily_new_predictions || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 36, right: 12, top: 30, bottom: 26 },
      legend: { top: 0, right: 0, textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 12, itemHeight: 8 },
      tooltip: { ...baseTooltip(theme) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', minInterval: 1, ...baseAxis(theme) },
      series: [
        { name: t('forward.trueProspective'), type: 'bar', stack: 'a', barMaxWidth: 22, data: rows.map((r: any) => r.true_prospective), itemStyle: { color: theme.brand } },
        { name: t('forward.backfilledLabel'), type: 'bar', stack: 'a', barMaxWidth: 22, data: rows.map((r: any) => r.backfilled), itemStyle: { color: theme.palette[6] } },
      ],
    };
  }, [series, theme, t]);

  const cumOption = useMemo(() => {
    const rows = series.cumulative_valid_observations || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 36, right: 12, top: 20, bottom: 26 },
      tooltip: { ...baseTooltip(theme) },
      xAxis: { type: 'category', boundaryGap: false, data: rows.map((r: any) => r.date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', minInterval: 1, ...baseAxis(theme) },
      series: [{ name: t('forward.cumulativeValid'), type: 'line', step: 'end', showSymbol: true, symbolSize: 5, data: rows.map((r: any) => r.cumulative_valid_observations), lineStyle: { width: 2, color: theme.brand }, itemStyle: { color: theme.brand }, areaStyle: { color: theme.brand, opacity: 0.08 } }],
    };
  }, [series, theme, t]);

  const curveOption = useMemo(() => {
    const rows = series.forward_return_curve || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 52, right: 12, top: 20, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtPct(v) : DASH) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.date), ...baseAxis(theme), splitLine: { show: false } },
      yAxis: { type: 'value', ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v * 100).toFixed(2)}%` } },
      series: [{ name: t('forward.forwardCurve'), type: 'line', showSymbol: true, symbolSize: 5, data: rows.map((r: any) => r.cumulative_mean_return), lineStyle: { width: 2, color: theme.brand }, itemStyle: { color: brandColor(theme) }, areaStyle: { color: theme.brand, opacity: 0.08 } }],
    };
  }, [series, theme, t]);

  const rollingIcOption = useMemo(() => {
    const rows = series.rolling_rank_ic || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 44, right: 12, top: 20, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? v.toFixed(4) : DASH) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', ...baseAxis(theme) },
      series: [
        { name: 'Rank IC', type: 'bar', barMaxWidth: 14, data: rows.map((r: any) => r.rank_ic), itemStyle: { color: (p: any) => (p.value >= 0 ? theme.up : theme.down) } },
        { name: 'Rolling 20', type: 'line', showSymbol: false, data: rows.map((r: any) => r.rolling_20), lineStyle: { width: 1.5, color: brandColor(theme) } },
      ],
    };
  }, [series, theme]);

  const decayOption = useMemo(() => {
    const rows = series.ic_decay || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 44, right: 12, top: 20, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? v.toFixed(4) : DASH) },
      xAxis: { type: 'category', data: rows.map((r: any) => `${r.horizon}d`), ...baseAxis(theme), splitLine: { show: false } },
      yAxis: { type: 'value', ...baseAxis(theme) },
      series: [{ name: 'Rank IC', type: 'line', showSymbol: true, data: rows.map((r: any) => r.rank_ic), lineStyle: { width: 2, color: brandColor(theme) }, areaStyle: { color: theme.brand, opacity: 0.08 } }],
    };
  }, [series, theme]);

  const hitOption = useMemo(() => {
    const rows = series.hit_rate || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 44, right: 12, top: 20, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtPct(v, 1, false) : DASH) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', min: 0, max: 1, ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
      series: [{ name: t('forward.hitRate'), type: 'line', showSymbol: true, data: rows.map((r: any) => r.hit_rate), lineStyle: { width: 2, color: brandColor(theme) } }],
    };
  }, [series, theme, t]);

  const stabilityOption = useMemo(() => {
    const rows = series.signal_stability || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 44, right: 12, top: 20, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? v.toFixed(3) : DASH) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.date), ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', min: 0, max: 1, ...baseAxis(theme) },
      series: [{ name: t('forward.stability'), type: 'line', showSymbol: true, data: rows.map((r: any) => r.rank_stability), lineStyle: { width: 2, color: brandColor(theme) } }],
    };
  }, [series, theme, t]);

  const distOption = useMemo(() => {
    const rows = series.prediction_return_distribution || [];
    if (!rows.length) return null;
    return {
      animation: false,
      grid: { left: 44, right: 12, top: 20, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtPct(v) : DASH) },
      xAxis: { type: 'category', data: rows.map((r: any) => r.strategy_id || r.observation_id), ...baseAxis(theme), splitLine: { show: false } },
      yAxis: { type: 'value', ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v * 100).toFixed(1)}%` } },
      series: [{ name: 'Return', type: 'bar', barMaxWidth: 28, data: rows.map((r: any) => ({ value: r.realized_return, itemStyle: { color: (r.realized_return ?? 0) >= 0 ? theme.up : theme.down } })) }],
    };
  }, [series, theme]);

  const columns = useMemo<DataColumn<any>[]>(() => [
    { key: 'observation_id', header: t('forward.obsId'), width: 180, cell: (r) => <span className="mono link block truncate max-w-[176px]" title={r.observation_id}>{r.observation_id}</span>, accessor: (r) => r.observation_id },
    { key: 'strategy_id', header: t('paper.strategy'), width: 120, cell: (r) => <span className="font-medium block truncate max-w-[116px]" title={r.strategy_id}>{r.strategy_id}</span>, accessor: (r) => r.strategy_id },
    { key: 'signal_date', header: t('forward.signalDate'), width: 84, cell: (r) => <span className="mono whitespace-nowrap">{r.signal_date}</span>, accessor: (r) => r.signal_date },
    { key: 'target_execution_date', header: t('paper.targetDate'), width: 84, cell: (r) => <span className="mono whitespace-nowrap">{r.target_execution_date}</span>, accessor: (r) => r.target_execution_date },
    { key: 'provenance', header: t('forward.provenance'), width: 104, cell: (r) => <Badge variant={r.provenance === 'TRUE_PROSPECTIVE' ? 'blue' : r.provenance === 'BACKFILLED' ? 'neutral' : 'warn'}>{r.provenance}</Badge>, accessor: (r) => r.provenance },
    { key: 'proof_grade', header: t('forward.proofGrade'), width: 128, cell: (r) => <span className="mono text-[11px] whitespace-nowrap">{r.proof_grade}</span>, accessor: (r) => r.proof_grade },
    { key: 'evaluation_status', header: t('forward.evalStatus'), width: 96, cell: (r) => <StatusBadge status={r.evaluation_status} />, accessor: (r) => r.evaluation_status },
    { key: 'realized_return', header: t('forward.realizedReturn'), align: 'right', width: 74, cell: (r) => <ToneValue v={r.realized_return} />, accessor: (r) => r.realized_return },
    { key: 'data_cutoff', header: t('forward.dataCutoff'), width: 84, cell: (r) => <span className="mono whitespace-nowrap">{r.data_cutoff || DASH}</span>, accessor: (r) => r.data_cutoff },
    { key: 'generated_at', header: t('forward.generatedAt'), width: 112, cell: (r) => <span className="mono text-[10.5px] whitespace-nowrap">{fmtDateTime(r.generated_at)}</span>, accessor: (r) => r.generated_at },
    { key: 'persistence_confirmed_at', header: t('forward.persistedAt'), width: 112, cell: (r) => <span className="mono text-[10.5px] whitespace-nowrap">{r.persistence_confirmed_at ? fmtDateTime(r.persistence_confirmed_at) : DASH}</span>, accessor: (r) => r.persistence_confirmed_at },
    { key: 'content_hash', header: t('forward.contentHash'), width: 90, cell: (r) => <span className="mono text-[11px]" title={r.content_hash}>{fmtHash(r.content_hash)}</span>, accessor: (r) => r.content_hash },
  ], [t]);

  if (sumQ.isLoading) return <PageBody><PageHeader title={t('forward.title')} subtitle={t('forward.subtitle')} /><LoadingPanel rows={7} /></PageBody>;
  if (sumQ.error) return <PageBody><PageHeader title={t('forward.title')} subtitle={t('forward.subtitle')} /><Panel><ErrorState error={sumQ.error} onRetry={() => sumQ.refetch()} /></Panel></PageBody>;

  const sep = sumQ.data?.separation || {};
  return (
    <PageBody>
      <PageHeader
        title={t('forward.title')}
        subtitle={t('forward.subtitle')}
        meta={<><span>{t('common.dataVersion')}: <span className="mono text-ink">{sumQ.data?.data_version || DASH}</span></span><span>·</span><span>{t('common.asOf')}: <span className="mono text-ink">{sumQ.data?.as_of || DASH}</span></span><span>·</span><span>{t('common.readOnly')}</span></>}
      />
      <div className="space-y-3.5">
        <InfoNote tone="blue" icon={<ShieldCheck size={13} />}>{t('forward.legitRule')} {t('forward.separationNote')}</InfoNote>
        <ForwardTracksPanel tracks={sumQ.data?.tracks} />
        <section className="panel grid grid-cols-2 md:grid-cols-4 min-[1321px]:grid-cols-8 divide-x divide-y min-[1321px]:divide-y-0 divide-border">
          <Kpi label={t('forward.truePredictions')} value={<span className="text-left">{m.true_predictions ?? DASH}</span>} sub={`${t('forward.evalRecords')}: ${m.evaluation_records ?? DASH}`} />
          <Kpi label={t('forward.validEvals')} value={<span className="text-left">{m.valid_realized_returns ?? DASH}</span>} sub={`${t('forward.insufficient')}: ${m.insufficient_data ?? DASH}`} />
          <Kpi label={t('forward.independentDays')} value={<span className="text-left">{m.independent_observation_days ?? DASH}</span>} sub={`${t('forward.backfilled')}: ${m.backfilled ?? DASH}`} />
          <Kpi label={t('forward.pending')} value={<span className="text-left">{m.pending ?? DASH}</span>} sub={`${t('forward.waitingData')}: ${m.waiting_for_data ?? DASH} · ${t('forward.failed')}: ${m.failed ?? DASH}`} />
          <Kpi label={t('forward.missed')} value={<span className="text-left">{m.missed ?? DASH}</span>} sub={`${t('forward.invalid')}: ${m.invalid ?? DASH}`} />
          <Kpi label={t('forward.insufficient')} value={<span className="text-left">{m.insufficient_data ?? DASH}</span>} sub={`${t('forward.legacyEval')}: ${m.legacy_insufficient_data_evaluations ?? DASH}`} />
          <Kpi label={t('forward.earliestObs')} value={<span className="text-left mono text-[16px]">{fmtDate(m.earliest_real_observation_date)}</span>} sub={`${t('paper.targetDate')}: ${fmtDate(m.earliest_target_execution_date)}`} />
          <Kpi label={t('forward.latestPred')} value={<span className="text-left mono text-[16px]">{fmtDate(m.latest_prediction_date)}</span>} sub={`${t('forward.observations')}: ${m.predictions_total ?? DASH}`} />
        </section>
        <InfoNote tone="muted">{t('forward.sampleWarning')} {m.pending > 0 ? t('forward.pendingNote') : ''}</InfoNote>

        <div className="grid grid-cols-1 xl:grid-cols-3 gap-3.5">
          <Panel className="xl:col-span-2" title={t('forward.separationTitle')} subtitle={t('forward.v1v2v3')}>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="border border-border rounded-md p-3">
                <div className="flex items-center gap-2 mb-1"><Badge variant="blue">SIGNAL OBSERVATION</Badge><span className="mono text-[11px] text-muted">{sep.signal_observation?.source}</span></div>
                <div className="text-[12px] text-muted leading-5">{t('forward.sepSignalDesc')}</div>
                <div className="text-[11.5px] mt-1.5">{t('forward.observations')}: <span className="mono font-medium">{sep.signal_observation?.count ?? DASH}</span></div>
              </div>
              <div className="border border-border rounded-md p-3">
                <div className="flex items-center gap-2 mb-1"><Badge variant="neutral">CONTINUOUS PAPER ACCOUNT</Badge><span className="mono text-[11px] text-muted">{sep.continuous_paper_account?.source}</span></div>
                <div className="text-[12px] text-muted leading-5">{t('forward.sepPaperDesc')}</div>
                <div className="text-[11.5px] mt-1.5">{t('paper.title')}: <span className="link cursor-pointer" onClick={() => { window.location.href = '/paper'; }}>{t('nav.paper')}</span></div>
              </div>
            </div>
            <div className="flex items-center gap-2 flex-wrap mt-3">
              <span className="text-[11.5px] text-muted">{t('forward.v1v2v3')}:</span>
              {Object.entries(m.proof_grade_counts || {}).map(([g, n]) => <Badge key={g} variant={g === 'PERSISTENCE_CONFIRMED_V3' ? 'ok' : g === 'INVALID' ? 'danger' : 'neutral'} className="font-mono">{g}: {String(n)}</Badge>)}
              {Object.entries(m.by_provenance || {}).map(([g, n]) => <Badge key={g} variant={g === 'TRUE_PROSPECTIVE' ? 'blue' : 'neutral'} className="font-mono">{g}: {String(n)}</Badge>)}
            </div>
            <div className="text-[11px] text-muted mt-2 space-y-0.5">
              {Object.entries(sep.proof_versions || {}).map(([k, v]) => (
                <div key={k}><span className="mono text-ink">{k}</span>: {PROOF_KEYS[k] ? t(PROOF_KEYS[k]) : (lang === 'zh' ? localizeKnown(String(v), lang) : String(v))}</div>
              ))}
            </div>
          </Panel>
          <Panel title={t('forward.insights')}>
            <div className="space-y-2 text-[12px]">
              <div className="flex justify-between"><span className="text-muted">{t('forward.truePredictions')}</span><span className="mono font-medium">{m.true_predictions ?? DASH}</span></div>
              <div className="flex justify-between"><span className="text-muted">{t('forward.validEvals')}</span><span className="mono font-medium">{m.valid_realized_returns ?? DASH}</span></div>
              <div className="flex justify-between"><span className="text-muted">{t('forward.independentDays')}</span><span className="mono font-medium">{m.independent_observation_days ?? DASH}</span></div>
              <div className="flex justify-between"><span className="text-muted">{t('forward.pending')}</span><span className="mono font-medium">{m.pending ?? DASH}</span></div>
              <div className="flex justify-between"><span className="text-muted">{t('forward.insufficient')}</span><span className="mono font-medium">{m.insufficient_data ?? DASH}</span></div>
              <div className="flex justify-between"><span className="text-muted">{t('forward.duplicateConflicts')}</span><span className="mono font-medium">{m.duplicate_conflicts ?? DASH}</span></div>
              <div className="flex justify-between"><span className="text-muted">{t('forward.annualizedMetrics')}</span><span className="mono font-medium">{m.annualized_metrics_available ? t('forward.available') : 'N/A'}</span></div>
              {strategies.length > 0 && (
                <div className="pt-2 border-t border-border">
                  <div className="section-label mb-1">{t('paper.strategy')}</div>
                  {strategies.slice(0, 8).map((s: any) => (
                    <div key={s.strategy_id} className="flex justify-between py-0.5"><span className="truncate">{s.strategy_id}</span><span className="mono text-muted">{s.n_observations}</span></div>
                  ))}
                </div>
              )}
            </div>
          </Panel>
        </div>

        <Tabs value={tab} onChange={setTab} items={[{ key: 'charts', label: t('forward.insights'), icon: <BarChart3 size={13} /> }, { key: 'observations', label: t('forward.observations'), icon: <Activity size={13} /> }]} />

        {tab === 'charts' && (
          <div className="space-y-3.5">
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
              <Panel title={t('forward.dailyNew')} subtitle={t('forward.truePredictions') + ' vs ' + t('forward.backfilledLabel')}>
                {dailyOption ? <LazyChart option={dailyOption} height={210} /> : <EmptyState title={t('common.noData')} />}
              </Panel>
              <Panel title={t('forward.cumulativeValid')} subtitle={t('forward.validEvals')}>
                {cumOption ? <LazyChart option={cumOption} height={210} /> : <EmptyState title={t('common.noData')} />}
              </Panel>
              <Panel title={t('forward.forwardCurve')} subtitle={t('forward.validEvals')}>
                {curveOption ? <LazyChart option={curveOption} height={210} /> : <EmptyState title={t('common.notAvailable')} hint={t('forward.pendingNote')} icon={<LineChart size={20} />} />}
              </Panel>
              <Panel title={t('forward.returnDist')} subtitle={t('forward.validEvals')}>
                {distOption ? <LazyChart option={distOption} height={210} /> : <EmptyState title={t('common.notAvailable')} hint={t('forward.pendingNote')} icon={<BarChart3 size={20} />} />}
              </Panel>
              <Panel title={t('forward.rollingIc')} subtitle={t('forward.crossSectionNa')}>
                {rollingIcOption ? <LazyChart option={rollingIcOption} height={210} /> : <EmptyState title={t('common.notAvailable')} hint={(lang === 'zh' ? t('forward.crossSectionNa') : cross.reason) || t('forward.crossSectionNa')} icon={<LineChart size={20} />} />}
              </Panel>
              <Panel title={t('forward.icDecay')} subtitle={t('forward.crossSectionNa')}>
                {decayOption ? <LazyChart option={decayOption} height={210} /> : <EmptyState title={t('common.notAvailable')} hint={(lang === 'zh' ? t('forward.crossSectionNa') : cross.reason) || t('forward.crossSectionNa')} icon={<LineChart size={20} />} />}
              </Panel>
              <Panel title={t('forward.hitRate')} subtitle={t('forward.crossSectionNa')}>
                {hitOption ? <LazyChart option={hitOption} height={210} /> : <EmptyState title={t('common.notAvailable')} hint={(lang === 'zh' ? t('forward.crossSectionNa') : cross.reason) || t('forward.crossSectionNa')} icon={<LineChart size={20} />} />}
              </Panel>
              <Panel title={t('forward.stability')} subtitle={t('forward.crossSectionNa')}>
                {stabilityOption ? <LazyChart option={stabilityOption} height={210} /> : <EmptyState title={t('common.notAvailable')} hint={(lang === 'zh' ? t('forward.crossSectionNa') : cross.reason) || t('forward.crossSectionNa')} icon={<LineChart size={20} />} />}
              </Panel>
            </div>
            {cross.available === false && <InfoNote tone="muted">{lang === 'zh' ? t('forward.crossSectionNa') : `${cross.reason || ''} · ${t('forward.crossSectionNa')}`}</InfoNote>}
          </div>
        )}

        {tab === 'observations' && (
          <Panel noPadding>
            <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
              <Filter size={13} className="text-muted" />
              <Select className="!h-7 !text-[12px]" value={provenance} onChange={(e) => { setProvenance(e.target.value); setOffset(0); }}>
                <option value="">{t('forward.provenance')}: {t('common.all')}</option>
                <option value="TRUE_PROSPECTIVE">TRUE_PROSPECTIVE</option>
                <option value="BACKFILLED">BACKFILLED</option>
                <option value="INCONCLUSIVE">INCONCLUSIVE</option>
                <option value="INVALID">INVALID</option>
              </Select>
              <Select className="!h-7 !text-[12px]" value={strategy} onChange={(e) => { setStrategy(e.target.value); setOffset(0); }}>
                <option value="">{t('paper.strategy')}: {t('common.all')}</option>
                {strategies.map((s: any) => <option key={s.strategy_id} value={s.strategy_id}>{s.strategy_id}</option>)}
              </Select>
              <Select className="!h-7 !text-[12px]" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}>
                <option value="">{t('forward.evalStatus')}: {t('common.all')}</option>
                {['PENDING', 'WAITING_FOR_DATA', 'EVALUATED', 'INSUFFICIENT_DATA', 'FAILED', 'MISSED', 'INVALID'].map((s) => <option key={s} value={s}>{t(`status.${s}`)} ({s})</option>)}
              </Select>
              <div className="relative">
                <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
                <Input className="!h-7 !text-[12px] pl-7 w-[190px]" placeholder={`${t('forward.obsId')} / ${t('paper.strategy')}`} value={qInput} onChange={(e) => { setQInput(e.target.value); updateUrl({ q: e.target.value || null, offset: null }); }} />
              </div>
            </div>
            {obsQ.error ? <ErrorState error={obsQ.error} onRetry={() => obsQ.refetch()} /> : obsQ.data && obsQ.data.total === 0 && !obsQ.isLoading ? <EmptyState title={t('forward.noObservations')} /> : (
              <>
                <DataTable columns={columns} rows={obsQ.data?.items || []} rowKey={(r) => r.observation_id} onRowClick={(r) => setObsId(r.observation_id)} loading={obsQ.isLoading} maxHeight={600} />
                <Pagination page={obsQ.data?.page} onChange={setOffset} />
              </>
            )}
          </Panel>
        )}
      </div>
      <ObservationDrawer obsId={obsId} onClose={() => setObsId(null)} data={detailQ.data} loading={detailQ.isLoading} error={detailQ.error} onRetry={() => detailQ.refetch()} />
    </PageBody>
  );
}

function brandColor(theme: any) {
  return theme.brand;
}

function ObservationDrawer({ obsId, onClose, data, loading, error, onRetry }: { obsId: string | null; onClose: () => void; data: any; loading: boolean; error: any; onRetry: () => void }) {
  const { lang, t } = useI18n();
  const o = data?.observation;
  return (
    <Drawer open={!!obsId} onClose={onClose} title={`${t('forward.observationDetail')} · ${obsId || ''}`} subtitle={o ? `${o.strategy_id} · ${o.signal_date} → ${o.target_execution_date}` : undefined} width={640}>
      {loading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
      {error && <ErrorState error={error} onRetry={onRetry} />}
      {o && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 flex-wrap">
            <Badge variant={o.provenance === 'TRUE_PROSPECTIVE' ? 'blue' : 'neutral'}>{o.provenance}</Badge>
            <StatusBadge status={o.evaluation_status} />
            <Badge variant="neutral" className="font-mono">{o.proof_grade}</Badge>
            <Badge variant="neutral" className="mono">{t('forward.lifecycle')}: {o.lifecycle_status}</Badge>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
            <KeyValue label={t('forward.obsId')} mono>{o.observation_id}</KeyValue>
            <KeyValue label={t('paper.strategy')}>{o.strategy_id} <span className="mono text-muted">v{o.strategy_version}</span></KeyValue>
            <KeyValue label={t('forward.signalDate')} mono>{o.signal_date}</KeyValue>
            <KeyValue label={t('forward.targetTime')} mono>{fmtDateTime(o.target_execution_time)}</KeyValue>
            <KeyValue label={t('forward.dataCutoff')} mono>{o.data_cutoff || DASH}</KeyValue>
            <KeyValue label={t('forward.generatedAt')} mono>{fmtDateTime(o.generated_at)}</KeyValue>
            <KeyValue label={t('forward.persistedAt')} mono>{o.persistence_confirmed_at ? fmtDateTime(o.persistence_confirmed_at) : DASH}</KeyValue>
            <KeyValue label={t('forward.proofGrade')} mono>{o.proof_grade}</KeyValue>
            <KeyValue label={t('forward.contentHash')} mono>{o.content_hash || DASH}</KeyValue>
            <KeyValue label={t('forward.sourceDataHash')} mono>{o.source_data_hash || DASH}</KeyValue>
            <KeyValue label={t('forward.sourceCodeHash')} mono>{o.source_code_hash || DASH}</KeyValue>
            <KeyValue label={t('forward.realizedReturn')}><ToneValue v={o.realized_return} /></KeyValue>
            <KeyValue label={t('forward.evalStatus')}>{o.evaluation_status}</KeyValue>
            <KeyValue label={t('forward.evaluatedAt')} mono>{o.evaluated_at ? fmtDateTime(o.evaluated_at) : DASH}</KeyValue>
            <KeyValue label={t('forward.insufficientReason')}>{o.insufficient_reason || DASH}</KeyValue>
          </div>
          {o.evaluation_status !== 'EVALUATED' && <InfoNote tone="muted">{t('forward.pendingNote')} {o.insufficient_reason || ''}</InfoNote>}
          <div>
            <div className="section-label mb-2">{t('forward.timeline')}</div>
            <ol className="relative border-l border-border ml-1.5 space-y-2.5">
              {(o.timeline || []).map((step: any) => (
                <li key={step.key} className="pl-3">
                  <div className="absolute -left-[3.5px] w-[7px] h-[7px] rounded-full mt-1.5" style={{ background: step.status === 'DONE' ? 'rgb(var(--c-ok))' : step.status === 'INSUFFICIENT_DATA' || step.status === 'PENDING' ? 'rgb(var(--c-warn))' : 'rgb(var(--c-border-strong))' }} />
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] font-medium">{step.label}</span>
                    <span className="mono text-[10.5px] text-muted">{step.status}</span>
                  </div>
                  <div className="text-[10.5px] text-muted mono">{step.at ? fmtDateTime(step.at) : DASH}</div>
                </li>
              ))}
            </ol>
          </div>
          {o.strategy && (
            <div>
              <div className="section-label mb-1.5">{t('paper.strategy')}</div>
              <div className="panel p-3 grid grid-cols-2 gap-2.5">
                <KeyValue label={t('forward.titleCol')}>{o.strategy.title || DASH}</KeyValue>
                <KeyValue label={t('forward.kind')}>{o.strategy.kind || DASH}</KeyValue>
                <KeyValue label={t('forward.expressionCol')} mono>{o.strategy.factor_expression || DASH}</KeyValue>
                <KeyValue label={t('forward.strategyVersion')} mono>{o.strategy.strategy_version || DASH}</KeyValue>
                <KeyValue label={t('forward.contentHashCol')} mono>{o.strategy.content_hash || DASH}</KeyValue>
                <KeyValue label={t('forward.registeredAt')} mono>{fmtDateTime(o.strategy.registered_at)}</KeyValue>
                <KeyValue label={t('forward.selection')} className="col-span-2">{o.strategy.selection || DASH}</KeyValue>
              </div>
            </div>
          )}
          {o.events && o.events.length > 0 && (
            <div>
              <div className="section-label mb-1.5">{t('forward.events')} ({o.events.length})</div>
              <div className="space-y-1">{o.events.map((ev: any, i: number) => (
                <div key={i} className="text-[11.5px] flex gap-2"><span className="mono text-muted shrink-0">{fmtDateTime(ev.ts)}</span><span className="mono">{ev.event}</span></div>
              ))}</div>
            </div>
          )}
          <div className="text-[11px] text-muted">{lang === 'zh' ? `${t('forward.replayModeNote')} ${t('forward.separationNote')}` : (o.note || t('forward.separationNote'))}</div>
        </div>
      )}
    </Drawer>
  );
}
