import { useMemo, useState } from 'react';
import { Database, Download, FileWarning, Filter, LineChart, Search, Server, ShieldAlert } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, Drawer, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, Kpi, LoadingPanel, Panel, Pagination, Select, StatusBadge, Tabs } from '../components/ui';
import { useI18n, useT } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtBytes, fmtDate, fmtDateTime, fmtInt, fmtMoney, fmtNum, fmtPct, fmtSeconds, isNum, shortRunId, toneClass } from '../lib/format';
import { localizeKnown, localizeReason } from '../lib/localize';

const TABS = ['datasets', 'coverage', 'updates', 'gaps', 'quality', 'failures', 'suspension', 'market'];

export default function DataCenterPage() {
  const t = useT();
  const [params, update] = useUrlParams(['tab', 'dataset', 'q', 'offset', 'stock', 'start', 'end', 'adjust', 'order', 'bar_offset']);
  const tab = TABS.includes(params.tab) ? params.tab : 'datasets';
  const ovQ = useApiQuery<any>('data-overview', '/data/overview');
  const k = ovQ.data?.kpis || {};
  return (
    <PageBody>
      <PageHeader title={t('data.title')} subtitle={t('data.subtitle')} meta={<><span>{t('common.dataVersion')}: <span className="mono text-ink">{k.data_version || DASH}</span></span><span>·</span><span>{t('common.latestTradingDay')}: <span className="mono text-ink">{k.latest_date || DASH}</span></span><span>·</span><span>{t('common.readOnly')}</span></>} />
      {ovQ.isLoading ? <LoadingPanel rows={5} /> : ovQ.error ? <Panel><ErrorState error={ovQ.error} onRetry={() => ovQ.refetch()} /></Panel> : (
        <section className="panel grid grid-cols-2 md:grid-cols-4 min-[1321px]:grid-cols-8 divide-x divide-y min-[1321px]:divide-y-0 divide-border mb-3.5">
          <Kpi label={t('data.stockCount')} value={<span className="text-left">{fmtInt(k.stock_count)}</span>} />
          <Kpi label={t('data.historyRows')} value={<span className="text-left">{fmtInt(k.history_rows)}</span>} sub={t('data.totalRowsSub', { n: fmtInt(k.total_dataset_rows) })} />
          <Kpi label={t('data.dateRange')} value={<span className="text-left mono text-[11.5px] leading-5 whitespace-normal">{k.earliest_date || DASH}<br/>→ {k.latest_date || DASH}</span>} />
          <Kpi label={t('data.indexCount')} value={<span className="text-left">{fmtInt(k.index_count)}</span>} sub={t('data.latestIndexSub', { name: t('data.indexBars'), date: k.latest_index_date || DASH })} />
          <Kpi label={t('data.datasetCount')} value={<span className="text-left">{fmtInt(k.dataset_count)}</span>} sub={`${t('data.gaps')}: ${k.gaps_total ?? DASH}`} />
          <Kpi className="[&_.kpi-value]:whitespace-normal [&_.kpi-value]:overflow-visible [&_.kpi-value]:text-[11.5px] [&_.kpi-value]:leading-4" label={t('data.dataVersion')} value={<span className="text-left mono break-all">{k.data_version || DASH}</span>} sub={fmtDateTime(k.data_version_created_at)} />
          <Kpi label={t('data.storage')} value={<span className="text-left">{fmtBytes(k.storage?.data_dir_bytes)}</span>} sub={`${t('data.artifacts')}: ${fmtBytes(k.storage?.artifacts_dir_bytes)}`} hint={k.storage?.note} />
          <Kpi label={t('data.lastUpdate')} value={<span className="text-left mono text-[14px]">{fmtDateTime(k.last_update_at).slice(5, 16)}</span>} sub={`${t('data.readiness')}: ${k.readiness_overall ? t(`status.${k.readiness_overall}`) : DASH} · ${fmtDate(k.readiness_expected_trading_date)}`} />
        </section>
      )}
      <Tabs className="mb-3.5 min-w-0 max-w-full" value={tab} onChange={(v) => update({ tab: v === 'datasets' ? null : v, offset: null })} items={TABS.map((x) => ({ key: x, label: t(`data.tabs.${x}`) }))} />
      {tab === 'datasets' && <DatasetsTab filters={params} update={update} overview={ovQ.data} />}
      {tab === 'coverage' && <CoverageTab filters={params} update={update} />}
      {tab === 'updates' && <UpdatesTab overview={ovQ.data} />}
      {tab === 'gaps' && <GapsTab filters={params} update={update} />}
      {tab === 'quality' && <QualityTab />}
      {tab === 'failures' && <FailuresTab />}
      {tab === 'suspension' && <SuspensionTab />}
      {tab === 'market' && <MarketTab filters={params} update={update} />}
    </PageBody>
  );
}

function DatasetsTab({ filters, update, overview }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void; overview: any }) {
  const { lang, t } = useI18n();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('datasets', '/datasets', { q: qDeb || undefined, limit: 50, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`dataset-${filters.dataset}`, `/datasets/${filters.dataset}`, undefined, { enabled: !!filters.dataset });
  const covQ = useApiQuery<any>(`dataset-cov-${filters.dataset}`, `/datasets/${filters.dataset}/coverage`, undefined, { enabled: !!filters.dataset });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'dataset', header: t('data.dataset'), width: 138, cell: (r) => <span className="mono link block truncate max-w-[118px] text-[11px]" title={r.dataset}>{r.dataset}</span>, accessor: (r) => r.dataset },
    { key: 'label', header: t('common.name'), width: 176, cell: (r) => {
      const txt = lang === 'zh' && typeof r.label === 'string' && r.label.includes(' / ') ? r.label.split(' / ').pop() : r.label;
      return <span className="text-[11.5px] block truncate max-w-[156px]" title={r.label}>{txt || DASH}</span>;
    }, accessor: (r) => r.label },
    { key: 'logical_group', header: t('data.logicalGroup'), width: 104, cell: (r) => <Badge variant="neutral" className="max-w-[84px] block truncate" ><span className="truncate" title={r.logical_group}>{lang === 'zh' ? localizeKnown(r.logical_group, lang) : r.logical_group}</span></Badge>, accessor: (r) => r.logical_group },
    { key: 'rows', header: t('data.rowsFilesCol'), align: 'right', width: 104, cell: (r) => (
      <div className="min-w-0">
        <div className="num">{fmtInt(r.rows)}</div>
        <div className="text-[10px] text-muted whitespace-nowrap">{fmtInt(r.files)} {t('data.files')}</div>
      </div>
    ), accessor: (r) => r.rows },
    { key: 'min_date', header: t('data.datesCol'), width: 100, cell: (r) => (
      <div className="mono text-[10px] leading-4 whitespace-nowrap" title={`${r.min_date || DASH} → ${r.max_date || DASH}`}>
        <div>{r.min_date || DASH}</div>
        <div className="text-muted">{r.max_date || DASH}</div>
      </div>
    ), accessor: (r) => r.min_date },
    { key: 'readiness_status', header: t('data.stateCol'), width: 76, cell: (r) => r.readiness_status ? <StatusBadge status={r.readiness_status} /> : <span className="text-muted">{DASH}</span>, accessor: (r) => r.readiness_status },
    { key: 'coverage_ratio', header: t('data.covCol'), align: 'right', width: 72, cell: (r) => <span className="num">{fmtPct(r.coverage_ratio, 1, false)}</span>, accessor: (r) => r.coverage_ratio },
    { key: 'gaps_count', header: t('data.gaps'), align: 'right', width: 64, cell: (r) => <span className="num">{r.gaps_count}</span>, accessor: (r) => r.gaps_count },
    { key: 'updated_at', header: t('data.updated'), width: 124, cell: (r) => <span className="mono text-[10px] whitespace-nowrap">{fmtDateTime(r.updated_at).slice(0, 16)}</span>, accessor: (r) => r.updated_at },
  ], [t, lang]);
  const d = detailQ.data?.dataset;
  const cov = covQ.data;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[240px]" placeholder={`${t('data.dataset')} / group`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <div className="flex items-center gap-1 flex-wrap ml-2">
            {Object.entries(data?.facets?.groups || {}).map(([g, n]) => <span key={g} className="badge badge-neutral" title={g}>{lang === 'zh' ? localizeKnown(g, lang) : g} <span className="mono opacity-70">{String(n)}</span></span>)}
          </div>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.dataset} onRowClick={(r) => update({ dataset: r.dataset })} loading={isLoading} maxHeight={560} fixed />
            <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
          </>
        )}
      </Panel>
      <InfoNote>{t('data.logicalConcepts')}: {Object.entries(data?.logical_concepts || {}).map(([k, v]: [string, any]) => <span key={k} className="mr-3"><span className="font-medium">{k}</span> ← {(v || []).join(', ')}</span>)}</InfoNote>
      <Drawer open={!!filters.dataset} onClose={() => update({ dataset: null })} title={`${t('data.dataset')} · ${filters.dataset || ''}`} subtitle={d?.label} width={680}>
        {detailQ.isLoading && <div className="text-[12px] text-muted">{t('common.loading')}</div>}
        {d && (
          <div className="space-y-3">
            <div className="flex items-center gap-2 flex-wrap">{d.readiness_status && <StatusBadge status={d.readiness_status} />}<Badge variant="neutral">{d.logical_group}</Badge></div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
              <KeyValue label={t('data.rows')}>{fmtInt(d.rows)}</KeyValue>
              <KeyValue label={t('data.files')}>{fmtInt(d.files)}</KeyValue>
              <KeyValue label={t('data.minDate')} mono>{d.min_date || DASH}</KeyValue>
              <KeyValue label={t('data.maxDate')} mono>{d.max_date || DASH}</KeyValue>
              <KeyValue label={t('data.updated')} mono>{fmtDateTime(d.updated_at)}</KeyValue>
              <KeyValue label={t('data.gaps')}>{d.gaps_count}</KeyValue>
              <KeyValue label={t('data.coverage')}>{fmtPct(d.coverage_ratio, 1, false)}</KeyValue>
              <KeyValue label={t('data.expectedDate')} mono>{d.readiness?.expected_trading_date || DASH}</KeyValue>
              <KeyValue label={t('data.reason')} className="col-span-2 md:col-span-4">{lang === 'zh' ? (d.readiness?.reason_zh || localizeReason(d.readiness?.reason, lang)) : (d.readiness?.reason || DASH)}</KeyValue>
            </div>
            {cov && (
              <div>
                <div className="section-label mb-1">{t('data.partitionsSample')} ({cov.n_partitions_sampled})</div>
                <div className="overflow-auto max-h-[180px] border border-border rounded">
                  <table className="table-dense w-full"><thead><tr><th>{t('data.partitionCol')}</th><th className="text-right">{t('data.rows')}</th><th>{t('data.minDate')}</th><th>{t('data.maxDate')}</th></tr></thead>
                    <tbody>{(cov.partitions_sample || []).map((p: any) => <tr key={p.partition_key}><td className="mono">{p.partition_key}</td><td className="num">{fmtInt(p.rows)}</td><td className="mono text-[11px]">{p.min_date || DASH}</td><td className="mono text-[11px]">{p.max_date || DASH}</td></tr>)}</tbody></table>
                </div>
              </div>
            )}
            {(d.gaps || []).length > 0 && <div><div className="section-label mb-1.5">{t('data.gaps')} ({d.gaps.length})</div>{d.gaps.map((g: any, i: number) => <div key={i} className="panel p-2 mb-1.5"><div className="flex items-center gap-2"><Badge variant="warn" className="mono">{g.code}</Badge><span className="text-[11px] text-muted">{fmtDateTime(g.recorded_at)}</span></div><div className="text-[11.5px] text-muted mt-1 leading-[17px]">{localizeReason(g.message, lang)}</div></div>)}</div>}
            <div className="text-[11px] text-muted">{t('data.coverageNote')}</div>
          </div>
        )}
      </Drawer>
    </div>
  );
}

function CoverageTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('data-quality', '/datasets/quality');
  if (isLoading) return <LoadingPanel rows={6} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  const r = data?.readiness || {};
  const cal = r.calendar || {};
  return (
    <div className="space-y-3.5">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3.5">
        <Panel><KeyValue label={t('data.readiness')}><StatusBadge status={r.overall_status} /></KeyValue></Panel>
        <Panel><KeyValue label={t('data.expectedDate')} mono>{r.expected_trading_date || DASH}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.assessedAt')} mono>{fmtDateTime(r.assessed_at)}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.publicationCutoff')} mono>{fmtDateTime(r.publication_cutoff_cst)}</KeyValue></Panel>
      </div>
      <Panel title={t('data.readiness')} subtitle={t('data.coverageNote')} noPadding>
        <div className="overflow-auto">
          <table className="table-dense w-full">
            <thead><tr><th>{t('data.dataset')}</th><th>{t('data.readiness')}</th><th>{t('data.expectedDate')}</th><th>{t('data.latestDate')}</th><th className="text-right">{t('data.coverage')}</th><th className="text-right">{t('data.expectedSymbols')}</th><th className="text-right">{t('data.receivedSymbols')}</th><th className="text-right">{t('data.missingCount')}</th><th className="text-right">{t('data.suspendedSymbols')}</th><th className="text-right">{t('data.delistedSymbols')}</th><th>{t('data.reason')}</th></tr></thead>
            <tbody>
              {(r.datasets || []).map((d: any) => (
                <tr key={d.dataset_name}>
                  <td className="mono font-medium">{d.dataset_name}</td>
                  <td><StatusBadge status={d.readiness_status} /></td>
                  <td className="mono text-[11px] whitespace-nowrap">{d.expected_trading_date || DASH}</td>
                  <td className="mono text-[11px] whitespace-nowrap">{d.latest_date || DASH}</td>
                  <td className="num">{fmtPct(d.coverage_ratio, 1, false)}</td>
                  <td className="num">{d.expected_symbols ?? DASH}</td>
                  <td className="num">{d.received_symbols ?? DASH}</td>
                  <td className="num">{d.missing_symbols_count ?? DASH}</td>
                  <td className="num">{d.suspended_symbols_count ?? DASH}</td>
                  <td className="num">{d.delisted_symbols_count ?? DASH}</td>
                  <td className="text-[11px] text-muted max-w-[300px]" title={d.reason || ''}>{lang === 'zh' ? (d.reason_zh || localizeReason(d.reason, lang)) : (localizeReason(d.reason, lang) || DASH)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel title={t('data.calendar')}>
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2.5">
          <KeyValue label={t('data.calendarOk')}><StatusBadge status={cal.ok ? 'PASS' : 'FAIL'} /></KeyValue>
          <KeyValue label={t('data.tradingDates')}>{cal.n_dates ?? DASH}</KeyValue>
          <KeyValue label={t('data.minDate')} mono>{cal.min_date || DASH}</KeyValue>
          <KeyValue label={t('data.maxDate')} mono>{cal.max_date || DASH}</KeyValue>
          <KeyValue label={t('data.lastTradingDay2026')} mono>{cal.last_trading_day_2026 || DASH}</KeyValue>
          <KeyValue label={t('data.firstTradingDay2027')} mono>{cal.first_trading_day_2027 || DASH}</KeyValue>
          <KeyValue label={t('data.duplicateDates')}>{cal.duplicate_dates ?? DASH}</KeyValue>
          <KeyValue label={t('data.crossYearContinuous')}>{String(cal.cross_year_continuous ?? DASH)}</KeyValue>
          <KeyValue label={t('data.holidayGaps')}>{cal.holiday_gaps_count ?? DASH}</KeyValue>
          <KeyValue label={t('data.largeGaps')}>{cal.large_gaps_count ?? DASH}</KeyValue>
          <KeyValue label={t('data.issues')}>{(cal.issues || []).length}</KeyValue>
          <KeyValue label={t('data.validationSummary')}>{data?.validation_summary ? <span className="flex flex-wrap gap-1">{Object.entries(data.validation_summary).map(([k, v]) => <span key={k} className="badge badge-neutral mono">{localizeKnown(k, lang)} {String(v)}</span>)}</span> : DASH}</KeyValue>
        </div>
        {cal.note && <div className="text-[11px] text-muted mt-2">{localizeKnown(cal.note, lang)}</div>}
      </Panel>
      <InfoNote>{t('data.coverageNote')}{r.note_zh && lang === 'zh' ? ` ${r.note_zh}` : ''}</InfoNote>
      <Button size="sm" onClick={() => update({ tab: 'quality' })}>{t('data.quality')}</Button>
    </div>
  );
}

function UpdatesTab({ overview }: { overview: any }) {
  const { lang, t } = useI18n();
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const versQ = useApiQuery<any>('data-versions', '/datasets/versions', { limit: 50 });
  const versions = versQ.data?.items || [];
  const diffQ = useApiQuery<any>('version-diff', '/datasets/versions/diff', { from, to }, { enabled: !!from && !!to && from !== to });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'version_id', header: t('data.versionId'), cell: (r) => <span className="mono link">{r.version_id}</span>, accessor: (r) => r.version_id },
    { key: 'created_at', header: t('common.date'), cell: (r) => <span className="mono">{fmtDateTime(r.created_at)}</span>, accessor: (r) => r.created_at },
    { key: 'note', header: t('data.versionNote'), cell: (r) => <span className="text-muted">{r.note || DASH}</span>, accessor: (r) => r.note },
    { key: 'n_datasets', header: t('data.manifestDatasets'), align: 'right', cell: (r) => <span className="num">{r.n_datasets}</span>, accessor: (r) => r.n_datasets },
    { key: 'total_rows', header: t('data.rows'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.total_rows)}</span>, accessor: (r) => r.total_rows },
    { key: 'run_id', header: t('data.runCol'), cell: (r) => <span className="mono text-[10.5px] text-muted">{r.run_id || DASH}</span>, accessor: (r) => r.run_id },
  ], [t]);
  return (
    <div className="space-y-3.5">
      <Panel title={t('data.versions')} subtitle={t('data.diff')} noPadding
        actions={
          <div className="flex items-center gap-1.5 flex-wrap">
            <Select className="!h-7 !text-[11.5px]" value={from} onChange={(e) => setFrom(e.target.value)}><option value="">{t('data.diffFrom')}</option>{versions.map((v: any) => <option key={v.version_id} value={v.version_id}>{v.version_id}</option>)}</Select>
            <Select className="!h-7 !text-[11.5px]" value={to} onChange={(e) => setTo(e.target.value)}><option value="">{t('data.diffTo')}</option>{versions.map((v: any) => <option key={v.version_id} value={v.version_id}>{v.version_id}</option>)}</Select>
          </div>
        }
      >
        <DataTable columns={cols} rows={versions} rowKey={(r) => r.version_id} loading={versQ.isLoading} maxHeight={360} />
      </Panel>
      {from && to && from !== to && (
        <Panel title={`${t('data.diff')}: ${from} → ${to}`} noPadding>
          {diffQ.error ? <ErrorState error={diffQ.error} onRetry={() => diffQ.refetch()} /> : diffQ.isLoading ? <div className="p-3 text-[12px] text-muted">{t('common.loading')}</div> : diffQ.data && (
            <>
              <div className="flex gap-2 flex-wrap px-3.5 py-2 border-b border-border text-[11.5px] text-muted">
                <Badge variant="ok">{t('data.added')}: {diffQ.data.summary?.added}</Badge>
                <Badge variant="danger">{t('data.removed')}: {diffQ.data.summary?.removed}</Badge>
                <Badge variant="warn">{t('data.changed')}: {diffQ.data.summary?.changed}</Badge>
                <Badge variant="neutral">{t('data.unchanged')}: {diffQ.data.summary?.unchanged}</Badge>
              </div>
              <div className="overflow-auto max-h-[360px]">
                <table className="table-dense w-full">
                  <thead><tr><th>{t('data.dataset')}</th><th>{t('data.change')}</th><th className="text-right">{t('data.rowsDelta')}</th><th className="text-right">{t('data.fromRows')}</th><th className="text-right">{t('data.toRows')}</th><th>{t('data.fromMax')}</th><th>{t('data.toMax')}</th></tr></thead>
                  <tbody>{diffQ.data.datasets.filter((d: any) => d.change !== 'UNCHANGED').map((d: any) => (
                    <tr key={d.dataset}><td className="mono">{d.dataset}</td><td><Badge variant={d.change === 'ADDED' ? 'ok' : d.change === 'REMOVED' ? 'danger' : 'warn'}>{d.change}</Badge></td><td className="num">{d.rows_delta ?? DASH}</td><td className="num">{fmtInt(d.from?.rows)}</td><td className="num">{fmtInt(d.to?.rows)}</td><td className="mono text-[11px]">{d.from?.max_date || DASH}</td><td className="mono text-[11px]">{d.to?.max_date || DASH}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            </>
          )}
        </Panel>
      )}
      <Panel title={t('data.updates')} noPadding>
        <div className="overflow-auto">
          <table className="table-dense w-full">
            <thead><tr><th>{t('common.date')}</th><th>{t('data.commandCol')}</th><th>{t('common.status')}</th><th>{t('common.dataVersion')}</th><th>{t('data.errorCol')}</th></tr></thead>
            <tbody>{(overview?.recent_runs || []).map((r: any) => (
              <tr key={r.run_id}><td className="mono text-[11px] whitespace-nowrap">{fmtDateTime(r.started_at)}</td><td className="mono text-[11px]">{r.command}</td><td><StatusBadge status={r.status === 'succeeded' ? 'SUCCESS' : r.status === 'failed' ? 'FAILED' : 'WAITING'} label={r.status} /></td><td className="mono text-[11px] whitespace-nowrap">{r.data_version || DASH}</td><td className="text-[11px] text-danger">{r.error ? localizeKnown(r.error, lang) : DASH}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}

function GapsTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const { lang, t } = useI18n();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('data-gaps', '/datasets/gaps', { q: qDeb || undefined, limit: 50, offset }, { keepPrevious: true });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'dataset', header: t('data.dataset'), cell: (r) => <span className="mono">{r.dataset}</span>, accessor: (r) => r.dataset },
    { key: 'code', header: t('data.codeCol'), cell: (r) => <Badge variant="warn" className="mono">{r.code}</Badge>, accessor: (r) => r.code },
    { key: 'message', header: t('operations.message'), cell: (r) => <span className="text-[11.5px]">{localizeReason(r.message, lang)}</span>, accessor: (r) => r.message },
    { key: 'recorded_at', header: t('data.updated'), cell: (r) => <span className="mono text-[11px]">{fmtDateTime(r.recorded_at)}</span>, accessor: (r) => r.recorded_at },
  ], [t]);
  return (
    <Panel noPadding>
      <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
        <Search size={13} className="text-muted" />
        <Input className="!h-7 !text-[12px] w-[240px]" placeholder={`${t('data.dataset')} / code / message`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
        <div className="ml-auto flex items-center gap-1.5 flex-wrap">{Object.entries(data?.summary?.by_dataset || {}).map(([ds, n]) => <span key={ds} className="badge badge-neutral mono">{ds}: {String(n)}</span>)}</div>
      </div>
      {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
        <>
          <DataTable columns={cols} rows={data?.items || []} rowKey={(r, i) => `${r.dataset}-${r.code}-${i}`} loading={isLoading} maxHeight={580} />
          <Pagination page={data?.page} onChange={(o) => update({ offset: o ? String(o) : null })} />
        </>
      )}
      <div className="px-3.5 py-2 text-[11px] text-muted border-t border-border">{localizeKnown(data?.note, lang)}</div>
    </Panel>
  );
}

function QualityTab() {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('data-quality', '/datasets/quality');
  if (isLoading) return <LoadingPanel rows={7} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  return (
    <div className="space-y-3.5">
      <Panel title={t('data.validationReports')} noPadding>
        <div className="overflow-auto">
          <table className="table-dense w-full">
            <thead><tr><th>{t('data.validationCol')}</th><th>{t('data.createdCol')}</th><th>{t('data.validationStatus')}</th><th className="text-right">{t('data.errors')}</th><th className="text-right">{t('data.warnings')}</th></tr></thead>
            <tbody>{(data?.validation_reports || []).map((v: any) => (
              <tr key={v.validation_id}><td className="mono text-[11px] whitespace-nowrap">{v.validation_id}</td><td className="mono text-[11px] whitespace-nowrap">{fmtDateTime(v.created_at)}</td><td><span title={v.status}><StatusBadge status={v.status === 'passed' ? 'PASS' : v.status === 'failed' ? 'FAIL' : 'WARNING'} label={t(`status.${v.status}`)} /></span></td><td className="num">{v.errors}</td><td className="num">{v.warnings}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Panel>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('data.dataQualityFlags')}>
          <ul className="space-y-1.5">{(data?.data_quality_flags || []).map((f: string, i: number) => <li key={i} className="text-[12px] text-muted flex gap-2"><span>•</span><span>{localizeKnown(f, lang)}</span></li>)}</ul>
        </Panel>
        <Panel title={t('data.knownGaps')} subtitle={`${t('data.gaps')}: ${data?.gaps_summary?.n_gaps ?? DASH}`} noPadding>
          <div className="max-h-[300px] overflow-auto divide-y divide-border">
            {(data?.gaps_summary?.top || []).map((g: any, i: number) => (
              <div key={i} className="px-3.5 py-2"><div className="flex items-center gap-2"><span className="mono text-[11px]">{g.dataset}</span><Badge variant="warn" className="mono">{g.code}</Badge></div><div className="text-[11.5px] text-muted mt-1">{localizeReason(g.message, lang)}</div></div>
            ))}
          </div>
        </Panel>
      </div>
      <Panel title={t('data.calendar')}>
        <div className="text-[12px] text-muted">{localizeKnown(data?.readiness?.calendar?.note, lang)}</div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 mt-2">
          <KeyValue label={t('data.calendarOk')}><StatusBadge status={data?.readiness?.calendar?.ok ? 'PASS' : 'FAIL'} /></KeyValue>
          <KeyValue label={t('data.tradingDates')}>{data?.readiness?.calendar?.n_dates ?? DASH}</KeyValue>
          <KeyValue label={t('data.minDate')} mono>{data?.readiness?.calendar?.min_date || DASH}</KeyValue>
          <KeyValue label={t('data.maxDate')} mono>{data?.readiness?.calendar?.max_date || DASH}</KeyValue>
        </div>
      </Panel>
    </div>
  );
}

function FailuresTab() {
  const { lang, t } = useI18n();
  const failQ = useApiQuery<any>('data-failures', '/datasets/failures');
  const latQ = useApiQuery<any>('data-latency', '/datasets/provider-latency');
  if (failQ.isLoading) return <LoadingPanel rows={7} />;
  if (failQ.error) return <Panel><ErrorState error={failQ.error} onRetry={() => failQ.refetch()} /></Panel>;
  const f = failQ.data || {};
  return (
    <div className="space-y-3.5">
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={`${t('data.partialJobs')} (${f.n_partial_or_failed_jobs ?? 0})`} noPadding>
          <div className="overflow-auto max-h-[300px]">
            <table className="table-dense w-full">
              <thead><tr><th>{t('data.jobCol')}</th><th>{t('data.commandCol')}</th><th>{t('common.status')}</th><th>{t('data.startedCol')}</th><th>{t('data.failureReasons')}</th></tr></thead>
              <tbody>{(f.partial_or_failed_jobs || []).map((j: any) => (
                <tr key={j.job_id}>
                  <td className="mono text-[11px]"><span className="block truncate max-w-[124px] whitespace-nowrap" title={j.job_id}>{shortRunId(j.job_id, 14, 9)}</span></td>
                  <td className="mono text-[11px] whitespace-nowrap">{j.command}</td>
                  <td><StatusBadge status={j.status === 'partial' ? 'PARTIAL' : j.status === 'failed' ? 'FAILED' : 'WAITING'} label={t(`status.${j.status}`)} /></td>
                  <td className="mono text-[11px] whitespace-nowrap">{fmtDateTime(j.started_at)}</td>
                  <td className="text-[11px] text-danger">{j.error ? localizeKnown(j.error, lang) : DASH}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>
        <Panel title={t('data.readinessIssues')} subtitle={t('data.expectedDate')} noPadding>
          <div className="max-h-[300px] overflow-auto divide-y divide-border">
            {(f.readiness_issues || []).length === 0 ? <EmptyState title={t('data.calendarOk')} /> : (f.readiness_issues || []).map((r: any) => (
              <div key={r.dataset} className="px-3.5 py-2.5">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="mono text-[12px] font-medium">{r.dataset}</span>
                  <StatusBadge status={r.status} />
                  <span className="text-[11px] text-muted mono ml-auto">{t('data.expectedDate')} {r.expected_trading_date || DASH} · {t('data.latestDate')} {r.latest_date || DASH}</span>
                </div>
                <div className="text-[11.5px] text-muted mt-1 leading-[17px]">{lang === 'zh' ? (r.reason_zh || localizeReason(r.reason, lang)) : localizeReason(r.reason, lang)}</div>
              </div>
            ))}
          </div>
        </Panel>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('data.runErrors')} noPadding>
          {(f.run_errors || []).length === 0 ? <EmptyState title={t('data.noValidationErrors')} /> : (
            <div className="overflow-auto"><table className="table-dense w-full"><thead><tr><th>{t('data.runCol')}</th><th>{t('data.commandCol')}</th><th>{t('data.startedCol')}</th><th>{t('data.errorCol')}</th></tr></thead>
              <tbody>{f.run_errors.map((r: any) => <tr key={r.run_id}><td className="mono text-[11px]">{r.run_id}</td><td className="mono text-[11px]">{r.command}</td><td className="mono text-[11px]">{fmtDateTime(r.started_at)}</td><td className="text-[11px] text-danger">{localizeKnown(r.error, lang)}</td></tr>)}</tbody></table></div>
          )}
        </Panel>
        <Panel title={t('data.checksValidation')}>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
            {Object.entries(f.checkpoint_status || {}).map(([k, v]) => <KeyValue key={k} label={localizeKnown(k, lang)}><span title={k}>{fmtInt(v)}</span></KeyValue>)}
          </div>
          <div className="mt-3 space-y-1">
            {(f.failed_or_warning_validation || []).length === 0 && <div className="text-[12px] text-muted">{DASH}</div>}
            {(f.failed_or_warning_validation || []).map((v: any) => <div key={v.validation_id} className="flex items-center gap-2 text-[11.5px] flex-wrap"><StatusBadge status={v.status === 'failed' ? 'FAIL' : 'WARNING'} label={v.status} /><span className="mono text-muted">{v.validation_id}</span><span>{t('data.pageErrors', { e: v.errors, w: v.warnings })}</span><span className="mono text-muted ml-auto">{fmtDateTime(v.created_at)}</span></div>)}
          </div>
          <div className="mt-2 text-[11px] text-muted">{lang === 'zh' ? (f.notes_zh || []).join(' ') : (f.notes || []).join(' ')}</div>
        </Panel>
      </div>
      <Panel title={t('data.providerLatency')} subtitle={localizeKnown(latQ.data?.note, lang)}>
        {latQ.error ? <ErrorState error={latQ.error} onRetry={() => latQ.refetch()} /> : (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
            <div className="overflow-auto min-w-0 max-w-full">
              <table className="table-dense w-full">
                <thead><tr><th>{t('data.provider')}</th><th className="text-right">{t('data.records')}</th><th className="text-right">{t('data.avgLatency')}</th><th className="text-right">{t('data.maxLatency')}</th><th className="text-right">{t('data.errors')}</th></tr></thead>
                <tbody>{(latQ.data?.by_provider || []).map((p: any) => (
                  <tr key={p.provider}><td className="mono">{p.provider}</td><td className="num">{fmtInt(p.n_records)}</td><td className="num">{fmtNum(p.avg_latency_s, 3)}s</td><td className="num">{fmtNum(p.max_latency_s, 2)}s</td><td className="num">{p.n_errors}</td></tr>
                ))}</tbody>
              </table>
            </div>
            <div className="overflow-auto min-w-0 max-w-full">
              <table className="table-dense w-full">
                <thead><tr><th>{t('data.slowestSources')}</th><th>{t('data.provider')}</th><th className="text-right">{t('data.avgLatency')}</th><th className="text-right">{t('data.maxLatency')}</th><th className="text-right">{t('data.nCol')}</th></tr></thead>
                <tbody>{(latQ.data?.slowest_sources || []).map((p: any, i: number) => (
                  <tr key={i}><td className="mono text-[11px]">{p.source_function}</td><td className="text-[11px] text-muted">{p.provider}</td><td className="num">{fmtNum(p.avg_latency_s, 2)}s</td><td className="num">{fmtNum(p.max_latency_s, 2)}s</td><td className="num">{p.n_records}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </div>
        )}
      </Panel>
    </div>
  );
}

function SuspensionTab() {
  const { lang, t } = useI18n();
  const { data, isLoading, error, refetch } = useApiQuery<any>('data-suspension', '/datasets/suspension-classification');
  if (isLoading) return <LoadingPanel rows={6} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  const u = data?.stock_universe || {};
  return (
    <div className="space-y-3.5">
      <div className="grid grid-cols-2 md:grid-cols-4 min-[1321px]:grid-cols-8 gap-3.5">
        <Panel><KeyValue label={t('data.expectedDate')} mono>{data?.expected_trading_date || DASH}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.stockUniverseStatus')}><StatusBadge status={u.readiness_status} /></KeyValue></Panel>
        <Panel><KeyValue label={t('data.expectedSymbols')}>{u.expected_symbols ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.receivedSymbols')}>{u.received_symbols ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.missingSymbols')}>{u.missing_symbols_count ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.suspendedSymbols')}>{u.suspended_symbols_count ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.delistedSymbols')}>{u.delisted_symbols_count ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label={t('data.newlyListed')}>{u.newly_listed_symbols_count ?? DASH}</KeyValue></Panel>
      </div>
      <InfoNote tone="warn">{lang === 'zh' ? (data?.st_note_zh || t('data.stNote')) : t('data.stNote')} {lang === 'zh' ? (data?.limit_status_note_zh || t('data.limitNote')) : t('data.limitNote')}</InfoNote>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('data.classificationRules')} noPadding>
          <div className="overflow-auto">
            <table className="table-dense w-full">
              <thead><tr><th>{t('data.classCol')}</th><th>{t('data.meaningCol')}</th></tr></thead>
              <tbody>{(data?.classification_rules || []).map((r: any) => <tr key={r.class}><td><Badge variant={r.class === 'SUSPENDED' ? 'warn' : r.class === 'MISSING_BAR' ? 'danger' : 'neutral'} className="mono">{r.class}</Badge></td><td className="text-[11.5px] text-muted">{lang === 'zh' ? (r.meaning_zh || r.meaning) : r.meaning}</td></tr>)}</tbody>
            </table>
          </div>
        </Panel>
        <Panel title={t('data.suspensionRecords')} subtitle={`${t('data.records')}: ${data?.n_suspension_records ?? DASH}`} noPadding>
          <div className="overflow-auto max-h-[300px]">
            <table className="table-dense w-full">
              <thead><tr><th>{t('common.symbol')}</th><th>{t('common.name')}</th><th>{t('data.exchange')}</th><th>{t('data.startCol')}</th><th>{t('data.endCol')}</th><th>{t('data.resumeCol')}</th><th>{t('data.reason')}</th></tr></thead>
              <tbody>{(data?.suspension_records_sample || []).map((r: any, i: number) => (
                <tr key={i}><td className="mono">{r.symbol}</td><td>{r.name}</td><td>{r.exchange}</td><td className="mono text-[11px] whitespace-nowrap">{r.suspend_start || DASH}</td><td className="mono text-[11px] whitespace-nowrap">{r.suspend_end || DASH}</td><td className="mono text-[11px] whitespace-nowrap">{r.resume_date || DASH}</td><td className="text-[11px] text-muted">{localizeReason(r.reason, lang) || DASH}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>
      </div>
      <Panel title={t('data.indexReadiness')}>
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
          <KeyValue label={t('data.readiness')}><StatusBadge status={data?.index_symbols?.readiness_status} /></KeyValue>
          <KeyValue label={t('data.requiredCol')}>{(data?.index_symbols?.required || []).join(', ') || DASH}</KeyValue>
          <KeyValue label={t('data.receivedCol')}>{data?.index_symbols?.received ?? DASH}</KeyValue>
          <KeyValue label={t('data.missingCol')}>{data?.index_symbols?.missing_count ?? DASH}</KeyValue>
          <KeyValue label={t('data.reason')}>{localizeReason(data?.index_symbols?.reason, lang) || DASH}</KeyValue>
        </div>
      </Panel>
    </div>
  );
}

function MarketTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const theme = useChartTheme();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const stockQ = useApiQuery<any>('market-stocks', '/market/stocks', { q: qDeb || undefined, limit: 20 });
  const idxQ = useApiQuery<any>('market-indexes', '/market/indexes');
  const symbol = filters.stock || '';
  const adjust = filters.adjust || 'none';
  const order = filters.order || 'desc';
  const barOffset = Number(filters.bar_offset || 0) || 0;
  const barsQ = useApiQuery<any>(`market-bars-${symbol}-${adjust}-${order}-${barOffset}`, `/market/stocks/${symbol}/bars`, { start: filters.start || undefined, end: filters.end || undefined, limit: 120, offset: barOffset, order, adjust, ma: '5,10,20,60' }, { enabled: !!symbol && /^\d{6}$/.test(symbol), keepPrevious: true });
  const bars = barsQ.data?.rows || [];

  const chartOption = useMemo(() => {
    if (!bars.length) return null;
    const asc = [...bars].sort((a: any, b: any) => (a.date < b.date ? -1 : 1));
    const dates = asc.map((r: any) => r.date);
    const candle = asc.map((r: any) => [r.open, r.close, r.low, r.high]);
    const vols = asc.map((r: any, i: number) => ({ value: r.volume, itemStyle: { color: (r.close ?? 0) >= (r.open ?? 0) ? theme.up : theme.down, opacity: 0.7 } }));
    return {
      animation: false,
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      grid: [{ left: 60, right: 16, top: 34, bottom: 96 }, { left: 60, right: 16, height: 48, bottom: 42 }],
      legend: { top: 0, right: 0, textStyle: { color: theme.text, fontSize: 11 }, itemWidth: 14, itemHeight: 8, data: ['K-line', 'MA5', 'MA10', 'MA20', 'MA60'] },
      tooltip: {
        ...baseTooltip(theme),
        trigger: 'axis',
        axisPointer: { type: 'cross', lineStyle: { color: theme.axis } },
        formatter: (params: any[]) => {
          const idx = params?.[0]?.dataIndex;
          const r = asc[idx];
          if (!r) return '';
          const ma = (w: string) => (isNum(r[w]) ? fmtNum(r[w], 2) : DASH);
          return `<div style="font-family:Inter,PingFang SC;font-size:11.5px;line-height:18px">
            <b>${r.date}</b><br/>开 ${fmtNum(r.open, 2)} 高 ${fmtNum(r.high, 2)} 低 ${fmtNum(r.low, 2)} 收 ${fmtNum(r.close, 2)}<br/>
            涨跌 ${fmtPct(isNum(r.pct_chg_pct) ? r.pct_chg_pct / 100 : null)} · 成交量 ${fmtInt(r.volume)} · 成交额 ${fmtNumberShort(r.amount)}<br/>
            MA5 ${ma('ma5')} · MA10 ${ma('ma10')} · MA20 ${ma('ma20')} · MA60 ${ma('ma60')}
          </div>`;
        },
      },
      xAxis: [
        { type: 'category', data: dates, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { ...baseAxis(theme).axisLabel, hideOverlap: true, formatter: (v: string) => v.slice(5) } },
        { type: 'category', gridIndex: 1, data: dates, ...baseAxis(theme), splitLine: { show: false }, axisLabel: { show: false } },
      ],
      yAxis: [
        { scale: true, ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => v.toFixed(2) } },
        { gridIndex: 1, scale: true, ...baseAxis(theme), axisLabel: { ...baseAxis(theme).axisLabel, formatter: (v: number) => fmtNumberShort(v) }, splitNumber: 2 },
      ],
      dataZoom: [{ type: 'inside', xAxisIndex: [0, 1], start: 0, end: 100 }, { type: 'slider', xAxisIndex: [0, 1], height: 16, bottom: 10, textStyle: { color: theme.text, fontSize: 10 } }],
      series: [
        { name: 'K-line', type: 'candlestick', data: candle, itemStyle: { color: theme.up, color0: theme.down, borderColor: theme.up, borderColor0: theme.down }, barMaxWidth: 12 },
        { name: 'MA5', type: 'line', showSymbol: false, data: asc.map((r: any) => r.ma5), lineStyle: { width: 1.2, color: theme.palette[0] } },
        { name: 'MA10', type: 'line', showSymbol: false, data: asc.map((r: any) => r.ma10), lineStyle: { width: 1.2, color: theme.palette[3] } },
        { name: 'MA20', type: 'line', showSymbol: false, data: asc.map((r: any) => r.ma20), lineStyle: { width: 1.2, color: theme.palette[2] } },
        { name: 'MA60', type: 'line', showSymbol: false, data: asc.map((r: any) => r.ma60), lineStyle: { width: 1.2, color: theme.palette[5] } },
        { name: 'Volume', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: vols, barMaxWidth: 10 },
      ],
    };
  }, [bars, theme]);

  const src = barsQ.data;
  return (
    <div className="space-y-3">
      <Panel title={t('data.stockSearch')} subtitle={t('data.noStockSelected')}>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
            <Input className="!h-8 pl-7 w-[220px]" placeholder={t('data.codeOrName')} value={qInput} onChange={(e) => setQInput(e.target.value)} />
          </div>
          <div className="flex flex-wrap gap-1">
            {(stockQ.data?.items || []).slice(0, 12).map((s: any) => (
              <button key={s.symbol} type="button" onClick={() => { update({ stock: s.symbol, bar_offset: null }); setQInput(''); }} className={`badge ${symbol === s.symbol ? 'badge-blue' : 'badge-neutral'} cursor-pointer`}>
                <span className="mono">{s.symbol}</span> {s.name}
              </button>
            ))}
          </div>
          {symbol && (
            <>
              <Input type="date" className="!h-8" value={filters.start || ''} onChange={(e) => update({ start: e.target.value || null, bar_offset: null })} aria-label={t('data.startDate')} />
              <span className="text-muted">→</span>
              <Input type="date" className="!h-8" value={filters.end || ''} onChange={(e) => update({ end: e.target.value || null, bar_offset: null })} aria-label={t('data.endDate')} />
              <Select className="!h-8" value={adjust} onChange={(e) => update({ adjust: e.target.value === 'none' ? null : e.target.value, bar_offset: null })} aria-label={t('data.adjust')}>
                <option value="none">{t('data.adjustNone')}</option>
                <option value="qfq">{t('data.adjustQfq')}</option>
                <option value="hfq">{t('data.adjustHfq')}</option>
              </Select>
              <Select className="!h-8" value={order} onChange={(e) => update({ order: e.target.value === 'desc' ? null : e.target.value, bar_offset: null })}>
                <option value="desc">Desc</option>
                <option value="asc">Asc</option>
              </Select>
            </>
          )}
        </div>
        {(idxQ.data?.items || []).length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
            <span>Indices:</span>
            {(idxQ.data?.items || []).map((i: any) => <span key={i.symbol} className="badge badge-neutral"><span className="mono">{i.symbol}</span> {i.name} <span className="opacity-60">{i.min_date}..{i.max_date}</span></span>)}
          </div>
        )}
      </Panel>
      {!symbol ? <Panel><EmptyState title={t('data.selectStock')} hint={t('data.noStockSelected')} icon={<LineChart size={22} />} /></Panel> : barsQ.error ? <Panel><ErrorState error={barsQ.error} onRetry={() => barsQ.refetch()} /></Panel> : (
        <>
          <Panel
            title={<span className="flex items-center gap-2"><span className="mono">{symbol}</span><span>{src?.name || ''}</span>{(src?.industry || src?.board) && <Badge variant="neutral">{src?.industry || src?.board}</Badge>}</span>}
            subtitle={src ? `${src.available_range?.min_date} → ${src.available_range?.max_date} · ${fmtInt(src.available_range?.rows)} ${t('common.rows')} · ${t('data.adjust')}: ${src.adjustment} (${src.ma_basis}) · ${t('data.source')}: ${src.source || DASH}` : undefined}
          >
            {barsQ.isLoading && !bars.length ? <LoadingPanel rows={5} height={340} /> : chartOption ? <LazyChart option={chartOption} height={400} ariaLabel="kline" /> : <EmptyState title={t('common.noData')} />}
            {src?.adjustment_note && <div className="text-[11px] text-muted mt-1">{src.adjustment_note}</div>}
            {src?.note && <div className="text-[11px] text-muted mt-0.5">{src.note}</div>}
          </Panel>
          <Panel title={`${t('data.kline')} · ${t('common.details')}`} noPadding>
            <div className="overflow-auto max-h-[420px]">
              <table className="table-dense w-full">
                <thead><tr><th>{t('common.date')}</th><th className="text-right">{t('data.open')}</th><th className="text-right">{t('data.high')}</th><th className="text-right">{t('data.low')}</th><th className="text-right">{t('data.close')}</th><th className="text-right">{t('data.adjClose')}</th><th className="text-right">{t('data.pctChg')}</th><th className="text-right">{t('data.volume')}</th><th className="text-right">{t('data.amount')}</th><th className="text-right">MA5</th><th className="text-right">MA10</th><th className="text-right">MA20</th><th className="text-right">MA60</th><th>{t('data.source')}</th></tr></thead>
                <tbody>{bars.map((r: any) => (
                  <tr key={r.date}>
                    <td className="mono">{r.date}</td>
                    <td className="num">{fmtNum(r.open, 2)}</td><td className="num">{fmtNum(r.high, 2)}</td><td className="num">{fmtNum(r.low, 2)}</td><td className="num">{fmtNum(r.close, 2)}</td>
                    <td className="num">{fmtNum(r.adjusted_close, 2)}</td>
                    <td className={`num ${toneClass(r.pct_chg_pct)}`}>{isNum(r.pct_chg_pct) ? `${r.pct_chg_pct > 0 ? '▲' : r.pct_chg_pct < 0 ? '▼' : ''}${fmtNum(r.pct_chg_pct, 2)}%` : DASH}</td>
                    <td className="num">{fmtInt(r.volume)}</td><td className="num">{fmtNum(r.amount, 0)}</td>
                    <td className="num">{fmtNum(r.ma5, 2)}</td><td className="num">{fmtNum(r.ma10, 2)}</td><td className="num">{fmtNum(r.ma20, 2)}</td><td className="num">{fmtNum(r.ma60, 2)}</td>
                    <td className="text-[10.5px] text-muted mono truncate max-w-[120px]" title={r.source}>{r.source}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <Pagination page={barsQ.data?.page} onChange={(o) => update({ bar_offset: o ? String(o) : null })} />
          </Panel>
        </>
      )}
    </div>
  );
}

function fmtNumberShort(v: any): string {
  if (!isNum(v)) return DASH;
  if (Math.abs(v) >= 1e8) return `${(v / 1e8).toFixed(2)}亿`;
  if (Math.abs(v) >= 1e4) return `${(v / 1e4).toFixed(1)}万`;
  return v.toFixed(0);
}
