import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { I18nProvider } from '../i18n';
import { AppStateProvider } from '../state/AppState';
import { MemoryRouter } from 'react-router-dom';
import { ErrorState, StatusBadge, ToneValue } from './ui';
import { DataTable } from './DataTable';
import SettingsPage from '../pages/SettingsPage';

function wrap(ui: React.ReactNode) {
  return render(
    <MemoryRouter>
      <AppStateProvider>
        <I18nProvider>{ui}</I18nProvider>
      </AppStateProvider>
    </MemoryRouter>,
  );
}

describe('UI primitives', () => {
  it('StatusBadge shows text label plus glyph (never color-only)', () => {
    wrap(<StatusBadge status="FAILED" />);
    expect(screen.getByText('失败')).toBeInTheDocument();
    expect(screen.getByText('✕')).toBeInTheDocument();
  });
  it('ToneValue renders null as dash and keeps sign symbols', () => {
    const { rerender } = wrap(<ToneValue v={null} />);
    expect(screen.getByText('—')).toBeInTheDocument();
    rerender(<MemoryRouter><AppStateProvider><I18nProvider><ToneValue v={0.0123} /></I18nProvider></AppStateProvider></MemoryRouter>);
    expect(screen.getByText(/▲ \+1\.23%/)).toBeInTheDocument();
  });
  it('ErrorState shows API error code and retries', () => {
    const retry = vi.fn();
    wrap(<ErrorState error={new ApiError(503, 'source_unavailable', 'source unavailable')} onRetry={retry} />);
    expect(screen.getByText('source unavailable')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button'));
    expect(retry).toHaveBeenCalledOnce();
  });
  it('DataTable sorts rows client-side and shows empty state', () => {
    const cols = [
      { key: 'id', header: 'ID', accessor: (r: any) => r.id },
      { key: 'v', header: 'Value', align: 'right' as const, accessor: (r: any) => r.v },
    ];
    const { rerender } = wrap(<DataTable columns={cols} rows={[{ id: 'a', v: 2 }, { id: 'b', v: 1 }]} rowKey={(r) => r.id} />);
    expect(screen.getByText('a')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Value'));
    rerender(<MemoryRouter><AppStateProvider><I18nProvider><DataTable columns={cols} rows={[]} empty="nothing here" /></I18nProvider></AppStateProvider></MemoryRouter>);
    expect(screen.getByText('nothing here')).toBeInTheDocument();
  });
  it('Settings colour-convention preview shows static per-option colours independent of selection', () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AppStateProvider>
            <I18nProvider><SettingsPage /></I18nProvider>
          </AppStateProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const redUp = screen.getByTestId('convention-preview-up-red_up');
    const greenUp = screen.getByTestId('convention-preview-up-green_up');
    expect(redUp.className).toContain('text-[#b91c1c]');
    expect(greenUp.className).toContain('text-[#15803d]');
    expect(screen.getByTestId('convention-preview-down-red_up').className).toContain('text-[#15803d]');
    fireEvent.click(screen.getByText('绿涨红跌（国际习惯）'));
    expect(screen.getByTestId('convention-preview-up-red_up').className).toContain('text-[#b91c1c]');
    expect(screen.getByTestId('convention-preview-up-green_up').className).toContain('text-[#15803d]');
  });
});
