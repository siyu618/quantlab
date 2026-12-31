import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { I18nProvider } from '../i18n';
import { AppStateProvider } from '../state/AppState';
import { DailyOpsPanel, DataIntegrityPanel, ForwardTracksPanel, ManifestsPanel, RuntimePanel } from './OpsPanels';

function wrap(node: React.ReactNode) {
  return render(<MemoryRouter><AppStateProvider><I18nProvider>{node}</I18nProvider></AppStateProvider></MemoryRouter>);
}

const RUNTIME = {
  code_version: '0.1.0+4fd322309112',
  process_start_commit: '4fd322309112322f8ead58bfdf789bdfccdf888a',
  source_head_commit: '4fd322309112322f8ead58bfdf789bdfccdf888a',
  frontend_build_commit: '4fd322309112322f8ead58bfdf789bdfccdf888a',
  build_id: '4fd322309112-2026-12-31T13:00:00Z',
  build_commit: '4fd322309112322f8ead58bfdf789bdfccdf888a',
  build_timestamp: '2026-12-31T13:00:00Z',
  process_start_time: '2026-12-31T13:00:01Z',
  process_id: 1234,
  python_version: '3.11.5',
  runtime_environment: 'local',
  data_version: 'dv_test',
  execution_model_version: 'THEORETICAL_OPEN_V2',
  strategy_version: '1.0.0',
  config_hash: 'cfg_hash_1234567890',
  last_daily_run_commit: null,
  last_daily_run_code_source: 'UNKNOWN',
  restart_required: false,
  consistency_state: 'CONSISTENT',
  warnings: [],
  loaded_process: { python_version: '3.11.5' },
  source: { source_head_branch: 'main', source_dirty: false },
  frontend: {},
};

const TRACKS = {
  CONTINUOUS_PAPER_ACCOUNT_FORWARD: {
    track: 'CONTINUOUS_PAPER_ACCOUNT_FORWARD', available: true, proof_grade: 'LEGACY_V2',
    model: 'legacy ledger', cadence: 'weekly', frozen_count: 18, evaluated_count: 14,
    partially_evaluated_count: 4, pending_count: 0, missed_count: 0, valid_realized_return_count: 6,
    latest_signal_date: '2026-12-29', latest_evaluation_date: '2026-12-31T10:32:12Z',
    target_execution_date: '2026-12-30', data_version: null,
    by_provenance: { TRUE_PROSPECTIVE: 9, BACKFILLED: 9 },
    per_day: [{ signal_date: '2026-12-29', target_execution_date: '2026-12-30', frozen: 9, evaluated: 6, pending: 0, data_version: null }],
  },
  DAILY_FACTOR_OBSERVATION_V3: {
    track: 'DAILY_FACTOR_OBSERVATION_V3', available: true, proof_grade: 'PERSISTENCE_CONFIRMED_V3',
    model: 'daily observation', cadence: 'daily_trading_day', frozen_count: 18, evaluated_count: 9,
    partially_evaluated_count: 0, pending_count: 9, missed_count: 0, valid_realized_return_count: 9,
    latest_signal_date: '2026-12-31', latest_evaluation_date: '2026-12-31T10:32:32Z',
    target_execution_date: '2027-01-04', data_version: 'dv_3d1780008440',
    by_provenance: { TRUE_PROSPECTIVE: 18 }, proof_grade_counts: { PERSISTENCE_CONFIRMED_V3: 18 },
    per_day: [
      { signal_date: '2026-12-30', target_execution_date: '2026-12-31', frozen: 9, evaluated: 9, pending: 0, data_version: 'dv_5d0a2d11d41b' },
      { signal_date: '2026-12-31', target_execution_date: '2027-01-04', frozen: 9, evaluated: 0, pending: 9, data_version: 'dv_3d1780008440' },
    ],
  },
};

describe('Phase 8.3.2 operations panels', () => {
  it('renders runtime identity with consistency state, version, frontend build and warnings', () => {
    wrap(<RuntimePanel runtime={{ ...RUNTIME, restart_required: true, consistency_state: 'SOURCE_AHEAD', warnings: ['source HEAD ahead of loaded process'] }} consistencyState="SOURCE_AHEAD" warnings={['source HEAD ahead of loaded process']} deployment={{ current: { release_id: 'rel_1' }, previous_release_id: 'rel_0', last_deploy: { at: '2026-12-31T13:00:00Z' }, lock: { locked: false } }} />);
    expect(screen.getAllByTestId('status-badge-clickable').length).toBeGreaterThan(0);
    expect(screen.getAllByText('0.1.0+4fd322309112').length).toBeGreaterThan(0);
    expect(screen.getByText('source HEAD ahead of loaded process')).toBeTruthy();
    expect(screen.getByText('rel_1')).toBeTruthy();
    expect(screen.getByText('rel_0')).toBeTruthy();
  });

  it('renders two forward tracks separately and shows V3 daily observations', () => {
    wrap(<ForwardTracksPanel tracks={TRACKS} />);
    expect(screen.getByText('CONTINUOUS_PAPER_ACCOUNT_FORWARD')).toBeTruthy();
    expect(screen.getByText('DAILY_FACTOR_OBSERVATION_V3')).toBeTruthy();
    // daily V3 rows are visibly rendered (previously omitted)
    expect(screen.getAllByText('2027-01-04').length).toBeGreaterThan(0);
    expect(screen.getAllByText('dv_3d1780008440').length).toBeGreaterThan(0);
    expect(screen.getByText('PERSISTENCE_CONFIRMED_V3')).toBeTruthy();
  });

  it('renders compact forward tracks strip with both tracks', () => {
    wrap(<ForwardTracksPanel tracks={TRACKS} compact />);
    expect(screen.getByTestId('forward-tracks-strip').textContent).toContain('18');
    expect(screen.getByTestId('forward-tracks-strip').textContent).toContain('9');
  });

  it('renders data integrity placeholder rows and restatement warnings', () => {
    wrap(<DataIntegrityPanel integrity={{
      data_version: 'dv_real', latest_market_date: '2026-12-31',
      benchmark_derived_view_used: 'RESTATED_DERIVED_BENCHMARK_VIEW',
      benchmark_calculation_version: 'quantlab.paper_benchmark.v2',
      benchmark_status: 'READY', benchmark_trading_date: '2026-12-31',
      benchmark_placeholders_count: 2, historical_placeholders_present: true,
      original_paper_db_modified: false, warnings_count: 1,
      placeholder_rows: [
        { account_id: 'B002', trading_date: '2026-12-30', original_stored_nav: 1.0, derived_nav: 1.004216, kind: 'first_day_stored_nav_placeholder' },
      ],
      historical_data_quality_warnings: ['placeholder preserved'],
      data_quality: { gaps_total: 217, validation: { failed: 6, passed_with_warnings: 7 }, readiness_status: 'READY', expected_trading_date: '2026-12-31', missing_count: 0 },
      benchmark_reason: 'derived benchmark ok',
    }} />);
    expect(screen.getByText('RESTATED_DERIVED_BENCHMARK_VIEW')).toBeTruthy();
    expect(screen.getByText('1.000000')).toBeTruthy();
    expect(screen.getByText('1.004216')).toBeTruthy();
    expect(screen.getByText(/placeholder preserved/)).toBeTruthy();
    expect(screen.getByText('217')).toBeTruthy();
    expect(screen.getByText('6')).toBeTruthy();
    expect(screen.getByText('7')).toBeTruthy();
  });

  it('makes abnormal status badges clickable with the exact reason and shows reconciliation recent error', () => {
    wrap(<DailyOpsPanel daily={{
      scheduler_installed: false, scheduler_enabled: false, scheduler_state: 'NOT_INSTALLED',
      scheduler_note: 'configuration does not imply installation',
      last_execution_time: '2026-12-31T09:39:17Z', last_successful_trading_day: '2026-12-31',
      next_planned_time: '2027-01-01T16:30:00+08:00', last_trigger_source: 'cli_daily_run',
      data_readiness: 'READY', backup_status: { latest_backup_id: 'b1', integrity_ok: true }, last_run_status: 'COMPLETED_WITH_WARNINGS',
      reconciliation_result: { status: 'ERROR', ok: false, date: '2026-12-31', reason: 'Independent reconciliation ERROR: 11 error(s), 9/9 FAIL (accounting errors: 0, benchmark restatement errors: 11). Codes: BENCHMARK_STORED_MISMATCH=7', error_codes: { BENCHMARK_STORED_MISMATCH: 7 }, classification_note: 'errors not suppressed' },
      recent_error: { source: 'reconciliation', error: 'Independent reconciliation ERROR: 11 error(s), 9/9 FAIL (accounting errors: 0, benchmark restatement errors: 11). Codes: BENCHMARK_STORED_MISMATCH=7' },
    }} />);
    expect(document.body.textContent).toContain('Independent reconciliation ERROR');
    expect(document.body.textContent).toContain('BENCHMARK_STORED_MISMATCH: 7');
    const clickable = screen.getAllByTestId('status-badge-clickable');
    expect(clickable.length).toBeGreaterThan(0);
    const trigger = clickable[0].querySelector('[role="button"]') as HTMLElement;
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(trigger);
    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    const popover = screen.getByTestId('status-reason-popover');
    expect(popover.textContent).toContain('configuration does not imply installation');
    fireEvent.keyDown(trigger, { key: 'Escape' });
    expect(screen.queryByTestId('status-reason-popover')).toBeNull();
  });

  it('shows frontend build id/timestamp distinctly from backend build metadata', () => {
    wrap(<RuntimePanel runtime={{
      ...RUNTIME,
      frontend: { frontend_build_id: 'fe-build-id-123', frontend_build_timestamp: '2026-12-31T14:19:10Z' },
      build_id: 'be-build-id-456', build_timestamp: '2026-12-30T00:00:00Z',
    }} consistencyState="CONSISTENT" warnings={[]} />);
    expect(screen.getByText('fe-build-id-123')).toBeTruthy();
    expect(screen.getByText('be-build-id-456')).toBeTruthy();
  });

  it('renders run manifests with recorded and inferred provenance', () => {
    wrap(<ManifestsPanel manifests={{ items: [
      { run_id: 'day_forward_paper_20261231', run_type: 'DAILY_RUN', trigger: 'daily_pipeline', status: 'COMPLETED_WITH_WARNINGS', code_version: '0.1.0+abc', data_version: 'dv_3', task_execution_version_provenance: 'RECORDED', inferred: false, start_time: '2026-12-31T01:00:00Z' },
      { run_id: 'day_forward_paper_20261230', run_type: 'DAILY_RUN', trigger: 'daily_pipeline', status: 'COMPLETED_WITH_WARNINGS', code_version: 'UNKNOWN', data_version: 'dv_2', task_execution_version_provenance: 'UNKNOWN', inferred: true, start_time: '2026-12-30T01:00:00Z' },
    ] }} />);
    expect(screen.getByTestId('manifests-table').textContent).toContain('day_forward_paper_20261231');
    expect(screen.getAllByText('UNKNOWN').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/推断|Inferred/).length).toBeGreaterThan(0);
  });
});
