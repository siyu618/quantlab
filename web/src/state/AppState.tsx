import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

export type DataMode = 'FORWARD_PAPER' | 'HISTORICAL_REPLAY' | 'DEMO';
export type ThemePref = 'light' | 'dark' | 'system';
export type Lang = 'zh' | 'en';
export type ColorConvention = 'red_up' | 'green_up';

const MODES: DataMode[] = ['FORWARD_PAPER', 'HISTORICAL_REPLAY', 'DEMO'];
const WINDOWS = ['60d', '250d'];

interface AppStateValue {
  ready: boolean;
  mode: DataMode;
  setMode: (m: DataMode) => void;
  replayWindow: string;
  setReplayWindow: (w: string) => void;
  defaultMode: DataMode;
  theme: ThemePref;
  setTheme: (t: ThemePref) => void;
  resolvedTheme: 'light' | 'dark';
  lang: Lang;
  setLang: (l: Lang) => void;
  colorConvention: ColorConvention;
  setColorConvention: (c: ColorConvention) => void;
  sidebarCollapsed: boolean;
  toggleSidebar: () => void;
  chartPalette: string[];
}

const Ctx = createContext<AppStateValue | null>(null);

function safeGet(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}
function safeSet(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* ignore */ }
}

function sessionGet(key: string): string | null {
  try { return sessionStorage.getItem(key); } catch { return null; }
}
function sessionSet(key: string, value: string) {
  try { sessionStorage.setItem(key, value); } catch { /* ignore */ }
}

function validMode(v: string | null): v is DataMode {
  return v !== null && (MODES as string[]).includes(v);
}

export function AppStateProvider({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(location.search);
  const urlMode = params.get('mode');
  const urlWindow = params.get('replay_window');

  const [defaultMode, setDefaultMode] = useState<DataMode>('FORWARD_PAPER');
  const [ready, setReady] = useState(false);
  const ssMode = sessionGet('ql_mode');
  const [mode, setModeState] = useState<DataMode>(validMode(urlMode) ? urlMode : validMode(ssMode) ? ssMode : 'FORWARD_PAPER');
  const [replayWindow, setReplayWindowState] = useState<string>(urlWindow && WINDOWS.includes(urlWindow) ? urlWindow : '60d');
  const [theme, setThemeState] = useState<ThemePref>(() => {
    const v = safeGet('ql_theme');
    return v === 'light' || v === 'dark' || v === 'system' ? v : 'system';
  });
  const [lang, setLangState] = useState<Lang>(() => (safeGet('ql_lang') === 'en' ? 'en' : 'zh'));
  const [colorConvention, setColorConventionState] = useState<ColorConvention>(() => (safeGet('ql_color_convention') === 'green_up' ? 'green_up' : 'red_up'));
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => safeGet('ql_sidebar') === '1');
  const [systemDark, setSystemDark] = useState<boolean>(() => typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)').matches : false);

  // bootstrap server default mode
  useEffect(() => {
    let cancelled = false;
    fetch('/api/v1/meta/context', { headers: { Accept: 'application/json' } })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (cancelled || !data) return;
        const dm = data.default_mode;
        if (validMode(dm)) {
          setDefaultMode(dm);
          if (!validMode(urlMode)) setModeState(dm);
        }
      })
      .catch(() => undefined)
      .finally(() => { if (!cancelled) setReady(true); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // keep state in sync when URL changes (deep links / back-forward)
  useEffect(() => {
    if (validMode(urlMode) && urlMode !== mode) { setModeState(urlMode); sessionSet('ql_mode', urlMode); }
    if (urlWindow && WINDOWS.includes(urlWindow) && urlWindow !== replayWindow) setReplayWindowState(urlWindow);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlMode, urlWindow]);

  const updateUrl = useCallback((patch: Record<string, string | null>) => {
    const next = new URLSearchParams(location.search);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === '') next.delete(k); else next.set(k, v);
    }
    const qs = next.toString();
    navigate({ pathname: location.pathname, search: qs ? `?${qs}` : '' }, { replace: true });
  }, [location.pathname, location.search, navigate]);

  const setMode = useCallback((m: DataMode) => {
    setModeState(m);
    sessionSet('ql_mode', m);
    updateUrl({ mode: m });
  }, [updateUrl]);

  const setReplayWindow = useCallback((w: string) => {
    if (!WINDOWS.includes(w)) return;
    setReplayWindowState(w);
    updateUrl({ replay_window: w });
  }, [updateUrl]);

  const setTheme = useCallback((t: ThemePref) => { setThemeState(t); safeSet('ql_theme', t); }, []);
  const setLang = useCallback((l: Lang) => { setLangState(l); safeSet('ql_lang', l); }, []);
  const setColorConvention = useCallback((c: ColorConvention) => { setColorConventionState(c); safeSet('ql_color_convention', c); }, []);
  const toggleSidebar = useCallback(() => {
    setSidebarCollapsed((c) => { const n = !c; safeSet('ql_sidebar', n ? '1' : '0'); return n; });
  }, []);

  useEffect(() => {
    const mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
    const handler = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    mq?.addEventListener?.('change', handler);
    return () => mq?.removeEventListener?.('change', handler);
  }, []);

  const resolvedTheme: 'light' | 'dark' = theme === 'system' ? (systemDark ? 'dark' : 'light') : theme;

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle('dark', resolvedTheme === 'dark');
    root.setAttribute('data-theme', resolvedTheme);
  }, [resolvedTheme]);

  useEffect(() => {
    document.documentElement.setAttribute('data-color-convention', colorConvention);
  }, [colorConvention]);

  useEffect(() => {
    document.documentElement.setAttribute('lang', lang === 'en' ? 'en' : 'zh-CN');
  }, [lang]);

  const value = useMemo<AppStateValue>(() => ({
    ready, mode, setMode, replayWindow, setReplayWindow, defaultMode,
    theme, setTheme, resolvedTheme, lang, setLang, colorConvention, setColorConvention,
    sidebarCollapsed, toggleSidebar,
    chartPalette: resolvedTheme === 'dark'
      ? ['#60a5fa', '#38bdf8', '#a78bfa', '#fbbf24', '#2dd4bf', '#f472b6', '#94a3b8', '#a3e635', '#fb923c', '#818cf8']
      : ['#2563eb', '#0284c7', '#7c3aed', '#d97706', '#0d9488', '#db2777', '#64748b', '#65a30d', '#ea580c', '#4f46e5'],
  }), [ready, mode, setMode, replayWindow, setReplayWindow, defaultMode, theme, setTheme, resolvedTheme, lang, setLang, colorConvention, setColorConvention, sidebarCollapsed, toggleSidebar]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAppState(): AppStateValue {
  const v = useContext(Ctx);
  if (!v) throw new Error('AppStateProvider missing');
  return v;
}
