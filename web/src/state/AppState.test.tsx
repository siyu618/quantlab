import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it } from 'vitest';
import { AppStateProvider, useAppState } from './AppState';

function Probe() {
  const s = useAppState();
  const loc = useLocation();
  return (
    <div>
      <div data-testid="mode">{s.mode}</div>
      <div data-testid="window">{s.replayWindow}</div>
      <div data-testid="theme">{s.resolvedTheme}</div>
      <div data-testid="conv">{s.colorConvention}</div>
      <div data-testid="search">{loc.search}</div>
      <button onClick={() => s.setMode('HISTORICAL_REPLAY')}>replay</button>
      <button onClick={() => s.setReplayWindow('250d')}>250</button>
      <button onClick={() => s.setTheme('dark')}>dark</button>
      <button onClick={() => s.setColorConvention('green_up')}>green</button>
    </div>
  );
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppStateProvider>
        <Probe />
      </AppStateProvider>
    </MemoryRouter>,
  );
}

describe('AppState mode/theme/language', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    document.documentElement.className = '';
    document.documentElement.removeAttribute('data-color-convention');
  });
  it('reads deep-link mode and replay window from URL', () => {
    renderAt('/paper?mode=HISTORICAL_REPLAY&replay_window=250d');
    expect(screen.getByTestId('mode').textContent).toBe('HISTORICAL_REPLAY');
    expect(screen.getByTestId('window').textContent).toBe('250d');
  });
  it('mode switch updates URL and session storage consistently', () => {
    renderAt('/');
    expect(screen.getByTestId('mode').textContent).toBe('FORWARD_PAPER');
    fireEvent.click(screen.getByText('replay'));
    expect(screen.getByTestId('mode').textContent).toBe('HISTORICAL_REPLAY');
    expect(screen.getByTestId('search').textContent).toContain('mode=HISTORICAL_REPLAY');
    expect(sessionStorage.getItem('ql_mode')).toBe('HISTORICAL_REPLAY');
    fireEvent.click(screen.getByText('250'));
    expect(screen.getByTestId('window').textContent).toBe('250d');
    expect(screen.getByTestId('search').textContent).toContain('replay_window=250d');
  });
  it('theme and color convention apply to document element', async () => {
    renderAt('/');
    await act(async () => { fireEvent.click(screen.getByText('dark')); });
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(localStorage.getItem('ql_theme')).toBe('dark');
    fireEvent.click(screen.getByText('green'));
    expect(document.documentElement.getAttribute('data-color-convention')).toBe('green_up');
    expect(localStorage.getItem('ql_color_convention')).toBe('green_up');
  });
});
