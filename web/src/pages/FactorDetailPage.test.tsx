import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppStateProvider } from '../state/AppState';
import { I18nProvider } from '../i18n';

const payload = {
  available: true,
  read_only: true,
  data_mode: 'FORWARD_PAPER',
  factor: {
    factor_id: 'demo_custom_momentum', name: 'Demo custom momentum', family: 'Custom Research',
    lifecycle: 'RESEARCHED', source: 'custom_research', source_type: 'AGENT_GENERATED',
    is_agent_generated: true, factor_version: '1.0.0', validation_status: 'PASS',
    description: 'synthetic TEST DATA custom factor', direction: 'higher_is_better', frequency: 'daily',
    lookback: 5, formula: 'trailing mean(daily_return, window)', implementation_hash: 'a'.repeat(64),
    parameters: { window: 5 }, version: '1.0.0', required_fields: ['daily_return'],
    research_source: 'custom_research:AGENT_GENERATED', research_layer: 'EXPLORATORY_CUSTOM_RESEARCH',
    rank_ic: 0.0123, icir: 0.2, hac_t: 1.45, hac_p: null, q_value_bh: null, coverage: 0.97, turnover: 0.42,
    quality_gate: { bias_audit_overall: 'NOT_APPLICABLE', screening_status: 'PASS' },
    failure_reason: 'truncation_check: look-ahead leak detected',
  },
  sections: {
    custom_factor: {
      research_id: 'web_custom_research', factor_id: 'demo_custom_momentum', factor_version: '1.0.0',
      source_type: 'AGENT_GENERATED', is_agent_generated: true, source_reference: 'TEST_DATA prompt',
      definition_type: 'python', expression: null,
      python_code: "class Factor(CustomFactor):\n    factor_id = 'demo_custom_momentum'",
      mathematical_definition: 'trailing mean(daily_return, window)', required_fields: ['daily_return'],
      lookback: 5, frequency: 'daily', parameters: { window: 5 },
      code_hash: 'a'.repeat(64), content_hash: 'c'.repeat(64),
      lifecycle_status: 'RESEARCHED', validation_status: 'PASS',
      validation: {
        status: 'PASS', passed: true, summary: { PASS: 18, WARN: 1, FAIL: 0, SKIP: 0 },
        failed_checks: [{ check_id: 'truncation_check', status: 'FAIL', critical: true, detail: 'look-ahead leak detected' }],
        warning_checks: [{ check_id: 'resource_limits', status: 'WARN', detail: 'not enforced' }],
        checks: [
          { check_id: 'truncation_check', status: 'FAIL', detail: 'look-ahead leak detected' },
          { check_id: 'reference_comparison', status: 'PASS', detail: 'reference matches' },
        ],
        next_actions: ['uv run quantlab factor validate --research-id web_custom_research --factor-id demo_custom_momentum --json'],
      },
      runs: [{
        run_id: 'factor_run_1', created_at: '2027-01-01T00:03:00Z', status: 'SUCCEEDED',
        backend: 'trusted_subprocess', metrics: { mean_rank_ic: 0.0123, hac_t: 1.45 },
        execution: {
          status: 'SUCCEEDED', backend: 'trusted_subprocess',
          isolation_claim: 'REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX',
          wall_seconds: 4.2, peak_memory_mb: 180.5, cpu_time_s: 3.1,
          limits_not_enforced: ['filesystem_isolation', 'network_isolation'], approver: 'coordinator',
        },
      }],
      experiments: [{ experiment_id: 'exp_web_1', status: 'SUCCEEDED', created_at: '2027-01-01T00:03:00Z' }],
      executions: [], latest_execution: {
        status: 'SUCCEEDED', backend: 'trusted_subprocess',
        isolation_claim: 'REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX',
        wall_seconds: 4.2, peak_memory_mb: 180.5, cpu_time_s: 3.1,
        limits_not_enforced: ['filesystem_isolation', 'network_isolation'],
      },
      reproduction: { status: 'IDENTICAL', latest: { classification: 'IDENTICAL', run_id: 'factor_run_1', reproduced_at: '2027-01-01T00:05:00Z', metrics_max_abs_diff: 0 }, history: [] },
      failure_reason: 'truncation_check: look-ahead leak detected',
      report: { result_path: '/artifacts/research/web_custom_research/metrics/factor_run.json', values_path: null },
      honesty_note: 'Custom research factor validated; EXPLORATORY. Reviewed trusted local subprocess (NOT an OS sandbox).',
    },
    definition: {}, source_paper: {}, dependencies: {}, expression: {}, research_history: {}, ic_series: {},
    rolling_ic: {}, quantile_returns: {}, monotonicity: {}, style_exposure: {}, cost_sensitivity: {},
    correlation: {}, independent_predictive: {}, forward_validation: {}, limitations: { notes: ['NOT an OS sandbox'] },
    linked: {},
  },
};

vi.mock('../api/hooks', () => ({
  useApiQuery: () => ({ data: payload, isLoading: false, error: null, refetch: () => {} }),
}));
vi.mock('../charts/LazyChart', () => ({ default: () => <div data-testid="lazy-chart" /> }));

import FactorDetailPage from './FactorDetailPage';

function wrap() {
  return render(
    <MemoryRouter initialEntries={['/alpha-library/factors/demo_custom_momentum']}>
      <AppStateProvider>
        <I18nProvider>
          <Routes>
            <Route path="/alpha-library/factors/:factorId" element={<FactorDetailPage />} />
          </Routes>
        </I18nProvider>
      </AppStateProvider>
    </MemoryRouter>,
  );
}

describe('FactorDetailPage custom research factor panel', () => {
  beforeEach(() => { vi.clearAllMocks(); });

  it('renders source badge, python definition, validation, runs/resource usage, reproduction and failure reason', async () => {
    wrap();
    await waitFor(() => expect(screen.getByText('demo_custom_momentum')).toBeInTheDocument());
    expect(screen.getAllByText(/Agent 生成|Agent-generated/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/自定义研究因子|Custom research factor/).length).toBeGreaterThan(0);
    expect(screen.getByText(/class Factor\(CustomFactor\)/)).toBeInTheDocument();
    expect(screen.getAllByText(/truncation_check/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/IDENTICAL/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/exp_web_1/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/factor_run_1/).length).toBeGreaterThan(0);
    expect(screen.getByText(/not in formal strategy library|不进入正式策略库/)).toBeInTheDocument();
  });
});
