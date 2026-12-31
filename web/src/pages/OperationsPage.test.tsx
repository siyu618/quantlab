import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { I18nProvider } from '../i18n';
import { AppStateProvider } from '../state/AppState';
import OperationsPage from './OperationsPage';

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/operations?tab=overview']}>
        <AppStateProvider>
          <I18nProvider><OperationsPage /></I18nProvider>
        </AppStateProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const OVERVIEW = {
  available: true,
  consistency_state: 'CONSISTENT',
  health: {
    overall_state: 'WAITING', run_state: {},
    sections: {
      data: { state: 'HEALTHY', summary: { demo: true } },
      forward: { state: 'WAITING', summary: { demo: true } },
      paper: { state: 'HEALTHY', summary: { demo: true } },
      scheduler: { state: 'WAITING', summary: { demo: true } },
      account: { state: 'HEALTHY', summary: { demo: true } },
    },
    code_version: { code_version: '0.1.0+demo' },
  },
  daily_runs: { latest: { pipeline_run_id: 'demo_day_20261230', trading_date: '2026-12-30', status: 'WAITING_FOR_DATA' }, recent: [], total: 1 },
  scheduler: {}, backups: {}, parity: {}, recent_logs: [],
};

describe('OperationsPage overview', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it('renders object-shaped health.sections states without [object Object]', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => OVERVIEW })));
    wrap();
    await waitFor(() => expect(document.body.textContent).toContain('demo_day_20261230'));
    expect(document.body.textContent).not.toContain('[object Object]');
    const txt = document.body.textContent || '';
    expect(txt).toContain('系统健康');
    expect(txt).toContain('等待中');
    expect(txt).toContain('健康');
  });
});
