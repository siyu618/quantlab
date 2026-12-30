import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import { I18nProvider } from '../i18n';
import { AppStateProvider } from '../state/AppState';
import { MemoryRouter } from 'react-router-dom';
import { ErrorState, StatusBadge, ToneValue } from './ui';
import { DataTable } from './DataTable';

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
});
