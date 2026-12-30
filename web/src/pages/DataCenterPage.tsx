import { useMemo, useState } from 'react';
import { Database, Download, FileWarning, Filter, LineChart, Search, Server, ShieldAlert } from 'lucide-react';
import { useApiQuery, useDebounced } from '../api/hooks';
import LazyChart from '../charts/LazyChart';
import { DataTable, type DataColumn } from '../components/DataTable';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, Button, Drawer, EmptyState, ErrorState, InfoNote, Input, JsonBlock, KeyValue, Kpi, LoadingPanel, Panel, Pagination, Select, StatusBadge, Tabs } from '../components/ui';
import { useT } from '../i18n';
import { useUrlParams } from '../hooks/useUrlState';
import { baseAxis, baseTooltip, useChartTheme } from '../lib/chartTheme';
import { DASH, fmtBytes, fmtDate, fmtDateTime, fmtInt, fmtMoney, fmtNum, fmtPct, fmtSeconds, isNum, toneClass } from '../lib/format';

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
        <section className="panel grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 divide-x divide-y xl:divide-y-0 divide-border mb-3.5">
          <Kpi label={t('data.stockCount')} value={<span className="text-left">{fmtInt(k.stock_count)}</span>} />
          <Kpi label={t('data.historyRows')} value={<span className="text-left">{fmtInt(k.history_rows)}</span>} sub={`total all datasets: ${fmtInt(k.total_dataset_rows)}`} />
          <Kpi label={t('data.dateRange')} value={<span className="text-left mono text-[11.5px] leading-5 whitespace-normal">{k.earliest_date || DASH}<br/>→ {k.latest_date || DASH}</span>} />
          <Kpi label={t('data.indexCount')} value={<span className="text-left">{fmtInt(k.index_count)}</span>} sub={`${t('data.indexBars')} latest: ${k.latest_index_date || DASH}`} />
          <Kpi label={t('data.datasetCount')} value={<span className="text-left">{fmtInt(k.dataset_count)}</span>} sub={`${t('data.gaps')}: ${k.gaps_total ?? DASH}`} />
          <Kpi label={t('data.dataVersion')} value={<span className="text-left mono text-[12px] break-all">{k.data_version || DASH}</span>} sub={fmtDateTime(k.data_version_created_at)} />
          <Kpi label={t('data.storage')} value={<span className="text-left">{fmtBytes(k.storage?.data_dir_bytes)}</span>} sub={`artifacts: ${fmtBytes(k.storage?.artifacts_dir_bytes)}`} hint={k.storage?.note} />
          <Kpi label={t('data.lastUpdate')} value={<span className="text-left mono text-[14px]">{fmtDateTime(k.last_update_at).slice(5, 16)}</span>} sub={`${t('data.readiness')}: ${k.readiness_overall || DASH} · ${fmtDate(k.readiness_expected_trading_date)}`} />
        </section>
      )}
      <Tabs className="mb-3.5" value={tab} onChange={(v) => update({ tab: v === 'datasets' ? null : v, offset: null })} items={TABS.map((x) => ({ key: x, label: t(`data.tabs.${x}`) }))} />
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
  const t = useT();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('datasets', '/datasets', { q: qDeb || undefined, limit: 50, offset }, { keepPrevious: true });
  const detailQ = useApiQuery<any>(`dataset-${filters.dataset}`, `/datasets/${filters.dataset}`, undefined, { enabled: !!filters.dataset });
  const covQ = useApiQuery<any>(`dataset-cov-${filters.dataset}`, `/datasets/${filters.dataset}/coverage`, undefined, { enabled: !!filters.dataset });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'dataset', header: t('data.dataset'), cell: (r) => <span className="mono link">{r.dataset}</span>, accessor: (r) => r.dataset },
    { key: 'label', header: t('common.name'), cell: (r) => <span className="text-[11.5px]">{r.label}</span>, accessor: (r) => r.label },
    { key: 'logical_group', header: t('data.logicalGroup'), cell: (r) => <Badge variant="neutral">{r.logical_group}</Badge>, accessor: (r) => r.logical_group },
    { key: 'rows', header: t('data.rows'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.rows)}</span>, accessor: (r) => r.rows },
    { key: 'files', header: t('data.files'), align: 'right', cell: (r) => <span className="num">{fmtInt(r.files)}</span>, accessor: (r) => r.files },
    { key: 'min_date', header: t('data.minDate'), cell: (r) => <span className="mono text-[11px] whitespace-nowrap">{r.min_date || DASH}</span>, accessor: (r) => r.min_date, width: 96 },
    { key: 'max_date', header: t('data.maxDate'), cell: (r) => <span className="mono text-[11px] whitespace-nowrap">{r.max_date || DASH}</span>, accessor: (r) => r.max_date, width: 96 },
    { key: 'readiness_status', header: t('data.readiness'), cell: (r) => r.readiness_status ? <StatusBadge status={r.readiness_status} /> : <span className="text-muted">{DASH}</span>, accessor: (r) => r.readiness_status },
    { key: 'coverage_ratio', header: t('data.coverage'), align: 'right', cell: (r) => <span className="num">{fmtPct(r.coverage_ratio, 1, false)}</span>, accessor: (r) => r.coverage_ratio },
    { key: 'gaps_count', header: t('data.gaps'), align: 'right', cell: (r) => <span className="num">{r.gaps_count}</span>, accessor: (r) => r.gaps_count },
    { key: 'updated_at', header: t('data.updated'), cell: (r) => <span className="mono text-[11px] whitespace-nowrap">{fmtDateTime(r.updated_at).slice(0, 16)}</span>, accessor: (r) => r.updated_at, width: 120 },
  ], [t]);
  const d = detailQ.data?.dataset;
  const cov = covQ.data;
  return (
    <div className="space-y-3">
      <Panel noPadding>
        <div className="flex flex-wrap items-center gap-2 px-3.5 py-2.5 border-b border-border">
          <Search size={13} className="text-muted" />
          <Input className="!h-7 !text-[12px] w-[240px]" placeholder={`${t('data.dataset')} / group`} value={qInput} onChange={(e) => { setQInput(e.target.value); update({ q: e.target.value || null, offset: null }); }} />
          <div className="flex items-center gap-1 flex-wrap ml-2">
            {Object.entries(data?.facets?.groups || {}).map(([g, n]) => <span key={g} className="badge badge-neutral">{g} <span className="mono opacity-70">{String(n)}</span></span>)}
          </div>
        </div>
        {error ? <ErrorState error={error} onRetry={() => refetch()} /> : data && data.total === 0 && !isLoading ? <EmptyState title={t('common.noResults')} /> : (
          <>
            <DataTable columns={cols} rows={data?.items || []} rowKey={(r) => r.dataset} onRowClick={(r) => update({ dataset: r.dataset })} loading={isLoading} maxHeight={560} />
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
              <KeyValue label={t('data.reason')} className="col-span-2 md:col-span-4">{d.readiness?.reason || DASH}</KeyValue>
            </div>
            {cov && (
              <div>
                <div className="section-label mb-1">{t('data.partitionsSample')} ({cov.n_partitions_sampled})</div>
                <div className="overflow-auto max-h-[180px] border border-border rounded">
                  <table className="table-dense w-full"><thead><tr><th>Partition</th><th className="text-right">{t('data.rows')}</th><th>{t('data.minDate')}</th><th>{t('data.maxDate')}</th></tr></thead>
                    <tbody>{(cov.partitions_sample || []).map((p: any) => <tr key={p.partition_key}><td className="mono">{p.partition_key}</td><td className="num">{fmtInt(p.rows)}</td><td className="mono text-[11px]">{p.min_date || DASH}</td><td className="mono text-[11px]">{p.max_date || DASH}</td></tr>)}</tbody></table>
                </div>
              </div>
            )}
            {(d.gaps || []).length > 0 && <div><div className="section-label mb-1.5">{t('data.gaps')} ({d.gaps.length})</div>{d.gaps.map((g: any, i: number) => <div key={i} className="panel p-2 mb-1.5"><div className="flex items-center gap-2"><Badge variant="warn" className="mono">{g.code}</Badge><span className="text-[11px] text-muted">{fmtDateTime(g.recorded_at)}</span></div><div className="text-[11.5px] text-muted mt-1 leading-[17px]">{g.message}</div></div>)}</div>}
            <div className="text-[11px] text-muted">{t('data.coverageNote')}</div>
          </div>
        )}
      </Drawer>
    </div>
  );
}

function CoverageTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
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
        <Panel><KeyValue label="Assessed at" mono>{fmtDateTime(r.assessed_at)}</KeyValue></Panel>
        <Panel><KeyValue label="Publication cutoff (CST)" mono>{fmtDateTime(r.publication_cutoff_cst)}</KeyValue></Panel>
      </div>
      <Panel title={t('data.readiness')} subtitle={t('data.coverageNote')} noPadding>
        <div className="overflow-auto">
          <table className="table-dense w-full">
            <thead><tr><th>{t('data.dataset')}</th><th>{t('data.readiness')}</th><th>{t('data.expectedDate')}</th><th>{t('data.latestDate')}</th><th className="text-right">{t('data.coverage')}</th><th className="text-right">Expected</th><th className="text-right">Received</th><th className="text-right">{t('data.missingCount')}</th><th className="text-right">Suspended</th><th className="text-right">Delisted</th><th>{t('data.reason')}</th></tr></thead>
            <tbody>
              {(r.datasets || []).map((d: any) => (
                <tr key={d.dataset_name}>
                  <td className="mono font-medium">{d.dataset_name}</td>
                  <td><StatusBadge status={d.readiness_status} /></td>
                  <td className="mono text-[11px]">{d.expected_trading_date || DASH}</td>
                  <td className="mono text-[11px]">{d.latest_date || DASH}</td>
                  <td className="num">{fmtPct(d.coverage_ratio, 1, false)}</td>
                  <td className="num">{d.expected_symbols ?? DASH}</td>
                  <td className="num">{d.received_symbols ?? DASH}</td>
                  <td className="num">{d.missing_symbols_count ?? DASH}</td>
                  <td className="num">{d.suspended_symbols_count ?? DASH}</td>
                  <td className="num">{d.delisted_symbols_count ?? DASH}</td>
                  <td className="text-[11px] text-muted max-w-[280px]">{d.reason || DASH}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel title={t('data.calendar')}>
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2.5">
          <KeyValue label="OK"><StatusBadge status={cal.ok ? 'PASS' : 'FAIL'} /></KeyValue>
          <KeyValue label="Trading dates">{cal.n_dates ?? DASH}</KeyValue>
          <KeyValue label={t('data.minDate')} mono>{cal.min_date || DASH}</KeyValue>
          <KeyValue label={t('data.maxDate')} mono>{cal.max_date || DASH}</KeyValue>
          <KeyValue label="Last trading day 2026" mono>{cal.last_trading_day_2026 || DASH}</KeyValue>
          <KeyValue label="First trading day 2027" mono>{cal.first_trading_day_2027 || DASH}</KeyValue>
          <KeyValue label="Duplicate dates">{cal.duplicate_dates ?? DASH}</KeyValue>
          <KeyValue label="Cross-year continuous">{String(cal.cross_year_continuous ?? DASH)}</KeyValue>
          <KeyValue label="Holiday gaps">{cal.holiday_gaps_count ?? DASH}</KeyValue>
          <KeyValue label="Large gaps">{cal.large_gaps_count ?? DASH}</KeyValue>
          <KeyValue label="Issues">{(cal.issues || []).length}</KeyValue>
          <KeyValue label={t('data.quality')}>{data?.validation_summary ? JSON.stringify(data.validation_summary) : DASH}</KeyValue>
        </div>
        {cal.note && <div className="text-[11px] text-muted mt-2">{cal.note}</div>}
      </Panel>
      <InfoNote>{t('data.coverageNote')}</InfoNote>
      <Button size="sm" onClick={() => update({ tab: 'quality' })}>{t('data.quality')}</Button>
    </div>
  );
}

function UpdatesTab({ overview }: { overview: any }) {
  const t = useT();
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
    { key: 'run_id', header: 'Run', cell: (r) => <span className="mono text-[10.5px] text-muted">{r.run_id || DASH}</span>, accessor: (r) => r.run_id },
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
                  <thead><tr><th>{t('data.dataset')}</th><th>{t('data.change')}</th><th className="text-right">{t('data.rowsDelta')}</th><th className="text-right">From rows</th><th className="text-right">To rows</th><th>From max</th><th>To max</th></tr></thead>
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
        <table className="table-dense w-full">
          <thead><tr><th>{t('common.date')}</th><th>Command</th><th>Status</th><th>{t('common.dataVersion')}</th><th>Error</th></tr></thead>
          <tbody>{(overview?.recent_runs || []).map((r: any) => (
            <tr key={r.run_id}><td className="mono text-[11px]">{fmtDateTime(r.started_at)}</td><td className="mono text-[11px]">{r.command}</td><td><StatusBadge status={r.status === 'succeeded' ? 'SUCCESS' : r.status === 'failed' ? 'FAILED' : 'WAITING'} label={r.status} /></td><td className="mono text-[11px]">{r.data_version || DASH}</td><td className="text-[11px] text-danger">{r.error || DASH}</td></tr>
          ))}</tbody>
        </table>
      </Panel>
    </div>
  );
}

function GapsTab({ filters, update }: { filters: Record<string, string>; update: (p: Record<string, string | null>) => void }) {
  const t = useT();
  const [qInput, setQInput] = useState(filters.q || '');
  const qDeb = useDebounced(qInput, 250);
  const offset = Number(filters.offset || 0) || 0;
  const { data, isLoading, error, refetch } = useApiQuery<any>('data-gaps', '/datasets/gaps', { q: qDeb || undefined, limit: 50, offset }, { keepPrevious: true });
  const cols = useMemo<DataColumn<any>[]>(() => [
    { key: 'dataset', header: t('data.dataset'), cell: (r) => <span className="mono">{r.dataset}</span>, accessor: (r) => r.dataset },
    { key: 'code', header: 'Code', cell: (r) => <Badge variant="warn" className="mono">{r.code}</Badge>, accessor: (r) => r.code },
    { key: 'message', header: t('operations.message'), cell: (r) => <span className="text-[11.5px]">{r.message}</span>, accessor: (r) => r.message },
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
      <div className="px-3.5 py-2 text-[11px] text-muted border-t border-border">{data?.note}</div>
    </Panel>
  );
}

function QualityTab() {
  const t = useT();
  const { data, isLoading, error, refetch } = useApiQuery<any>('data-quality', '/datasets/quality');
  if (isLoading) return <LoadingPanel rows={7} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  return (
    <div className="space-y-3.5">
      <Panel title={t('data.validationReports')} noPadding>
        <table className="table-dense w-full">
          <thead><tr><th>Validation</th><th>Created</th><th>{t('data.validationStatus')}</th><th className="text-right">Errors</th><th className="text-right">Warnings</th></tr></thead>
          <tbody>{(data?.validation_reports || []).map((v: any) => (
            <tr key={v.validation_id}><td className="mono text-[11px]">{v.validation_id}</td><td className="mono text-[11px]">{fmtDateTime(v.created_at)}</td><td><StatusBadge status={v.status === 'passed' ? 'PASS' : v.status === 'failed' ? 'FAIL' : 'WARNING'} label={v.status} /></td><td className="num">{v.errors}</td><td className="num">{v.warnings}</td></tr>
          ))}</tbody>
        </table>
      </Panel>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('data.dataQualityFlags')}>
          <ul className="space-y-1.5">{(data?.data_quality_flags || []).map((f: string, i: number) => <li key={i} className="text-[12px] text-muted flex gap-2"><span>•</span><span>{f}</span></li>)}</ul>
        </Panel>
        <Panel title={t('data.knownGaps')} subtitle={`${t('data.gaps')}: ${data?.gaps_summary?.n_gaps ?? DASH}`} noPadding>
          <div className="max-h-[300px] overflow-auto divide-y divide-border">
            {(data?.gaps_summary?.top || []).map((g: any, i: number) => (
              <div key={i} className="px-3.5 py-2"><div className="flex items-center gap-2"><span className="mono text-[11px]">{g.dataset}</span><Badge variant="warn" className="mono">{g.code}</Badge></div><div className="text-[11.5px] text-muted mt-1">{g.message}</div></div>
            ))}
          </div>
        </Panel>
      </div>
      <Panel title={t('data.calendar')}>
        <div className="text-[12px] text-muted">{data?.readiness?.calendar?.note}</div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 mt-2">
          <KeyValue label="OK"><StatusBadge status={data?.readiness?.calendar?.ok ? 'PASS' : 'FAIL'} /></KeyValue>
          <KeyValue label="Trading dates">{data?.readiness?.calendar?.n_dates ?? DASH}</KeyValue>
          <KeyValue label={t('data.minDate')} mono>{data?.readiness?.calendar?.min_date || DASH}</KeyValue>
          <KeyValue label={t('data.maxDate')} mono>{data?.readiness?.calendar?.max_date || DASH}</KeyValue>
        </div>
      </Panel>
    </div>
  );
}

function FailuresTab() {
  const t = useT();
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
              <thead><tr><th>Job</th><th>Command</th><th>Status</th><th>Started</th><th>{t('data.failureReasons')}</th></tr></thead>
              <tbody>{(f.partial_or_failed_jobs || []).map((j: any) => (
                <tr key={j.job_id}><td className="mono text-[11px]">{j.job_id}</td><td className="mono text-[11px]">{j.command}</td><td><StatusBadge status={j.status === 'partial' ? 'PARTIAL' : j.status === 'failed' ? 'FAILED' : 'WAITING'} label={j.status} /></td><td className="mono text-[11px]">{fmtDateTime(j.started_at)}</td><td className="text-[11px] text-danger">{j.error || DASH}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>
        <Panel title={t('data.readiness')} subtitle={t('data.expectedDate')} noPadding>
          <div className="overflow-auto max-h-[300px]">
            <table className="table-dense w-full">
              <thead><tr><th>{t('data.dataset')}</th><th>Status</th><th>{t('data.expectedDate')}</th><th>{t('data.latestDate')}</th><th>{t('data.reason')}</th></tr></thead>
              <tbody>{(f.readiness_issues || []).map((r: any) => (
                <tr key={r.dataset}><td className="mono">{r.dataset}</td><td><StatusBadge status={r.status} /></td><td className="mono text-[11px]">{r.expected_trading_date || DASH}</td><td className="mono text-[11px]">{r.latest_date || DASH}</td><td className="text-[11px] text-muted">{r.reason || DASH}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title="Run errors" noPadding>
          {(f.run_errors || []).length === 0 ? <EmptyState title={t('common.empty')} /> : (
            <table className="table-dense w-full"><thead><tr><th>Run</th><th>Command</th><th>Started</th><th>Error</th></tr></thead>
              <tbody>{f.run_errors.map((r: any) => <tr key={r.run_id}><td className="mono text-[11px]">{r.run_id}</td><td className="mono text-[11px]">{r.command}</td><td className="mono text-[11px]">{fmtDateTime(r.started_at)}</td><td className="text-[11px] text-danger">{r.error}</td></tr>)}</tbody></table>
          )}
        </Panel>
        <Panel title="Checkpoints & validation">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
            {Object.entries(f.checkpoint_status || {}).map(([k, v]) => <KeyValue key={k} label={k}>{fmtInt(v)}</KeyValue>)}
          </div>
          <div className="mt-3 space-y-1">
            {(f.failed_or_warning_validation || []).map((v: any) => <div key={v.validation_id} className="flex items-center gap-2 text-[11.5px]"><StatusBadge status={v.status === 'failed' ? 'FAIL' : 'WARNING'} label={v.status} /><span className="mono text-muted">{v.validation_id}</span><span>E {v.errors} · W {v.warnings}</span><span className="mono text-muted ml-auto">{fmtDateTime(v.created_at)}</span></div>)}
          </div>
          <div className="mt-2 text-[11px] text-muted">{(f.notes || []).join(' ')}</div>
        </Panel>
      </div>
      <Panel title={t('data.providerLatency')} subtitle={latQ.data?.note}>
        {latQ.error ? <ErrorState error={latQ.error} onRetry={() => latQ.refetch()} /> : (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
            <table className="table-dense w-full">
              <thead><tr><th>{t('data.provider')}</th><th className="text-right">{t('data.records')}</th><th className="text-right">{t('data.avgLatency')}</th><th className="text-right">{t('data.maxLatency')}</th><th className="text-right">Errors</th></tr></thead>
              <tbody>{(latQ.data?.by_provider || []).map((p: any) => (
                <tr key={p.provider}><td className="mono">{p.provider}</td><td className="num">{fmtInt(p.n_records)}</td><td className="num">{fmtNum(p.avg_latency_s, 3)}s</td><td className="num">{fmtNum(p.max_latency_s, 2)}s</td><td className="num">{p.n_errors}</td></tr>
              ))}</tbody>
            </table>
            <table className="table-dense w-full">
              <thead><tr><th>{t('data.slowestSources')}</th><th>{t('data.provider')}</th><th className="text-right">{t('data.avgLatency')}</th><th className="text-right">{t('data.maxLatency')}</th><th className="text-right">n</th></tr></thead>
              <tbody>{(latQ.data?.slowest_sources || []).map((p: any, i: number) => (
                <tr key={i}><td className="mono text-[11px]">{p.source_function}</td><td className="text-[11px] text-muted">{p.provider}</td><td className="num">{fmtNum(p.avg_latency_s, 2)}s</td><td className="num">{fmtNum(p.max_latency_s, 2)}s</td><td className="num">{p.n_records}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}

function SuspensionTab() {
  const t = useT();
  const { data, isLoading, error, refetch } = useApiQuery<any>('data-suspension', '/datasets/suspension-classification');
  if (isLoading) return <LoadingPanel rows={6} />;
  if (error) return <Panel><ErrorState error={error} onRetry={() => refetch()} /></Panel>;
  const u = data?.stock_universe || {};
  return (
    <div className="space-y-3.5">
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3.5">
        <Panel><KeyValue label={t('data.expectedDate')} mono>{data?.expected_trading_date || DASH}</KeyValue></Panel>
        <Panel><KeyValue label="Stock universe status"><StatusBadge status={u.readiness_status} /></KeyValue></Panel>
        <Panel><KeyValue label="Expected symbols">{u.expected_symbols ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label="Received symbols">{u.received_symbols ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label="Missing symbols">{u.missing_symbols_count ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label="Suspended">{u.suspended_symbols_count ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label="Delisted">{u.delisted_symbols_count ?? DASH}</KeyValue></Panel>
        <Panel><KeyValue label="Newly listed">{u.newly_listed_symbols_count ?? DASH}</KeyValue></Panel>
      </div>
      <InfoNote tone="warn">{t('data.stNote')} {t('data.limitNote')}</InfoNote>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3.5">
        <Panel title={t('data.classificationRules')} noPadding>
          <table className="table-dense w-full">
            <thead><tr><th>Class</th><th>Meaning</th></tr></thead>
            <tbody>{(data?.classification_rules || []).map((r: any) => <tr key={r.class}><td><Badge variant={r.class === 'SUSPENDED' ? 'warn' : r.class === 'MISSING_BAR' ? 'danger' : 'neutral'} className="mono">{r.class}</Badge></td><td className="text-[11.5px] text-muted">{r.meaning}</td></tr>)}</tbody>
          </table>
        </Panel>
        <Panel title={t('data.suspensionRecords')} subtitle={`${t('data.records')}: ${data?.n_suspension_records ?? DASH}`} noPadding>
          <div className="overflow-auto max-h-[300px]">
            <table className="table-dense w-full">
              <thead><tr><th>{t('common.symbol')}</th><th>{t('common.name')}</th><th>{t('data.exchange')}</th><th>Start</th><th>End</th><th>Resume</th><th>{t('data.reason')}</th></tr></thead>
              <tbody>{(data?.suspension_records_sample || []).map((r: any, i: number) => (
                <tr key={i}><td className="mono">{r.symbol}</td><td>{r.name}</td><td>{r.exchange}</td><td className="mono text-[11px]">{r.suspend_start || DASH}</td><td className="mono text-[11px]">{r.suspend_end || DASH}</td><td className="mono text-[11px]">{r.resume_date || DASH}</td><td className="text-[11px] text-muted">{r.reason || DASH}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>
      </div>
      <Panel title="Index symbols readiness">
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
          <KeyValue label={t('data.readiness')}><StatusBadge status={data?.index_symbols?.readiness_status} /></KeyValue>
          <KeyValue label="Required">{(data?.index_symbols?.required || []).join(', ') || DASH}</KeyValue>
          <KeyValue label="Received">{data?.index_symbols?.received ?? DASH}</KeyValue>
          <KeyValue label="Missing">{data?.index_symbols?.missing_count ?? DASH}</KeyValue>
          <KeyValue label={t('data.reason')}>{data?.index_symbols?.reason || DASH}</KeyValue>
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
