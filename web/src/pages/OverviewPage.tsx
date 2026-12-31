import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowUpRight, BarChart3, CircleAlert, DatabaseZap, FlaskConical, ListChecks, RefreshCw, ShieldAlert, TrendingDown } from 'lucide-react';
import { useApiQuery } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { AIBriefing } from '../components/AIBriefing';
import { ForwardTracksPanel } from '../components/OpsPanels';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Sparkline } from '../components/Sparkline';
import { Badge, Button, EmptyState, ErrorState, InfoNote, Kpi, LoadingPanel, Panel, Segmented, StatusBadge, ToneValue } from '../components/ui';
import { useI18n } from '../i18n';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtCompactMoney, fmtDate, fmtDateTime, fmtMoney, fmtNav, fmtPct, fmtPctAbs, fmtSignedMoney, fmtWeight, fmtX, isNum, toneClass } from '../lib/format';
import { useAppState } from '../state/AppState';
import { strategyDisplayName } from '../lib/strategies';
import { localizeKnown, localizeReason } from '../lib/localize';

const RANGES = ['1M', '3M', '6M', '1Y', 'YTD', 'ALL'] as const;

const SEVERITY_KEYS: Record<string, string> = { CRITICAL: 'paper.sevCritical', HIGH: 'paper.sevHigh', WARNING: 'paper.sevWarn', WARN: 'paper.sevWarn', INFO: 'paper.sevInfo' };

export default function OverviewPage() {
  const { lang, t } = useI18n();
  const { mode, replayWindow } = useAppState();
  const navigate = useNavigate();
  const theme = useChartTheme();
  const [range, setRange] = useState<string>(() => {
    try {
      const r = new URLSearchParams(window.location.search).get('range');
      return r && (RANGES as readonly string[]).includes(r) ? r : '3M';
    } catch { return '3M'; }
  });
  const [viewMode, setViewMode] = useState<'multi' | 'single'>('multi');
  const [yMode, setYMode] = useState<'nav' | 'return'>('nav');
  const { data, isLoading, error, refetch, isFetching } = useApiQuery<any>('overview', '/overview', { range }, { keepPrevious: true });

  const setRangeAndUrl = (r: string) => {
    setRange(r);
    try {
      const url = new URL(window.location.href);
      url.searchParams.set('range', r);
      window.history.replaceState({}, '', url.toString());
    } catch { /* ignore */ }
  };

  const replayDisabled = (r: string) => mode === 'HISTORICAL_REPLAY' && replayWindow === '60d' && ['6M', '1Y', 'YTD'].includes(r);
  const series = data?.series;
  const k = data?.kpis;
  const dates: string[] = series?.dates || [];
  const isReturn = yMode === 'return';

  const chartOption = useMemo(() => {
    if (!series?.available || dates.length === 0) return null;
    const useReturn = isReturn;
    const toY = (vals: (number | null)[] | undefined, nav: boolean) => (vals || []).map((v, i) => {
      if (!isNum(v)) return null;
      if (nav) return v;
      const base = vals?.[0];
      return isNum(base) && base !== 0 ? v / base - 1 : null;
    });
    const chartSeries: any[] = [];
    const aggregate = series.aggregate || {};
    chartSeries.push({
      name: t('overview.aggregate'), type: 'line', showSymbol: false, smooth: false,
      data: useReturn ? toY(aggregate.nav, false) : (aggregate.nav || []),
      lineStyle: { width: 2.4, color: theme.brand }, itemStyle: { color: theme.brand }, z: 6,
      emphasis: { focus: 'series' },
    });
    if (viewMode === 'multi') {
      (series.strategies || []).forEach((s: any, idx: number) => {
        chartSeries.push({
          name: `${s.account_id} ${strategyDisplayName(s.strategy_id, lang)}`, type: 'line', showSymbol: false, smooth: false,
          data: useReturn ? toY(s.nav, false) : s.nav,
          lineStyle: { width: 1.3, color: theme.palette[(idx + 1) % theme.palette.length] },
          itemStyle: { color: theme.palette[(idx + 1) % theme.palette.length] },
          emphasis: { focus: 'series' },
        });
      });
    }
    const benchStyles: Record<string, { color: string; name: string }> = {
      csi500: { color: theme.palette[4], name: t('overview.benchmarkCsi') },
      ew_market: { color: theme.palette[5], name: t('overview.benchmarkEw') },
    };
    (series.benchmarks || []).forEach((b: any) => {
      const st = benchStyles[b.key] || { color: theme.palette[6], name: b.name };
      chartSeries.push({
        name: st.name, type: 'line', showSymbol: false, smooth: false,
        data: useReturn ? toY(b.nav, false) : b.nav,
        lineStyle: { width: 1.5, type: 'dashed', color: st.color }, itemStyle: { color: st.color },
        emphasis: { focus: 'series' },
      });
    });
    return {
      animation: false,
      color: theme.palette,
      grid: { left: 56, right: 16, top: 42, bottom: 46 },
      legend: { top: 2, left: 4, right: 4, type: 'scroll', textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 14, itemHeight: 8, pageIconColor: theme.brand, pageTextStyle: { color: theme.text } },
      tooltip: {
        ...baseTooltip(theme),
        valueFormatter: (v: any) => (v === null || v === undefined ? DASH : useReturn ? fmtPct(v) : fmtNav(v)),
      },
      xAxis: { type: 'category', boundaryGap: false, data: dates, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
      yAxis: {
        type: 'value', scale: true, ...baseAxis(theme),
        axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => (useReturn ? `${(v * 100).toFixed(1)}%` : v.toFixed(3)) },
      },
      dataZoom: [
        { type: 'inside', start: 0, end: 100 },
        { type: 'slider', height: 14, bottom: 8, borderColor: theme.axis, fillerColor: 'rgba(37,99,235,0.12)', textStyle: { color: theme.text, fontSize: 10 }, handleStyle: { color: theme.brand }, dataBackground: { lineStyle: { color: theme.axis }, areaStyle: { color: theme.grid } } },
      ],
      series: chartSeries,
    };
  }, [series, dates, viewMode, yMode, theme, t]);

  const dailyPnlOption = useMemo(() => {
    const vals: (number | null)[] = series?.aggregate?.daily_pnl_cny || [];
    if (!series?.available || vals.length === 0) return null;
    return {
      animation: false,
      grid: { left: 62, right: 12, top: 12, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => fmtSignedMoney(v) },
      xAxis: { type: 'category', data: dates, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v / 10000).toFixed(1)}万` } },
      series: [{
        type: 'bar', barMaxWidth: 14,
        data: vals.map((v) => ({ value: v, itemStyle: { color: isNum(v) && v >= 0 ? theme.up : theme.down } })),
      }],
    };
  }, [series, dates, theme]);

  const drawdownOption = useMemo(() => {
    const vals: (number | null)[] = series?.aggregate?.drawdown || [];
    if (!series?.available || vals.length === 0) return null;
    return {
      animation: false,
      grid: { left: 52, right: 12, top: 12, bottom: 26 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtPct(v) : DASH) },
      xAxis: { type: 'category', boundaryGap: false, data: dates, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', max: 0, ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
      series: [{ type: 'line', showSymbol: false, data: vals, lineStyle: { width: 1.6, color: theme.down }, itemStyle: { color: theme.down }, areaStyle: { color: theme.down, opacity: 0.12 } }],
    };
  }, [series, dates, theme]);

  const utilOption = useMemo(() => {
    const util: (number | null)[] = series?.aggregate?.capital_utilization || [];
    const cash: (number | null)[] = series?.aggregate?.cash_ratio || [];
    if (!series?.available || util.length === 0) return null;
    return {
      animation: false,
      grid: { left: 46, right: 12, top: 26, bottom: 26 },
      legend: { top: 0, right: 0, textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 12, itemHeight: 8 },
      tooltip: { ...baseTooltip(theme), valueFormatter: (v: any) => (isNum(v) ? fmtWeight(v) : DASH) },
      xAxis: { type: 'category', boundaryGap: false, data: dates, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
      yAxis: { type: 'value', min: 0, max: 1, ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
      series: [
        { name: t('overview.capitalUtil'), type: 'line', showSymbol: false, data: util, lineStyle: { width: 1.6, color: theme.brand }, areaStyle: { color: theme.brand, opacity: 0.1 } },
        { name: t('overview.cashRatio'), type: 'line', showSymbol: false, data: cash, lineStyle: { width: 1.2, type: 'dashed', color: theme.palette[3] }, itemStyle: { color: theme.palette[3] } },
      ],
    };
  }, [series, dates, theme, t]);

  const comparisonColumns = useMemo<DataColumn<any>[]>(() => [
    { key: 'account_id', header: t('overview.accountId'), cell: (r) => <span className="mono link">{r.account_id}</span>, accessor: (r) => r.account_id },
    { key: 'strategy_id', header: t('common.strategy'), cell: (r) => <span className="font-medium" title={r.strategy_id}>{strategyDisplayName(r.strategy_id, lang)} <span className="mono text-[10px] text-muted font-normal">{r.strategy_id}</span></span>, accessor: (r) => r.strategy_id },
    { key: 'status', header: t('common.status'), cell: (r) => <StatusBadge status={r.status} />, accessor: (r) => r.status },
    { key: 'nav', header: t('common.nav'), align: 'right', cell: (r) => <span className="mono">{fmtNav(r.nav)}</span>, accessor: (r) => r.nav },
    { key: 'daily_return', header: t('overview.todayPnl'), align: 'right', cell: (r) => <ToneValue v={r.daily_return} />, accessor: (r) => r.daily_return },
    { key: 'cumulative_return', header: t('overview.cumReturn'), align: 'right', cell: (r) => <ToneValue v={r.cumulative_return} />, accessor: (r) => r.cumulative_return },
    { key: 'benchmark_return', header: t('overview.benchmarkReturn'), align: 'right', cell: (r) => <ToneValue v={r.benchmark_return} />, accessor: (r) => r.benchmark_return, width: 96 },
    { key: 'excess_return', header: t('overview.excess'), align: 'right', cell: (r) => <span title={r.excess_basis || ''}><ToneValue v={r.excess_return} /></span>, accessor: (r) => r.excess_return, width: 96 },
    { key: 'max_drawdown', header: t('common.maxDrawdown'), align: 'right', cell: (r) => <span className="num text-muted">{fmtPctAbs(r.max_drawdown)}</span>, accessor: (r) => r.max_drawdown },
    { key: 'holdings_count', header: t('overview.holdings'), align: 'right', cell: (r) => <span className="num">{r.holdings_count ?? DASH}</span>, accessor: (r) => r.holdings_count },
    { key: 'cash_ratio', header: t('overview.cashRatio'), align: 'right', cell: (r) => <span className="num">{fmtWeight(r.cash_ratio)}</span>, accessor: (r) => r.cash_ratio },
    { key: 'turnover', header: t('overview.turnover'), align: 'right', cell: (r) => <span className="num">{fmtX(r.turnover)}</span>, accessor: (r) => r.turnover },
    { key: 'risk_state', header: t('overview.riskState'), cell: (r) => <StatusBadge status={r.risk_state} />, accessor: (r) => r.risk_state },
  ], [t]);

  const total = k?.total_assets_cny;
  const nullHint = t('common.nullHint');

  if (isLoading && !data) {
    return (
      <PageBody>
        <PageHeader title={t('overview.title')} subtitle={t('overview.subtitle')} />
        <LoadingPanel rows={7} height={340} />
      </PageBody>
    );
  }
  if (error && !data) {
    return (
      <PageBody>
        <PageHeader title={t('overview.title')} subtitle={t('overview.subtitle')} />
        <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>
      </PageBody>
    );
  }
  if (data && data.available === false) {
    return (
      <PageBody>
        <PageHeader title={t('overview.title')} subtitle={t('overview.subtitle')} />
        <Panel><EmptyState title={t('errors.loadFailed')} hint={data.reason || ''} /></Panel>
      </PageBody>
    );
  }

  return (
    <PageBody>
      <PageHeader
        title={t('overview.title')}
        subtitle={t('overview.subtitle')}
        meta={
          <>
            <span>{t('common.latestTradingDay')}: <span className="mono text-ink">{data?.latest_trading_day ? fmtDate(data.latest_trading_day) : DASH}</span></span>
            <span>·</span>
            <span>{t('common.dataVersion')}: <span className="mono text-ink">{data?.data_version || DASH}</span></span>
            <span>·</span>
            <span>{t('common.asOf')}: <span className="mono text-ink">{data?.as_of ? fmtDate(data.as_of) : DASH}</span></span>
          </>
        }
        actions={
          <>
            <span className="text-[11.5px] text-muted hidden sm:inline">{t('overview.rangeLabel')}</span>
            <Segmented
              size="sm"
              value={range}
              onChange={setRangeAndUrl}
              options={RANGES.map((r) => ({ value: r, label: t(`overview.range${r}`), disabled: replayDisabled(r) }))}
            />
            <Button size="sm" onClick={() => refetch()} disabled={isFetching}><RefreshCw size={12} className={isFetching ? 'animate-spin' : ''} /></Button>
          </>
        }
      />
      <div className="space-y-3.5">
        <AIBriefing data={data} />
        {data?.runtime_identity?.consistency_state && data.runtime_identity.consistency_state !== 'CONSISTENT' && (
          <InfoNote tone={data.runtime_identity.consistency_state === 'MIXED_VERSION_RISK' ? 'danger' : 'warn'}>
            {t('ops.runtimeWarningShort')}: <span className="mono">{data.runtime_identity.consistency_state}</span>
          </InfoNote>
        )}
        {data?.forward_tracks && <ForwardTracksPanel tracks={data.forward_tracks} compact />}
        {isNum(k?.benchmark_stored_placeholder_count) && k.benchmark_stored_placeholder_count > 0 && (
          <InfoNote tone="muted">{t('overview.restatedNote')} ({t('overview.placeholderRows', { n: k.benchmark_stored_placeholder_count })})</InfoNote>
        )}
        {mode === 'HISTORICAL_REPLAY' && (
          <InfoNote tone="muted">{t('overview.replayRangeHint', { window: replayWindow })}</InfoNote>
        )}
        {/* KPI strip */}
        <section className="panel kpi-auto-grid divide-x divide-y divide-border">
          <Kpi
            label={t('overview.totalAssets')}
            value={<span className="text-left block num">{fmtMoney(total)}</span>}
            sub={<span title={k?.aggregation_method}>{fmtCompactMoney(total, lang)} · {t('overview.aggShort', { n: k?.tradable_account_count ?? DASH, b: k?.benchmark_account_count ?? DASH })}</span>}
            hint={k?.aggregation_method}
          />
          <Kpi
            label={t('overview.todayPnl')}
            value={<span className={toneClass(k?.today_pnl_cny)}>{fmtSignedMoney(k?.today_pnl_cny)}</span>}
            sub={k?.today_pnl_cny === null || k?.today_pnl_cny === undefined ? t('overview.todayPnlNotGenerated') : t('common.today')}
            tone={toneClass(k?.today_pnl_cny)}
          />
          <Kpi
            label={t('overview.cumReturn')}
            value={<span className={toneClass(k?.cumulative_return)}>{isNum(k?.cumulative_return) ? `${k.cumulative_return > 0 ? '▲' : k.cumulative_return < 0 ? '▼' : ''} ${fmtPct(k.cumulative_return)}` : DASH}</span>}
            sub={`${t('overview.strategyMean')} ${fmtPct(k?.strategy_mean_cumulative_return)}`}
            hint={nullHint}
          />
          <Kpi
            label={t('overview.relCsi500')}
            value={<span className={toneClass(k?.relative_csi500_return)}>{isNum(k?.relative_csi500_return) ? fmtPct(k?.relative_csi500_return) : DASH}</span>}
            sub={`${t('overview.relative_equal_weight_return')} ${fmtPct(k?.relative_equal_weight_return)}`}
            hint={`${t('overview.relative_csi500_return')} (CSI500 ${fmtPct(k?.csi500_cumulative_return)})`}
          />
          <Kpi
            label={t('overview.maxDrawdown')}
            value={<span className="text-ink">{fmtPctAbs(k?.current_max_drawdown)}</span>}
            sub={`${t('overview.worst_account_max_drawdown')} ${fmtPctAbs(k?.worst_account_max_drawdown)}`}
            hint={nullHint}
          />
          <Kpi
            label={t('overview.activeStrategies')}
            value={<span className="text-left text-ink">{k?.active_strategy_count ?? DASH} <span className="text-[14px] text-muted font-normal">/ {k?.registered_strategy_count ?? DASH}</span></span>}
            sub={Object.entries(k?.strategy_status_counts || {}).map(([s, n]) => `${t(`status.${s}`)} ${n}`).join(' · ') || DASH}
          />
          <Kpi
            label={t('overview.benchmarkAccountCount')}
            value={<span className="text-left text-ink">{k?.benchmark_account_count ?? DASH}</span>}
            sub={t('overview.aggShort', { n: k?.tradable_account_count ?? DASH, b: k?.benchmark_account_count ?? DASH })}
            hint={k?.aggregation_method}
          />
        </section>
        {data && (data.benchmark_view || data.accounting_reconciliation) && (
          <section className="panel px-3.5 py-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px]" data-testid="benchmark-strip">
            <span className="font-medium flex items-center gap-1.5">
              {t('overview.benchmarkStripTitle')}
              <StatusBadge status={data.benchmark_view?.status} reason={k?.benchmark_unavailable_reason || k?.benchmark_reason || k?.benchmark_restatement_reason || undefined} />
            </span>
            <span className="text-muted">{t('overview.benchmarkInterval')}: <span className="mono text-ink">{data.benchmark_view?.aggregate?.benchmark_interval || DASH}</span></span>
            <span className="text-muted">{t('overview.absoluteReturn')}: <span className={`mono text-ink ${toneClass(data.benchmark_view?.aggregate?.absolute_return)}`}>{fmtPct(data.benchmark_view?.aggregate?.absolute_return)}</span></span>
            <span className="text-muted">{t('overview.benchmarkReturn')}: <span className="mono text-ink">{fmtPct(data.benchmark_view?.aggregate?.benchmark_return)}</span></span>
            <span className="text-muted">{t('overview.arithmeticExcess')}: <span className={`mono text-ink ${toneClass(k?.relative_csi500_return)}`}>{fmtPct(k?.relative_csi500_return)}</span></span>
            <span className="text-muted">{t('overview.geometricRelative')}: <span className="mono text-ink">{fmtPct(k?.relative_csi500_geometric_return ?? data.benchmark_view?.aggregate?.geometric_relative_return)}</span></span>
            <span className="text-muted">{t('overview.standardDaily')}: <span className="mono text-ink">{fmtPct(k?.csi500_standard_daily_return ?? data.benchmark_view?.aggregate?.standard_csi500_return)}</span></span>
            <span className="text-muted">{t('overview.accountingStatus')}: <StatusBadge status={k?.accounting_status || data.accounting_reconciliation?.status} reason={k?.accounting_reason || data.accounting_reconciliation?.classification_note || undefined} />
              {isNum(data.accounting_reconciliation?.summary?.n_warnings) && data.accounting_reconciliation.summary.n_warnings > 0 && <span className="ml-1 text-muted">({data.accounting_reconciliation.summary.n_warnings} {t('overview.accountingWarnings')})</span>}
            </span>
            {k?.reconciliation_status && k.reconciliation_status !== k?.accounting_status && (
              <span className="text-muted">{t('overview.reconciliationStatus')}: <StatusBadge status={k.reconciliation_status} reason={k?.accounting_reason || undefined} /></span>
            )}
            {data.benchmark_view?.view_label && <span className="ml-auto text-muted" title={data.benchmark_view?.restatement?.note || ''}>{data.benchmark_view.view_label}</span>}
          </section>
        )}

        {/* main chart + ranking */}
        <section className="grid grid-cols-1 xl:grid-cols-10 gap-3.5">
          <Panel
            className="xl:col-span-7"
            title={<><BarChart3 size={14} /> {t('overview.navChart')}</>}
            subtitle={series?.available ? `${dates[0] || ''} → ${dates[dates.length - 1] || ''}` : t('overview.emptyHistory')}
            actions={
              <div className="flex flex-wrap items-center gap-1.5">
                <Segmented size="sm" value={viewMode} onChange={(v) => setViewMode(v)} options={[{ value: 'multi', label: t('overview.multi') }, { value: 'single', label: t('overview.single') }]} />
                <Segmented size="sm" value={yMode} onChange={(v) => setYMode(v)} options={[{ value: 'nav', label: t('overview.navMode') }, { value: 'return', label: t('overview.returnMode') }]} />
              </div>
            }
          >
            {chartOption ? (
              <LazyChart option={chartOption} height={352} ariaLabel={t('overview.navChart')} />
            ) : (
              <EmptyState title={t('overview.noChartData')} hint={(lang === 'zh' ? t('overview.emptyHistory') : series?.empty_reason) || t('overview.emptyHistory')} icon={<TrendingDown size={24} />} />
            )}
          </Panel>
          <Panel
            className="xl:col-span-3"
            title={<><ListChecks size={14} /> {t('overview.ranking')}</>}
            subtitle={t('overview.excessBasis')}
            noPadding
          >
            <div className="divide-y divide-border max-h-[410px] overflow-auto">
              {(data?.ranking || []).map((r: any, idx: number) => (
                <button
                  key={r.account_id}
                  type="button"
                  onClick={() => navigate(`/paper/accounts/${r.account_id}`)}
                  className="w-full text-left px-3.5 py-2.5 hover:bg-surface2 transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="mono text-[11px] text-muted w-4">{idx + 1}</span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="text-[12.5px] font-medium truncate" title={r.strategy_id}>{strategyDisplayName(r.strategy_id, lang)}</span>
                        <span className="mono text-[10.5px] text-muted">{r.account_id}</span>
                      </div>
                      <div className="text-[10.5px] text-muted mt-0.5 flex items-center gap-1.5">
                        <StatusBadge status={r.status} />
                        {r.has_history ? null : <span>{t('common.notAvailable')}</span>}
                      </div>
                    </div>
                    <Sparkline values={r.sparkline || []} positive={(r.cumulative_return ?? 0) >= 0} />
                  </div>
                  <div className="grid grid-cols-3 gap-2 mt-1.5 pl-6">
                    <div>
                      <div className="text-[10px] text-muted">{t('overview.cumReturn')}</div>
                      <div className={`num text-left text-[12.5px] font-medium ${toneClass(r.cumulative_return)}`}>{isNum(r.cumulative_return) ? `${r.cumulative_return > 0 ? '▲' : r.cumulative_return < 0 ? '▼' : ''} ${fmtPct(r.cumulative_return)}` : DASH}</div>
                    </div>
                    <div>
                      <div className="text-[10px] text-muted">{t('common.today')}</div>
                      <div className={`num text-left text-[12px] ${toneClass(r.daily_return)}`}>{fmtPct(r.daily_return)}</div>
                    </div>
                    <div>
                      <div className="text-[10px] text-muted">{t('overview.excess')} <span className="mono">({t('overview.benchmarkReturn')} {fmtPct(r.benchmark_return)})</span></div>
                      <div className={`num text-left text-[12px] ${toneClass(r.excess_return)}`}>{fmtPct(r.excess_return)}</div>
                    </div>
                  </div>
                </button>
              ))}
              {(!data?.ranking || data.ranking.length === 0) && <EmptyState title={t('common.empty')} />}
            </div>
          </Panel>
        </section>

        {/* row 4: pnl bars, drawdown, utilization */}
        <section className="grid grid-cols-1 lg:grid-cols-3 gap-3.5">
          <Panel title={<><BarChart3 size={14} /> {t('overview.dailyPnl')}</>} subtitle={series?.available ? t('common.today') + ' · ' + t('common.value') : t('common.notAvailable')}>
            {dailyPnlOption ? <LazyChart option={dailyPnlOption} height={180} ariaLabel={t('overview.dailyPnl')} /> : <EmptyState title={t('overview.noChartData')} hint={lang === 'zh' ? t('overview.emptyHistory') : series?.empty_reason} icon={<TrendingDown size={20} />} />}
          </Panel>
          <Panel title={<><TrendingDown size={14} /> {t('overview.drawdown')}</>}>
            {drawdownOption ? <LazyChart option={drawdownOption} height={180} ariaLabel={t('overview.drawdown')} /> : <EmptyState title={t('overview.noChartData')} hint={lang === 'zh' ? t('overview.emptyHistory') : series?.empty_reason} icon={<TrendingDown size={20} />} />}
          </Panel>
          <Panel title={<><ActivityIcon /> {t('overview.capitalUtil')}</>}>
            {utilOption ? <LazyChart option={utilOption} height={180} ariaLabel={t('overview.capitalUtil')} /> : <EmptyState title={t('overview.noChartData')} hint={lang === 'zh' ? t('overview.emptyHistory') : series?.empty_reason} icon={<TrendingDown size={20} />} />}
          </Panel>
        </section>

        {/* strategy comparison table */}
        <Panel
          title={<><ListChecks size={14} /> {t('overview.comparison')}</>}
          subtitle={t('overview.aggShort', { n: k?.tradable_account_count ?? DASH, b: k?.benchmark_account_count ?? DASH })}
          noPadding
          actions={<span className="text-[11px] text-muted">{t('overview.totalAssetsNote')}</span>}
        >
          <DataTable
            columns={comparisonColumns}
            rows={data?.comparison || []}
            rowKey={(r) => r.account_id}
            onRowClick={(r) => navigate(`/paper/accounts/${r.account_id}`)}
            maxHeight={360}
            empty={<EmptyState title={t('common.empty')} />}
          />
        </Panel>

        {!series?.available && (
          <InfoNote tone="muted" icon={<CircleAlert size={13} />}>{t('overview.emptyHistory')} · {t('overview.totalAssetsNote')}</InfoNote>
        )}

        {/* row 6: tasks / findings / data issues / risk alerts */}
        <section className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3.5">
          <Panel title={<><ListChecks size={14} /> {t('overview.recentTasks')}</>} noPadding actions={<button type="button" className="text-[11px] link" onClick={() => navigate('/operations?tab=pipeline')}>{t('overview.viewAll')}</button>}>
            <div className="divide-y divide-border">
              {(data?.recent_tasks || []).map((task: any) => (
                <button key={task.id} type="button" onClick={() => navigate(task.link)} className="w-full text-left px-3.5 py-2 hover:bg-surface2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] font-medium truncate">{task.trading_date} · {task.kind}</span>
                    <StatusBadge status={task.status} />
                  </div>
                  <div className="text-[11px] text-muted mt-0.5 truncate">{task.id} · {task.data_version || DASH} · {task.finished_at ? fmtDateTime(task.finished_at).slice(5, 16) : DASH}</div>
                </button>
              ))}
              {(!data?.recent_tasks || data.recent_tasks.length === 0) && <EmptyState title={t('common.empty')} />}
            </div>
          </Panel>
          <Panel title={<><FlaskConical size={14} /> {t('overview.researchFindings')}</>} noPadding>
            <div className="divide-y divide-border">
              {(data?.research_findings || []).map((f: any) => (
                <button key={`${f.kind}-${f.id}`} type="button" onClick={() => navigate(f.link)} className="w-full text-left px-3.5 py-2 hover:bg-surface2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] font-medium truncate">{f.title}</span>
                    <StatusBadge status={f.status} />
                  </div>
                  <div className="text-[11px] text-muted mt-0.5 line-clamp-2">{f.summary || f.id}</div>
                </button>
              ))}
              {(!data?.research_findings || data.research_findings.length === 0) && <EmptyState title={t('common.empty')} />}
            </div>
          </Panel>
          <Panel title={<><DatabaseZap size={14} /> {t('overview.dataIssues')}</>} noPadding>
            <div className="divide-y divide-border">
              {(data?.data_issues || []).map((g: any, i: number) => (
                <button key={i} type="button" onClick={() => navigate(g.link)} className="w-full text-left px-3.5 py-2 hover:bg-surface2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] font-medium truncate">{g.dataset} · {g.kind}</span>
                    <StatusBadge status={g.status} />
                  </div>
                  <div className="text-[11px] text-muted mt-0.5 line-clamp-2" title={g.message}>{localizeReason(g.message, lang)}</div>
                </button>
              ))}
              {(!data?.data_issues || data.data_issues.length === 0) && <EmptyState title={t('common.empty')} />}
            </div>
          </Panel>
          <Panel title={<><ShieldAlert size={14} /> {t('overview.riskAlerts')}</>} noPadding actions={<button type="button" className="text-[11px] link" onClick={() => navigate('/paper?tab=risk')}>{t('overview.viewAll')}</button>}>
            <div className="divide-y divide-border">
              {(data?.risk_alerts || []).map((al: any) => (
                <button key={al.alert_id} type="button" onClick={() => navigate(al.link)} className="w-full text-left px-3.5 py-2 hover:bg-surface2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] font-medium truncate">{al.account_id} · {al.rule_id}</span>
                    <Badge variant={al.severity === 'CRITICAL' || al.severity === 'HIGH' ? 'danger' : al.severity === 'WARNING' ? 'warn' : 'neutral'}>{t(SEVERITY_KEYS[String(al.severity)] || 'paper.rkSeverity')}</Badge>
                  </div>
                  <div className="text-[11px] text-muted mt-0.5 line-clamp-2" title={al.message}>{lang === 'zh' && isNum(al.value) && isNum(al.threshold) && al.metric ? t('paper.rkAlertPattern', { metric: al.metric, value: String(al.value), threshold: String(al.threshold) }) : al.message}</div>
                </button>
              ))}
              {(!data?.risk_alerts || data.risk_alerts.length === 0) && <EmptyState title={t('paper.noAlerts')} />}
            </div>
          </Panel>
        </section>
      </div>
    </PageBody>
  );
}

function ActivityIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2" /></svg>;
}
