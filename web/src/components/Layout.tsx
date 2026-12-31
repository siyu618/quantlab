import { useQueryClient } from '@tanstack/react-query';
import clsx from 'clsx';
import {
  Activity, BookOpenText, ChevronDown, ChevronRight, Database, FlaskConical, GitCompareArrows, HeartPulse,
  History, Languages, LayoutDashboard, ListChecks, Menu, Monitor, Moon, PanelLeftClose, PanelLeftOpen, RefreshCw, Search,
  Settings, ShieldCheck, Sigma, Sparkles, Sun, Wallet, FlaskRound, X,
} from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useMetaContext } from '../api/hooks';
import { useI18n, useT } from '../i18n';
import { useAppState, type DataMode } from '../state/AppState';
import { fmtDate, fmtDateTime } from '../lib/format';
import { deriveFreshness } from '../lib/freshness';
import { AssistantPanel } from './AssistantPanel';
import { NotificationsBell } from './NotificationsBell';
import { CommandPalette } from './CommandPalette';
import { useAssistantOptional } from '../state/AssistantState';
import { Badge, Button, Select } from './ui';

const NAV_SECTIONS: { key: 'workspace' | 'research' | 'infrastructure'; items: { to: string; key: string; icon: any; exact?: boolean }[] }[] = [
  {
    key: 'workspace',
    items: [
      { to: '/', key: 'overview', icon: LayoutDashboard, exact: true },
      { to: '/assistant', key: 'assistant', icon: Sparkles },
      { to: '/jobs', key: 'jobs', icon: ListChecks },
      { to: '/paper', key: 'paper', icon: Wallet },
      { to: '/forward', key: 'forward', icon: ShieldCheck },
    ],
  },
  {
    key: 'research',
    items: [
      { to: '/research', key: 'studies', icon: FlaskConical },
      { to: '/alpha-library', key: 'alpha', icon: Sigma },
      { to: '/experiments', key: 'experiments', icon: GitCompareArrows },
      { to: '/papers', key: 'papers', icon: BookOpenText },
    ],
  },
  {
    key: 'infrastructure',
    items: [
      { to: '/data-center', key: 'data', icon: Database },
      { to: '/operations', key: 'operations', icon: Activity },
    ],
  },
];

const MODE_STYLE: Record<DataMode, { dot: string; bar: string; text: string; icon: any }> = {
  FORWARD_PAPER: { dot: 'bg-brand', bar: 'border-brand/25 bg-brandweak/70', text: 'text-brand', icon: ShieldCheck },
  HISTORICAL_REPLAY: { dot: 'bg-warn', bar: 'border-warn/35 bg-warn/10', text: 'text-warn', icon: History },
  DEMO: { dot: 'bg-[#7c3aed]', bar: 'border-[#7c3aed]/35 bg-[#7c3aed]/10', text: 'text-[#7c3aed] dark:text-[#c4b5fd]', icon: FlaskRound },
};

function useBreadcrumbs() {
  const t = useT();
  const loc = useLocation();
  const parts = loc.pathname.split('/').filter(Boolean);
  const crumbs: { label: string; to?: string }[] = [];
  const add = (label: string, to?: string) => crumbs.push({ label, to });
  if (parts.length === 0) add(t('nav.overview'));
  else if (parts[0] === 'assistant') add(t('nav.assistant'));
  else if (parts[0] === 'jobs') { add(t('nav.jobs'), '/jobs'); if (parts[1]) add(parts[1]); }
  else if (parts[0] === 'paper') {
    add(t('nav.paper'), '/paper');
    if (parts[1] === 'accounts' && parts[2]) add(parts[2]);
  } else if (parts[0] === 'forward') add(t('nav.forward'));
  else if (parts[0] === 'research') add(t('nav.studies'));
  else if (parts[0] === 'alpha-library') {
    add(t('nav.alpha'), '/alpha-library');
    if (parts[1] === 'factors' && parts[2]) add(parts[2]);
    if (parts[1] === 'compare') add(t('alpha.compareTitle'));
  } else if (parts[0] === 'experiments') {
    add(t('nav.experiments'), '/experiments');
    if (parts[1] === 'compare') add(t('experiments.compareTitle'));
    else if (parts[1]) add(parts[1]);
  } else if (parts[0] === 'papers') {
    add(t('nav.papers'), '/papers');
    if (parts[1]) add(parts[1]);
  } else if (parts[0] === 'data-center') add(t('nav.data'));
  else if (parts[0] === 'operations') add(t('nav.operations'));
  else if (parts[0] === 'settings') add(t('nav.settings'));
  else if (parts[0] === 'health') add(t('nav.health'));
  else add(parts[0]);
  return crumbs;
}

function Sidebar({ mobileOpen, onCloseMobile }: { mobileOpen: boolean; onCloseMobile: () => void }) {
  const t = useT();
  const { sidebarCollapsed, toggleSidebar } = useAppState();
  const collapsed = sidebarCollapsed;
  return (
    <>
      {mobileOpen && <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={onCloseMobile} />}
      <aside
        className={clsx(
          'fixed inset-y-0 left-0 z-40 flex flex-col border-r border-border bg-surface transition-all duration-150',
          collapsed ? 'w-[56px]' : 'w-[216px]',
          mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0',
        )}
        aria-label="Primary navigation"
      >
        <div className={clsx('h-[52px] flex items-center border-b border-border shrink-0', collapsed ? 'justify-center px-0' : 'px-3.5 gap-2.5')}>
          <div className="w-7 h-7 rounded-md bg-brand flex items-center justify-center shrink-0" aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none">
              <path d="M5 18V7h2.5v8.5H11V18H5Z" fill="white" />
              <circle cx="16" cy="13.5" r="3.6" stroke="white" strokeWidth="2" />
            </svg>
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <div className="text-[14px] font-semibold tracking-tight leading-4">{t('brand')}</div>
              <div className="text-[10px] text-muted leading-3 mt-0.5 truncate">{t('brandSub')}</div>
            </div>
          )}
          {mobileOpen && (
            <button type="button" className="btn btn-ghost btn-sm ml-auto lg:hidden" onClick={onCloseMobile} aria-label={t('common.close')}><X size={15} /></button>
          )}
        </div>
        <nav className="flex-1 overflow-y-auto py-2.5 px-2">
          {NAV_SECTIONS.map((sec) => (
            <div key={sec.key} className="mb-3.5">
              {!collapsed && <div className="section-label px-2 mb-1.5">{t(`nav.${sec.key}`)}</div>}
              {collapsed && <div className="h-px bg-border mx-2 mb-1.5" />}
              <div className="space-y-0.5">
                {sec.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={item.to + item.key}
                      to={item.to}
                      end={item.exact}
                      onClick={onCloseMobile}
                      title={collapsed ? t(`nav.${item.key}`) : undefined}
                      className={({ isActive }) => clsx(
                        'flex items-center gap-2.5 rounded-md px-2 h-8 text-[12.5px] font-medium transition-colors',
                        collapsed && 'justify-center px-0',
                        isActive ? 'bg-brandweak text-brand' : 'text-muted hover:text-ink hover:bg-surface2',
                      )}
                    >
                      <Icon size={16} className="shrink-0" />
                      {!collapsed && <span className="truncate">{t(`nav.${item.key}`)}</span>}
                    </NavLink>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
        <div className="border-t border-border p-2 space-y-0.5 shrink-0">
          <NavLink to="/settings" onClick={onCloseMobile} title={collapsed ? t('nav.settings') : undefined} className={({ isActive }) => clsx('flex items-center gap-2.5 rounded-md px-2 h-8 text-[12.5px] font-medium', collapsed && 'justify-center px-0', isActive ? 'bg-brandweak text-brand' : 'text-muted hover:text-ink hover:bg-surface2')}>
            <Settings size={16} className="shrink-0" />{!collapsed && <span>{t('nav.settings')}</span>}
          </NavLink>
          <NavLink to="/health" onClick={onCloseMobile} title={collapsed ? t('nav.health') : undefined} className={({ isActive }) => clsx('flex items-center gap-2.5 rounded-md px-2 h-8 text-[12.5px] font-medium', collapsed && 'justify-center px-0', isActive ? 'bg-brandweak text-brand' : 'text-muted hover:text-ink hover:bg-surface2')}>
            <HeartPulse size={16} className="shrink-0" />{!collapsed && <span>{t('nav.health')}</span>}
          </NavLink>
          <div className={clsx('flex items-center gap-2 px-2 pt-1.5 text-[10.5px] text-muted', collapsed && 'justify-center px-0')}>
            <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1" onClick={toggleSidebar} aria-label="Toggle sidebar" title="Toggle sidebar">
              {collapsed ? <PanelLeftOpen size={14} /> : <PanelLeftClose size={14} />}
            </button>
            {!collapsed && <span className="mono">v0.1.0 · {t('common.readOnly')}</span>}
          </div>
        </div>
      </aside>
    </>
  );
}

function Topbar({ onOpenSearch, onOpenMobile, onOpenAssistant }: { onOpenSearch: () => void; onOpenMobile: () => void; onOpenAssistant: () => void }) {
  const t = useT();
  const { lang, setLang, theme, setTheme, mode, setMode, replayWindow, setReplayWindow, sidebarCollapsed, resolvedTheme } = useAppState();
  const { data: ctx } = useMetaContext();
  const qc = useQueryClient();
  const [spinning, setSpinning] = useState(false);
  const crumbs = useBreadcrumbs();
  const modeInfo = MODE_STYLE[mode];
  const ModeIcon = modeInfo.icon;
  // latest_trading_day from the API is the latest COMPLETE day (both stock + index bars);
  // never fall back to the partial latest_stock_date in the topbar.
  const tradeDate = ctx?.latest_trading_day || null;
  const freshInfo = deriveFreshness(ctx?.system_state, ctx?.system_state_sections?.data);
  const freshness = { ...freshInfo, label: t(freshInfo.labelKey) };

  const refresh = () => {
    setSpinning(true);
    qc.invalidateQueries().finally(() => setTimeout(() => setSpinning(false), 350));
  };
  const cycleTheme = () => setTheme(theme === 'light' ? 'dark' : theme === 'dark' ? 'system' : 'light');
  const ThemeIcon = theme === 'light' ? Sun : theme === 'dark' ? Moon : Monitor;
  const themeLabel = theme === 'light' ? t('common.light') : theme === 'dark' ? t('common.dark') : t('common.system');

  return (
    <header className="sticky top-0 z-40 h-[52px] border-b border-border bg-surface/95 backdrop-blur flex items-center gap-1.5 px-2.5">
      <button type="button" className="btn btn-ghost btn-sm lg:hidden" onClick={onOpenMobile} aria-label="Open navigation"><Menu size={17} /></button>
      <nav aria-label="Breadcrumb" className="hidden sm:flex items-center gap-1 text-[12.5px] min-w-0 shrink-0 max-w-[110px] xl:max-w-[150px] overflow-hidden">
        {crumbs.map((c, i) => (
          <span key={i} className="flex items-center gap-1 min-w-0">
            {i > 0 && <ChevronRight size={12} className="text-muted/60 shrink-0" />}
            <span className={clsx('truncate', i === crumbs.length - 1 ? 'text-ink font-medium' : 'text-muted')}>{c.label}</span>
          </span>
        ))}
      </nav>
      <div className="flex-1 min-w-0" />
      <div className="hidden xl:flex min-[1540px]:hidden items-center gap-1.5 text-[11px] text-muted whitespace-nowrap shrink-0" title={`${freshness.label} · ${t('common.latestTradingDay')}: ${tradeDate ? fmtDate(tradeDate) : '—'}`}>
        <span className={clsx('w-1.5 h-1.5 rounded-full', freshness.dot)} />
        <span className={freshness.cls}>{freshness.label}</span>
        <span className="text-borderstrong">·</span>
        <span className="mono text-ink">{tradeDate ? fmtDate(tradeDate) : '—'}</span>
      </div>
      <div className="hidden min-[1540px]:flex items-center gap-2 text-[11px] text-muted whitespace-nowrap shrink-0">
        <span className="flex items-center gap-1.5" title={freshness.label}>
          <span className={clsx('w-1.5 h-1.5 rounded-full', freshness.dot)} />
          <span className={freshness.cls}>{freshness.label}</span>
        </span>
        <span className="text-borderstrong">|</span>
        <span title={t('common.latestTradingDay')}>{t('common.latestTradingDay')}: <span className="mono text-ink">{tradeDate ? fmtDate(tradeDate) : '—'}</span></span>
        <span className="text-borderstrong">|</span>
        <span title={t('common.dataUpdated')}>{t('common.dataUpdated')}: <span className="mono text-ink">{ctx?.data_updated_at ? fmtDateTime(ctx.data_updated_at).slice(0, 16) : '—'}</span></span>
      </div>
      <div className={clsx('flex items-center gap-0.5 sm:gap-1 rounded-md border px-1 sm:px-1.5 h-8 ml-0.5 sm:ml-1 shrink-0', 'border-border bg-surface2')} title={t('mode.dataMode')}>
        <ModeIcon size={14} className={clsx('shrink-0', modeInfo.text)} />
        <select
          aria-label={t('mode.dataMode')}
          value={mode}
          title={mode}
          onChange={(e) => setMode(e.target.value as DataMode)}
          className={clsx('mode-select bg-transparent outline-none text-[10.5px] sm:text-[11.5px] font-semibold pr-0.5 cursor-pointer max-w-[150px] sm:max-w-none truncate', modeInfo.text)}
        >
          <option value="FORWARD_PAPER">FORWARD_PAPER</option>
          <option value="HISTORICAL_REPLAY">HISTORICAL_REPLAY</option>
          <option value="DEMO">DEMO</option>
        </select>
        {mode === 'HISTORICAL_REPLAY' && (
          <select
            aria-label={t('mode.replayWindow')}
            value={replayWindow}
            onChange={(e) => setReplayWindow(e.target.value)}
            className="hidden sm:block bg-transparent outline-none text-[11px] text-muted border-l border-border pl-1.5 cursor-pointer"
          >
            <option value="60d">60d</option>
            <option value="250d">250d</option>
          </select>
        )}
      </div>
      <button type="button" className="hidden md:flex btn h-8 w-[120px] xl:w-[132px] min-[1540px]:w-[180px] justify-start text-muted gap-2 px-2.5 shrink-0" onClick={onOpenSearch} aria-label={t('common.search')}>
        <Search size={14} />
        <span className="text-[12px] truncate flex-1 text-left">{t('common.search')}…</span>
        <kbd className="hidden min-[1420px]:inline mono text-[10px] border border-border rounded px-1 py-[1px] bg-surface2">⌘K</kbd>
      </button>
      <button type="button" className="btn btn-ghost btn-sm md:hidden" onClick={onOpenSearch} aria-label={t('common.search')}><Search size={16} /></button>
      <button type="button" className="btn btn-sm !h-8 gap-1.5 border-brand/30 bg-brandweak/50 text-brand hover:bg-brandweak" onClick={onOpenAssistant} title={`${t('assistant.open')} (⌘J / Ctrl+J)`} aria-label={t('assistant.open')} data-testid="assistant-open-btn">
        <Sparkles size={14} /><span className="hidden sm:inline text-[11.5px] font-medium">{t('assistant.open')}</span>
      </button>
      <NotificationsBell />
      <button type="button" className="lang-toggle btn btn-ghost btn-sm !px-1.5 sm:!px-2.5 mono text-[11px]" onClick={() => setLang(lang === 'zh' ? 'en' : 'zh')} title={t('common.language')} aria-label={t('common.language')} data-testid="language-toggle">
        <Languages size={14} /><span className="hidden min-[450px]:inline">{lang === 'zh' ? 'EN' : '中'}</span>
      </button>
      <button type="button" className="btn btn-ghost btn-sm !px-1.5 sm:!px-2.5" onClick={cycleTheme} title={`${t('common.theme')}: ${themeLabel}`} aria-label={t('common.theme')}>
        <ThemeIcon size={15} />
      </button>
      <button type="button" className="btn btn-ghost btn-sm !px-1.5 sm:!px-2.5" onClick={refresh} title={t('common.refresh')} aria-label={t('common.refresh')}>
        <RefreshCw size={14} className={clsx(spinning && 'animate-spin')} />
      </button>
    </header>
  );
}

function DataModeBar() {
  const t = useT();
  const { mode, replayWindow, setReplayWindow } = useAppState();
  const style = MODE_STYLE[mode];
  const Icon = style.icon;
  const descKey = mode === 'FORWARD_PAPER' ? 'mode.FORWARD_PAPER_desc' : mode === 'HISTORICAL_REPLAY' ? 'mode.HISTORICAL_REPLAY_desc' : 'mode.DEMO_desc';
  return (
    <div className={clsx('border-b px-4 py-1 flex items-center gap-2 text-[11.5px] min-h-[30px]', style.bar)}>
      <Icon size={13} className={clsx('shrink-0', style.text)} />
      <span className={clsx('font-semibold mono', style.text)}>{mode}</span>
      <span className="text-muted hidden sm:inline truncate">· {t(descKey)}</span>
      {mode === 'HISTORICAL_REPLAY' && (
        <span className="flex items-center gap-1.5 ml-auto shrink-0">
          <span className="text-muted hidden md:inline">{t('mode.replayWindow')}:</span>
          <Select className="!h-6 !text-[11px] !pl-1.5" value={replayWindow} onChange={(e) => setReplayWindow(e.target.value)} aria-label={t('mode.replayWindow')}>
            <option value="60d">{t('mode.replay60')}</option>
            <option value="250d">{t('mode.replay250')}</option>
          </Select>
        </span>
      )}
      {mode === 'DEMO' && <span className="ml-auto badge badge-warn shrink-0">{t('common.synthetic')}</span>}
      {mode === 'FORWARD_PAPER' && <span className="ml-auto text-muted shrink-0 hidden md:inline">{t('common.readOnly')} · {t('common.nullHint')}</span>}
    </div>
  );
}

export function Shell() {
  const t = useT();
  const [searchOpen, setSearchOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { sidebarCollapsed } = useAppState();
  const loc = useLocation();
  const assistant = useAssistantOptional();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSearchOpen((v) => !v);
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'j') {
        e.preventDefault();
        if (assistant) {
          if (loc.pathname === '/assistant') return;
          assistant.togglePanel();
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [assistant, loc.pathname]);

  useEffect(() => { setMobileOpen(false); }, [loc.pathname]);

  return (
    <div className="min-h-screen bg-bg">
      <Sidebar mobileOpen={mobileOpen} onCloseMobile={() => setMobileOpen(false)} />
      <div className={clsx('min-h-screen flex flex-col transition-[margin] duration-150', sidebarCollapsed ? 'lg:ml-[56px]' : 'lg:ml-[216px]')}>
        <Topbar onOpenSearch={() => setSearchOpen(true)} onOpenMobile={() => setMobileOpen(true)} onOpenAssistant={() => { if (assistant) assistant.togglePanel(); }} />
        <DataModeBar />
        <main className="flex-1 min-w-0 assistant-shift">
          <Outlet />
        </main>
        <footer className="border-t border-border px-4 py-2 text-[10.5px] text-muted flex items-center justify-between gap-3 flex-wrap">
          <span>{t('brand')} · {t('brandSub')} · {t('common.readOnly')} · {t('assistant.localExecution')}</span>
          <span>{t('common.nullHint')}</span>
        </footer>
      </div>
      <AssistantPanel />
      <CommandPalette open={searchOpen} onClose={() => setSearchOpen(false)} />
    </div>
  );
}
