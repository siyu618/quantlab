import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppStateProvider } from '../state/AppState';
import { I18nProvider } from '../i18n';

const mockFetch = vi.fn();
vi.mock('../api/assistant', () => ({
  assistantFetch: (...args: any[]) => mockFetch(...args),
  bootstrapAuth: vi.fn(),
  downloadText: vi.fn(),
  openSessionEvents: vi.fn(),
  resetAssistantAuth: vi.fn(),
  AssistantApiError: class extends Error {},
}));

import JobsPage from './JobsPage';

function wrap(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AppStateProvider>
        <I18nProvider>
          <Routes>
            <Route path="/jobs" element={<JobsPage />} />
            <Route path="/jobs/:jobId" element={<JobsPage />} />
          </Routes>
        </I18nProvider>
      </AppStateProvider>
    </MemoryRouter>,
  );
}

const JOB = {
  job_id: 'job_1', job_type: 'BACKTEST', title: '低波动回测', status: 'WAITING_FOR_USER', progress: 0.5, current_step: 'awaiting_approval',
  elapsed_s: 12, submitted_at: '2026-12-31T00:00:00Z', completed_at: null, error_code: null, error_message: '等待用户确认', session_id: 'ses_1',
  retry_count: 0, max_retries: 2, data_version: 'dv_x', synthetic_demo: true, artifacts: [], logs: [], events: [], tool_calls: [], dag: null, plan: {}, params: {},
};

describe('JobsPage (Job Center)', () => {
  beforeEach(() => { mockFetch.mockReset(); });

  it('lists jobs and shows prominent waiting-for-user banner', async () => {
    mockFetch.mockResolvedValueOnce({
      items: [JOB], total: 1,
      counts: { WAITING_FOR_USER: 1, SUCCEEDED: 2 },
      waiting_for_user: [JOB], waiting_for_user_count: 1,
    });
    wrap('/jobs');
    await waitFor(() => expect(screen.getByTestId('jobs-waiting-banner')).toBeInTheDocument());
    expect(screen.getAllByText(/低波动回测/).length).toBeGreaterThan(0);
    expect(screen.getByTestId('job-count-WAITING_FOR_USER').textContent).toContain('1');
    expect(screen.getByTestId('job-count-SUCCEEDED').textContent).toContain('2');
  });

  it('shows detail with artifacts, logs, timeline and cancel action', async () => {
    const detail = {
      ...JOB, status: 'RUNNING', error_message: null,
      artifacts: [{ artifact_id: 'art_1', kind: 'plan', name: 'plan.json', size_bytes: 10, sha256: 'abcdef123456' }],
      logs: [{ seq: 1, ts: '2026-12-31T00:00:01Z', level: 'INFO', message: 'job started' }],
      events: [{ sequence: 1, event_type: 'job_started', timestamp: '2026-12-31T00:00:01Z', payload: { status: 'RUNNING' } }],
      tool_calls: [{ tool_call_id: 'tc1', tool_name: 'validate_research_spec', status: 'OK', summary: 'valid', duration_ms: 5 }],
      report_link: '/api/v1/jobs/job_1/artifacts/art_1',
    };
    mockFetch.mockResolvedValue({ ok: true, job: detail });
    wrap('/jobs/job_1');
    await waitFor(() => expect(screen.getByText(/job started/)).toBeInTheDocument());
    expect(screen.getByText('plan.json')).toBeInTheDocument();
    expect(screen.getByText('validate_research_spec')).toBeInTheDocument();
    expect(screen.getAllByText(/任务启动|job_started/).length).toBeGreaterThan(0);
    expect(screen.getByRole('link', { name: /打开报告链接/ })).toHaveAttribute('href', '/api/v1/jobs/job_1/artifacts/art_1');
    expect(screen.getByRole('button', { name: /取消/ })).toBeInTheDocument();
  });

  it('renders error state and retries', async () => {
    mockFetch.mockRejectedValueOnce(new Error('network down'));
    wrap('/jobs');
    await waitFor(() => expect(screen.getByText('network down')).toBeInTheDocument());
    mockFetch.mockResolvedValueOnce({ items: [], total: 0, counts: {}, waiting_for_user: [], waiting_for_user_count: 0 });
    const { getByRole } = { getByRole: () => screen.getAllByRole('button').find((b) => b.textContent?.includes('重试'))! };
    getByRole().click();
    await waitFor(() => expect(screen.getByText('暂无任务')).toBeInTheDocument());
  });
});


describe('Job Detail DAG contract (real plan.json shape)', () => {
  beforeEach(() => { mockFetch.mockReset(); });

  it('renders nodes/order from real plan json shape instead of n_nodes/node_ids', async () => {
    const detail = {
      ...JOB,
      status: 'SUCCEEDED', progress: 1, current_step: 'completed', error_message: null,
      tool_calls: [{ tool_call_id: 'tc_job_1', tool_name: 'validate_research_spec', status: 'OK', summary: 'valid', duration_ms: 4 }],
      dag: {
        plan_hash: 'c4470f49aabb70ca', data_version: 'dv_test',
        order: ['data.load_market_data', 'feature.vol_20', 'signal.primary', 'report'],
        nodes: [
          { node_id: 'data.load_market_data', category: 'data' },
          { node_id: 'feature.vol_20', category: 'feature' },
          { node_id: 'signal.primary', category: 'signal' },
          { node_id: 'report', category: 'report' },
        ],
        experiment_plan: { stats: { n_unique: 2 } },
      },
    };
    mockFetch.mockResolvedValue({ ok: true, job: detail });
    wrap('/jobs/job_1');
    await waitFor(() => expect(screen.getByText(/feature\.vol_20/)).toBeInTheDocument());
    expect(screen.getByText(/c4470f49aabb70ca/)).toBeInTheDocument();
    expect(screen.getByText(/4 个节点/)).toBeInTheDocument();
    expect(screen.getByText(/data × 1/)).toBeInTheDocument();
    expect(screen.getByText('validate_research_spec')).toBeInTheDocument();
  });

  it('formats object-shaped DAG stages without [object Object]', async () => {
    const detail = {
      ...JOB,
      status: 'SUCCEEDED', progress: 1, current_step: 'completed', error_message: null,
      dag: {
        plan_hash: 'c4470f49aabb70ca', data_version: 'dv_test',
        order: ['data.load_market_data', 'feature.vol_20'],
        nodes: [
          { node_id: 'data.load_market_data', category: 'data' },
          { node_id: 'feature.vol_20', category: 'feature' },
        ],
        stages: {
          capability_resolution: { ok: true, referenced_operators: ['a', 'b'], unavailable_referenced: [] },
          dag_construction: { n_nodes: 2, ok: true },
          data_dependency_resolution: { ok: true, required_datasets: ['stock_bars'], dataset_status: { datasets: { stock_bars: { present: true } } } },
          execution_plan: { ok: true, order: ['data.load_market_data', 'feature.vol_20'] },
        },
        experiment_plan: { stats: { n_unique: 1 } },
      },
    };
    mockFetch.mockResolvedValue({ ok: true, job: detail });
    wrap('/jobs/job_1');
    await waitFor(() => expect(screen.getByText(/feature\.vol_20/)).toBeInTheDocument());
    expect(screen.queryByText(/\[object Object\]/)).toBeNull();
    expect(screen.getByText(/dag_construction: OK · 2 nodes/)).toBeInTheDocument();
    expect(screen.getByText(/capability_resolution: OK · 2 ops/)).toBeInTheDocument();
    expect(screen.getByText(/execution_plan: OK · 2 steps/)).toBeInTheDocument();
  });
});
