import {
  ArrowUp, Bot, Check, ChevronDown, ChevronRight, CircleStop, Copy, Download, Expand, FileText, History,
  Loader2, Maximize2, Minimize2, PanelRightClose, Pencil, Play, Plus, RefreshCw, Send, Sparkles, Trash2, X, XCircle,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { assistantFetch, downloadText } from '../api/assistant';
import { useI18n } from '../i18n';
import { fmtDateTime } from '../lib/format';
import { useAppState } from '../state/AppState';
import { useAssistant, type ContextSpec } from '../state/AssistantState';
import { Markdown } from './Markdown';
import { contextDisplayName, strategyLabel, strategyDisplayName } from '../lib/strategies';
import { Badge, Button, Spinner, StatusBadge } from './ui';

export function usePageContextSpec(): ContextSpec | null {
  const loc = useLocation();
  return useMemo(() => {
    const p = loc.pathname;
    const params = new URLSearchParams(loc.search);
    const parts = p.split('/').filter(Boolean);
    if (p === '/' || p === '') return { context_type: 'Overview', filters: { range: params.get('range') || '3M' } };
    if (parts[0] === 'paper') {
      if (parts[1] === 'accounts' && parts[2]) return { context_type: 'Account', entity_id: decodeURIComponent(parts[2]) };
      return { context_type: 'Overview', filters: { tab: params.get('tab') || 'accounts' } };
    }
    if (parts[0] === 'forward') return { context_type: 'Forward', filters: { tab: params.get('tab') || 'overview' } };
    if (parts[0] === 'alpha-library') {
      if (parts[1] === 'factors' && parts[2]) return { context_type: 'Factor', entity_id: decodeURIComponent(parts[2]) };
      const ids = params.get('ids');
      return { context_type: 'Factor', entity_id: ids ? ids.split(',')[0] : null, filters: { q: params.get('q') || '' } };
    }
    if (parts[0] === 'research') return { context_type: 'Research', entity_id: params.get('study_id') || null, filters: { tab: params.get('tab') || '' } };
    if (parts[0] === 'experiments') {
      if (parts[1] && parts[1] !== 'compare') return { context_type: 'Experiment', entity_id: decodeURIComponent(parts[1]) };
      return { context_type: 'Experiment', entity_id: null };
    }
    if (parts[0] === 'papers') {
      if (parts[1]) return { context_type: 'Paper', entity_id: decodeURIComponent(parts[1]) };
      return { context_type: 'Paper', entity_id: null };
    }
    if (parts[0] === 'data-center') return { context_type: 'Dataset', entity_id: params.get('dataset') || null };
    if (parts[0] === 'operations' || parts[0] === 'health' || parts[0] === 'jobs') return { context_type: 'Pipeline', entity_id: null };
    if (parts[0] === 'assistant' || parts[0] === 'settings') return null;
    return null;
  }, [loc.pathname, loc.search]);
}

function specKey(spec: ContextSpec | null | undefined): string {
  if (!spec) return '';
  return `${spec.context_type}:${spec.entity_id || ''}`;
}

/** Same page context when context type + entity match; default filter differences (e.g. range 3M vs {}) are not a conflict. */
export function contextsEquivalent(pageSpec: ContextSpec | null | undefined, ctx: any): boolean {
  if (!pageSpec || !ctx) return false;
  const pt = String(pageSpec.context_type || '').toLowerCase();
  const ct = String(ctx.context_type || '').toLowerCase();
  if (!pt || pt !== ct) return false;
  const pe = pageSpec.entity_id ? String(pageSpec.entity_id) : null;
  const ce = ctx.entity_id ? String(ctx.entity_id) : null;
  return pe === ce;
}

export function quickPromptsFor(loc: string, t: (k: string) => string): string[] {
  const seg = loc.split('/').filter(Boolean)[0] || '';
  if (seg === 'paper') return [t('assistant.qpAccount'), t('assistant.qpCompareAccounts'), t('assistant.qpRisk')];
  if (seg === 'forward') return [t('assistant.qpForward'), t('assistant.qpForwardQuality'), t('assistant.qpHealth')];
  if (seg === 'alpha-library') return [t('assistant.qpFactorCompare'), t('assistant.qpReversal'), t('assistant.qpVolMax')];
  if (seg === 'research') return [t('assistant.qpHypotheses'), t('assistant.qpGaps'), t('assistant.qpMemory')];
  if (seg === 'papers') return [t('assistant.qpPaper'), t('assistant.qpFeasibility'), t('assistant.qpNewHypotheses')];
  if (seg === 'experiments') return [t('assistant.qpExperiments'), t('assistant.qpBacktest'), t('assistant.qpHealth')];
  if (seg === 'operations' || seg === 'jobs' || seg === 'health') return [t('assistant.qpHealth'), t('assistant.qpPipeline'), t('assistant.qpDataQuality')];
  return [t('assistant.qpPnl'), t('assistant.qpAbnormal'), t('assistant.qpForward'), t('assistant.qpDataQuality')];
}

function ErrorBubble({ content, meta, t, onRetry, canRetry }: { content: string; meta: any; t: (k: string) => string; onRetry: () => void; canRetry: boolean }) {
  const code = String(meta?.error_code || '');
  const map: Record<string, string> = {
    EMPTY_RESULT: t('assistant.errEmptyResult'),
    TIMEOUT: t('assistant.errTimeout'),
    MAX_TOOL_ROUNDS: t('assistant.errMaxRounds'),
    RUNTIME_UNAVAILABLE: t('assistant.errRuntimeUnavailable'),
    CANCELLED: t('assistant.stopped'),
    INTERRUPTED_ON_RESTART: t('assistant.errInterrupted'),
  };
  const summary = map[code] || t('assistant.errGeneric');
  const detail = String(meta?.error_detail || content || '');
  return (
    <div className="rounded-md border border-danger/40 bg-danger/5 px-3 py-2 text-[12px] space-y-1.5" data-testid="assistant-error-message">
      <div className="flex items-center gap-1.5 text-danger font-medium"><XCircle size={13} /> {summary}</div>
      {code && <div className="text-[10.5px] text-muted mono">{code}</div>}
      <details className="text-[11px] text-muted">
        <summary className="cursor-pointer">{t('assistant.errorDetails')}</summary>
        <pre className="md-code text-[10px] mt-1 max-h-40 overflow-auto whitespace-pre-wrap">{detail}</pre>
      </details>
      {canRetry && <button type="button" className="btn btn-sm !h-6" onClick={onRetry}><RefreshCw size={11} /> {t('assistant.regenerate')}</button>}
    </div>
  );
}

interface ToolCall {
  tool_call_id: string;
  tool_name: string;
  status: string;
  summary?: string;
  error?: string;
  arguments?: any;
  result?: any;
  duration_ms?: number;
  cache_hit?: boolean;
}

function PlanCard({ plan, planId, status, decided, highlighted, onApprove, t }: { plan: any; planId?: string | null; status: string; decided?: string | null; highlighted?: boolean; onApprove: (decision: 'EXECUTE' | 'MODIFY' | 'CANCEL', ack: boolean) => Promise<void>; t: (k: string) => string }) {
  const [ack, setAck] = useState(false);
  const [working, setWorking] = useState(false);
  const [showSpec, setShowSpec] = useState(false);
  const est = plan.estimate || plan.budget || {};
  const pending = status === 'WAITING_FOR_USER' && !decided;
  const withinBudget = est.within_budget !== false;
  const run = async (decision: 'EXECUTE' | 'MODIFY' | 'CANCEL', useAck = false) => {
    setWorking(true);
    try { await onApprove(decision, useAck); } finally { setWorking(false); }
  };
  return (
    <div className={`panel mt-2 border-brand/30 bg-brandweak/30 ${highlighted ? 'ring-2 ring-brand/70' : ''}`} data-testid="research-plan-card" data-plan-id={planId || undefined}>
      <div className="panel-header !py-2">
        <div className="panel-title text-[12.5px]"><FileText size={14} /> {plan.title || t('assistant.plan')}</div>
        <Badge variant={pending ? 'warn' : decided === 'EXECUTE' ? 'ok' : 'neutral'}>{pending ? t('assistant.planPending') : decided === 'EXECUTE' ? t('assistant.planExecuted') : decided === 'CANCEL' ? t('assistant.planCancelled') : decided === 'MODIFY' ? t('assistant.planModified') : status}</Badge>
      </div>
      <div className="p-3 text-[12px] space-y-1.5 min-w-0 break-words">
        <div><span className="text-muted">{t('assistant.planHypothesis')}: </span>{plan.hypothesis || '—'}</div>
        <div className="grid grid-cols-2 gap-x-3 gap-y-1 min-w-0">
          <div className="min-w-0 break-words"><span className="text-muted">{t('assistant.planData')}: </span><span className="mono">{plan.data_range || '—'}</span></div>
          <div className="min-w-0 break-words"><span className="text-muted">{t('assistant.planExperiments')}: </span><span className="mono">{plan.n_experiments ?? '—'}</span></div>
          <div className="min-w-0 break-words"><span className="text-muted">{t('assistant.planFactors')}: </span>{Array.isArray(plan.factors) ? plan.factors.join(', ') : (plan.factors || '—')}</div>
          <div className="min-w-0 break-words"><span className="text-muted">{t('assistant.planControls')}: </span>{plan.controls || '—'}</div>
          <div className="min-w-0 break-words"><span className="text-muted">{t('assistant.planEstimate')}: </span><span className="mono">~{est.estimated_runtime_minutes ?? '—'} min / {est.estimated_memory_gb ?? '—'} GB</span></div>
          <div className="min-w-0 break-words col-span-2"><span className="text-muted">{t('assistant.planCost')}: </span>{est.cost_model?.backtest_cost || '—'}</div>
        </div>
        {plan.research_stage && <div><span className="text-muted">stage: </span><Badge variant="warn">{plan.research_stage}</Badge></div>}
        {Array.isArray(plan.limitations) && plan.limitations.length > 0 && (
          <ul className="list-disc pl-4 text-[11.5px] text-muted space-y-0.5">
            {plan.limitations.map((x: string, i: number) => <li key={i}>{x}</li>)}
          </ul>
        )}
        {!withinBudget && <div className="text-warn text-[11.5px]">{t('assistant.budgetWarn')}</div>}
        {(plan.spec_yaml || plan.validation || plan.compilation) && (
          <div>
            <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[11px]" onClick={() => setShowSpec((v) => !v)}>
              {showSpec ? <ChevronDown size={12} /> : <ChevronRight size={12} />} {t('assistant.planSpec')}
              {plan.validation?.valid != null && <Badge variant={plan.validation.valid ? 'ok' : 'danger'} className="ml-1">{plan.validation.valid ? 'VALID' : 'INVALID'}</Badge>}
              {plan.compilation?.plan_hash && <span className="mono ml-1 text-muted">{String(plan.compilation.plan_hash).slice(0, 12)}</span>}
            </button>
            {showSpec && (
              <pre className="md-code text-[10.5px] max-h-52 overflow-auto mt-1">{plan.spec_yaml || JSON.stringify({ validation: plan.validation, compilation: plan.compilation }, null, 2)}</pre>
            )}
          </div>
        )}
        {pending && (
          <div className="pt-2 border-t border-border/60 space-y-2">
            {!withinBudget && (
              <label className="flex items-center gap-1.5 text-[11.5px]">
                <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> {t('assistant.budgetAck')}
              </label>
            )}
            <div className="flex flex-wrap gap-1.5">
              <Button size="sm" variant="primary" disabled={working || (!withinBudget && !ack)} onClick={() => run('EXECUTE', !withinBudget && ack)} data-testid="plan-execute">
                {working ? <Spinner /> : <Play size={12} />} {t('assistant.execute')}
              </Button>
              <Button size="sm" disabled={working} onClick={() => run('MODIFY')} data-testid="plan-modify"><Pencil size={12} /> {t('assistant.modify')}</Button>
              <Button size="sm" variant="danger" disabled={working} onClick={() => run('CANCEL')} data-testid="plan-cancel"><X size={12} /> {t('assistant.cancelPlan')}</Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function ToolCallCard({ call, t }: { call: ToolCall; t: (k: string) => string }) {
  const [open, setOpen] = useState(false);
  const ok = call.status === 'OK';
  return (
    <div className="rounded border border-border bg-surface2/60 text-[11.5px]" data-testid="tool-call-card" data-tool-call-id={call.tool_call_id}>
      <button type="button" className="w-full flex items-center gap-1.5 px-2 py-1 text-left hover:bg-surface2" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        {call.status === 'RUNNING' ? <Loader2 size={12} className="animate-spin text-brand" /> : ok ? <Check size={12} className="text-ok" /> : <XCircle size={12} className="text-danger" />}
        <span className="mono font-medium">{call.tool_name}</span>
        <span className="text-muted truncate flex-1">{call.summary || call.error || ''}</span>
        {call.cache_hit && <Badge variant="neutral">{t('assistant.cacheHit')}</Badge>}
        {call.duration_ms != null && <span className="mono text-muted">{call.duration_ms}ms</span>}
        <Badge variant={call.status === 'RUNNING' ? 'blue' : ok ? 'ok' : 'danger'}>{call.status === 'RUNNING' ? t('assistant.toolRunning') : ok ? 'OK' : t('assistant.toolFailed')}</Badge>
      </button>
      {open && (
        <div className="border-t border-border px-2 py-1.5 space-y-1.5">
          {call.arguments && <div><div className="text-muted text-[10.5px]">{t('assistant.parameters')}</div><pre className="md-code text-[10.5px] max-h-32 overflow-auto">{JSON.stringify(call.arguments, null, 2)}</pre></div>}
          {(call.result || call.summary) && <div><div className="text-muted text-[10.5px]">{t('assistant.result')}</div><pre className="md-code text-[10.5px] max-h-48 overflow-auto">{call.result ? JSON.stringify(call.result?.data ?? call.result, null, 2).slice(0, 6000) : call.summary}</pre></div>}
        </div>
      )}
    </div>
  );
}

interface ChatCoreProps {
  variant: 'panel' | 'page';
  onClose?: () => void;
  onCollapse?: () => void;
  onToggleFullscreen?: () => void;
  fullscreenActive?: boolean;
}

export function ChatCore({ variant, onClose, onCollapse, onToggleFullscreen, fullscreenActive }: ChatCoreProps) {
  const { t, lang } = useI18n();
  const a = useAssistant();
  const loc = useLocation();
  const navigate = useNavigate();
  const { mode } = useAppState();
  const pageSpec = usePageContextSpec();
  const [showHistory, setShowHistory] = useState(false);
  const [input, setInput] = useState('');
  const [manualCtxOpen, setManualCtxOpen] = useState(false);
  const [manualType, setManualType] = useState('Account');
  const [manualId, setManualId] = useState('');
  const [toolDetails, setToolDetails] = useState<any[]>([]);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [renameText, setRenameText] = useState('');
  const [ctxDismissed, setCtxDismissed] = useState<string>('');
  const [elapsedMs, setElapsedMs] = useState<number>(0);
  const turnStartRef = useRef<number | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => { a.registerPageContextSpec(pageSpec); }, [pageSpec, a.registerPageContextSpec]);

  // fetch detailed tool calls for current session
  const sessionId = a.currentSessionId;
  useEffect(() => {
    if (!sessionId) { setToolDetails([]); return; }
    let cancelled = false;
    assistantFetch(`/assistant/sessions/${encodeURIComponent(sessionId)}/tool-calls`)
      .then((res) => { if (!cancelled) setToolDetails(res.tool_calls || []); })
      .catch(() => { if (!cancelled) setToolDetails([]); });
    return () => { cancelled = true; };
  }, [sessionId, a.currentSession?.updated_at, a.currentSession?.status, a.liveTools.length]);

  const mergedToolCalls = useMemo(() => {
    const map = new Map<string, ToolCall>();
    for (const c of toolDetails || []) map.set(c.tool_call_id, c);
    for (const c of a.liveTools || []) {
      const prev = map.get(c.tool_call_id) || {} as any;
      map.set(c.tool_call_id, { ...prev, ...c });
    }
    return Array.from(map.values());
  }, [toolDetails, a.liveTools]);

  const callsByTurn = useMemo(() => {
    const m: Record<string, ToolCall[]> = {};
    for (const c of mergedToolCalls) {
      const key = (c as any).turn_id || `all:${c.tool_call_id}`;
      (m[key] ||= []).push(c);
    }
    return m;
  }, [mergedToolCalls]);

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [a.currentMessages.length, a.liveText, a.liveTools.length, a.currentSession?.updated_at]);

  useEffect(() => {
    if (!(a.busy || a.sending)) {
      turnStartRef.current = null;
      setElapsedMs(0);
      return;
    }
    if (turnStartRef.current == null) turnStartRef.current = Date.now();
    const tick = () => setElapsedMs(Date.now() - (turnStartRef.current || Date.now()));
    tick();
    const timer = window.setInterval(tick, 500);
    return () => window.clearInterval(timer);
  }, [a.busy, a.sending]);

  const fmtElapsed = (ms: number) => {
    const s = Math.max(0, ms) / 1000;
    return s < 60 ? `${s.toFixed(1)}s` : `${Math.floor(s / 60)}m${String(Math.floor(s % 60)).padStart(2, '0')}s`;
  };

  const pageChanged = Boolean(a.context && pageSpec && !contextsEquivalent(pageSpec, a.context) && ctxDismissed !== specKey(pageSpec));

  useEffect(() => {
    if (!a.focusedPlanId) return;
    const timer = window.setTimeout(() => {
      const el = document.querySelector(`[data-plan-id="${a.focusedPlanId}"]`);
      if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [a.focusedPlanId, a.currentSessionId, a.currentMessages.length]);

  const send = async (text?: string) => {
    const content = (text ?? input).trim();
    if (!content || a.busy || a.sending) return;
    setInput('');
    setCtxDismissed('');
    const spec = pageSpec && (!a.context || contextsEquivalent(pageSpec, a.context)) ? pageSpec : undefined;
    await a.sendMessage(content, spec);
  };

  const exportMarkdown = () => {
    const lines = [`# ${a.currentSession?.title || t('assistant.title')}`, '', `mode: ${a.currentSession?.mode || mode}`, ''];
    for (const m of a.currentMessages) {
      lines.push(`## ${m.role === 'user' ? 'User' : 'Assistant'}`, '', m.content || '', '');
    }
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-');
    downloadText(`quantlab-assistant-${stamp}.md`, lines.join('\n'));
  };

  const lastAssistantId = useMemo(() => {
    const arr = a.currentMessages.filter((m: any) => m.role === 'assistant');
    return arr.length ? arr[arr.length - 1].message_id : null;
  }, [a.currentMessages]);

  const promptList = quickPromptsFor(loc.pathname, t);
  const agents = a.agents || [];
  const selectedAgent = a.currentSession?.agent_runtime || (mode === 'DEMO' ? 'mock' : agents.find((x) => x.available && !x.synthetic_demo_only)?.runtime_id) || 'mock';
  const openJobs = () => { if (variant === 'panel') a.closePanel(); navigate('/jobs'); };

  return (
    <div className="flex flex-col h-full min-h-0 bg-surface" data-testid="assistant-chat">
      {/* header */}
      <div className="flex items-center gap-1.5 px-3 h-11 border-b border-border shrink-0">
        <Sparkles size={15} className="text-brand shrink-0" />
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-semibold leading-4 truncate flex items-center gap-1.5">
            {t('assistant.title')}
            {a.currentSession?.status && <StatusBadge status={a.currentSession.status} className="!py-0 !text-[9.5px]" />}
          </div>
          <div className="text-[10.5px] text-muted truncate flex items-center gap-1">
            {a.currentSession?.title || t('assistant.subtitle')}
            {a.currentSession?.mode && <Badge variant={a.currentSession.mode === 'DEMO' ? 'warn' : 'neutral'} className="!py-0 !text-[9.5px]">{a.currentSession.mode}</Badge>}
          </div>
        </div>
        <button type="button" className="btn btn-ghost btn-sm !px-1.5" title={t('assistant.newChat')} aria-label={t('assistant.newChat')} onClick={() => { a.newSession({ mode, agent_runtime: selectedAgent }).then(() => setShowHistory(false)); }}>
          <Plus size={15} />
        </button>
        <button type="button" className={a.sessions.length ? 'btn btn-ghost btn-sm !px-1.5' : 'btn btn-ghost btn-sm !px-1.5'} title={t('assistant.history')} aria-label={t('assistant.history')} onClick={() => { setShowHistory((v) => !v); a.refreshSessions(); }}>
          <History size={15} />
        </button>
        {onToggleFullscreen && (
          <button type="button" className="btn btn-ghost btn-sm !px-1.5" title={fullscreenActive ? t('assistant.exitFullscreen') : t('assistant.fullscreen')} aria-label={fullscreenActive ? t('assistant.exitFullscreen') : t('assistant.fullscreen')} onClick={onToggleFullscreen}>
            {fullscreenActive ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
        )}
        {variant === 'panel' && onCollapse && (
          <button type="button" className="btn btn-ghost btn-sm !px-1.5" title={t('assistant.collapse')} aria-label={t('assistant.collapse')} onClick={onCollapse} data-testid="assistant-collapse">
            <PanelRightClose size={15} />
          </button>
        )}
        {variant === 'panel' && onClose && (
          <button type="button" className="btn btn-ghost btn-sm !px-1.5" title={t('assistant.close')} aria-label={t('assistant.close')} onClick={onClose}>
            <X size={15} />
          </button>
        )}
      </div>

      {a.authError && <div className="px-3 py-1.5 text-[11.5px] text-danger bg-danger/5 border-b border-danger/20">{t('assistant.authError')}: {a.authError}</div>}

      {showHistory && (
        <div className="border-b border-border bg-surface2/50 max-h-56 overflow-y-auto shrink-0" data-testid="assistant-history">
          <div className="px-3 py-1.5 flex items-center justify-between">
            <span className="section-label">{t('assistant.history')}</span>
            <button type="button" className="btn btn-ghost btn-sm !h-6" onClick={() => { a.refreshSessions(); }}><RefreshCw size={12} /></button>
          </div>
          {a.sessions.length === 0 && <div className="px-3 pb-2 text-[12px] text-muted">{t('assistant.noSessions')}</div>}
          {a.sessions.map((s: any) => (
            <div key={s.session_id} className={`px-3 py-1.5 flex items-center gap-2 text-[12px] cursor-pointer hover:bg-surface2 ${s.session_id === a.currentSessionId ? 'bg-brandweak/60' : ''}`} onClick={() => { if (renaming !== s.session_id) { a.selectSession(s.session_id).then(() => setShowHistory(false)); } }}>
              <div className="min-w-0 flex-1">
                {renaming === s.session_id ? (
                  <input autoFocus className="input !h-6 !text-[11.5px] w-full" value={renameText} onChange={(e) => setRenameText(e.target.value)} onBlur={() => { setRenaming(null); }} onKeyDown={(e) => { if (e.key === 'Enter') { a.renameSession(s.session_id, renameText || s.title); setRenaming(null); } if (e.key === 'Escape') setRenaming(null); }} onClick={(e) => e.stopPropagation()} />
                ) : (
                  <div className="truncate font-medium">{s.title}</div>
                )}
                <div className="text-[10.5px] text-muted flex items-center gap-1.5">
                  <span>{s.mode}</span><span>·</span><span>{s.agent_runtime}</span><span>·</span><span>{fmtDateTime(s.updated_at).slice(0, 16)}</span>
                </div>
              </div>
              <StatusBadge status={s.status} />
              <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1" title={t('assistant.rename')} onClick={(e) => { e.stopPropagation(); setRenaming(s.session_id); setRenameText(s.title); }}><Pencil size={12} /></button>
            </div>
          ))}
        </div>
      )}

      {/* context area */}
      <div className="px-3 py-2 border-b border-border bg-surface2/30 shrink-0 space-y-1.5" data-testid="assistant-context">
        <div className="flex items-center gap-1.5 text-[11px]">
          <span className="section-label">{t('assistant.contextTitle')}</span>
          <div className="flex-1" />
          <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[11px]" onClick={() => setManualCtxOpen((v) => !v)}><Plus size={12} /> {t('assistant.addContext')}</button>
        </div>
        {a.context ? (
          <div className="flex items-start gap-2 rounded border border-border bg-surface px-2 py-1.5 text-[11.5px]">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5 flex-wrap">
                <Badge variant="blue">{a.context.context_type}</Badge>
                <span className="font-medium truncate" title={a.context.display_name}>{contextDisplayName(a.context, lang)}</span>
                <Badge variant={a.context.data_mode === 'DEMO' ? 'warn' : 'neutral'}>{a.context.data_mode}</Badge>
              </div>
              <div className="text-[10.5px] text-muted mt-0.5 flex flex-wrap gap-x-2">
                <span>{t('assistant.contextAsOf')}: <span className="mono">{a.context.as_of || '—'}</span></span>
                <span>{t('assistant.dataVersionShort')}: <span className="mono">{a.context.data_version || '—'}</span></span>
                {a.context.entity_id && <span>id: <span className="mono">{a.context.entity_id}</span></span>}
              </div>
            </div>
            <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1" title={t('assistant.removeContext')} onClick={() => a.setContextFromSpec(null)}><Trash2 size={12} /></button>
          </div>
        ) : (
          <div className="text-[11.5px] text-muted flex items-center justify-between gap-2">
            <span>{t('assistant.noContext')}</span>
            {pageSpec && (
              <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[11px]" onClick={() => a.setContextFromSpec(pageSpec)}>{t('assistant.addPageContext')}</button>
            )}
          </div>
        )}
        {a.contextLoading && <div className="text-[11px] text-muted flex items-center gap-1"><Spinner className="!w-3 !h-3" /> {t('common.loading')}</div>}
        {pageChanged && (
          <div className="flex items-center gap-2 rounded border border-warn/40 bg-warn/5 px-2 py-1 text-[11px] text-warn" data-testid="context-change-banner">
            <span className="flex-1">{t('assistant.contextChanged').replace('{name}', pageSpec?.entity_id || pageSpec?.context_type || '')}</span>
            <button type="button" className="btn btn-sm !h-6 !px-1.5" onClick={() => { a.setContextFromSpec(pageSpec); setCtxDismissed(''); }}>{t('assistant.updateContext')}</button>
            <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5" onClick={() => setCtxDismissed(specKey(pageSpec))}>{t('assistant.keepContext')}</button>
          </div>
        )}
        {a.modeMismatch && <div className="text-[11px] text-warn rounded border border-warn/40 bg-warn/5 px-2 py-1" data-testid="mode-mismatch">{t('assistant.modeMismatch').replace('{mode}', mode)}</div>}
        {manualCtxOpen && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <select className="select !h-7 !text-[11.5px]" value={manualType} onChange={(e) => setManualType(e.target.value)} aria-label={t('assistant.contextTypes')}>
              {['Overview', 'Account', 'Position', 'Order', 'Trade', 'Forward', 'Factor', 'Research', 'Experiment', 'Paper', 'Dataset', 'Pipeline', 'Error'].map((ct) => <option key={ct} value={ct}>{ct}</option>)}
            </select>
            <input className="input !h-7 !text-[11.5px] flex-1 min-w-[100px]" placeholder={t('assistant.entityId')} value={manualId} onChange={(e) => setManualId(e.target.value)} aria-label={t('assistant.entityId')} />
            <button type="button" className="btn btn-sm !h-7" onClick={() => { a.setContextFromSpec({ context_type: manualType, entity_id: manualId.trim() || null }); setManualCtxOpen(false); setManualId(''); }}>{t('assistant.apply')}</button>
          </div>
        )}
      </div>

      {/* compact provenance / data quality strip */}
      <div className="px-3 py-1 border-b border-border bg-surface text-[10px] text-muted flex flex-wrap items-center gap-x-2.5 gap-y-0.5 shrink-0" data-testid="assistant-data-provenance">
        <span>{t('assistant.dataSource')}: <span className="text-ink">{a.context?.context_type ? contextDisplayName(a.context, lang) : (a.currentSession?.mode || mode)}</span></span>
        <span>{t('assistant.dataCutoff')}: <span className="mono text-ink">{a.context?.as_of || a.currentSession?.data_version || a.auth?.data_version || '—'}</span></span>
        {a.context?.data_version && <span>data_version: <span className="mono text-ink">{a.context.data_version}</span></span>}
        {a.currentSession?.mode === 'DEMO' && <Badge variant="warn" className="!py-0 !text-[9.5px]">{t('assistant.syntheticDemo')}</Badge>}
        {((a.context?.warnings && a.context.warnings.length > 0) || a.modeMismatch) && (
          <span className="text-warn" title={String((a.context?.warnings || []).join('; '))}>{t('assistant.qualityWarnings')}: {(a.context?.warnings || []).slice(0, 2).join('; ') || t('assistant.modeMismatch').replace('{mode}', mode)}</span>
        )}
      </div>

      {/* messages */}
      <div className="flex-1 min-h-0 overflow-y-auto px-3 py-3 space-y-3" ref={listRef} data-testid="assistant-messages">
        {a.currentMessages.length === 0 && !a.liveText && !a.busy && (
          <div className="text-center py-8 space-y-2">
            <Bot size={26} className="mx-auto text-muted" />
            <div className="text-[13px] font-medium">{t('assistant.noMessages')}</div>
            <div className="text-[11.5px] text-muted max-w-sm mx-auto">{t('assistant.emptyHint')}</div>
          </div>
        )}
        {a.currentMessages.map((m: any) => {
          if (a.busy && m.role === 'assistant' && m.status === 'STREAMING') return null;
          const isUser = m.role === 'user';
          const isLastAssistant = m.message_id === lastAssistantId;
          const plan = m.meta?.plan;
          const planRec = m.meta?.plan_id ? (a.currentSession?.plans || []).find((p: any) => p.plan_id === m.meta.plan_id) : null;
          const decided = planRec?.decision || m.meta?.decision || null;
          const planStillPending = m.status === 'WAITING_FOR_USER' && (planRec ? planRec.status === 'WAITING_FOR_USER' : (a.currentSession?.pending_plans || []).some((p: any) => p.plan_id === m.meta?.plan_id));
          const decidedLabel = decided === 'EXECUTE' ? t('assistant.planExecuted') : decided === 'CANCEL' ? t('assistant.planCancelled') : decided === 'MODIFY' ? t('assistant.planModified') : null;
          const turnTools = callsByTurn[m.turn_id] || [];
          const content = m.content || '';
          return (
            <div key={m.message_id} className={isUser ? 'flex justify-end' : ''} data-testid={`message-${m.role}`}>
              {isUser ? (
                <div className="max-w-[88%] rounded-md bg-brand text-white px-3 py-2 text-[12.5px] whitespace-pre-wrap break-words">{content}</div>
              ) : (
                <div className="space-y-1.5 min-w-0">
                  <div className="flex items-center gap-1.5 text-[10.5px] text-muted">
                    <Bot size={12} /> {m.meta?.runtime || a.currentSession?.agent_runtime || 'agent'}
                    {m.status && m.status !== 'FINAL' && (
                      m.status === 'WAITING_FOR_USER' ? (
                        planStillPending
                          ? <StatusBadge status="WAITING_FOR_USER" label={t('assistant.waitingYou')} />
                          : decidedLabel ? <Badge variant={decided === 'EXECUTE' ? 'ok' : 'neutral'}>{decidedLabel}</Badge> : null
                      ) : <StatusBadge status={m.status} label={m.status === 'CANCELLED' ? t('assistant.stopped') : undefined} />
                    )}
                  </div>
                  {turnTools.length > 0 && (
                    <div className="space-y-1">
                      <div className="text-[10.5px] text-muted flex items-center gap-1"><ChevronDown size={11} /> {t('assistant.toolCalls')} ({turnTools.length})</div>
                      {turnTools.map((c) => <ToolCallCard key={c.tool_call_id} call={c} t={t} />)}
                    </div>
                  )}
                  {m.status === 'ERROR' ? (
                    <ErrorBubble content={content} meta={m.meta} t={t} canRetry={isLastAssistant && !a.busy} onRetry={() => a.regenerate()} />
                  ) : content ? <div className="rounded-md border border-border bg-surface px-3 py-2 min-w-0 overflow-hidden"><Markdown content={content} /></div> : (m.status === 'STREAMING' && !a.liveText && <div className="text-[11.5px] text-muted flex items-center gap-1"><Spinner className="!w-3 !h-3" /> {t('assistant.thinking')}</div>)}
                  {plan && <PlanCard plan={plan} planId={m.meta?.plan_id} highlighted={Boolean(a.focusedPlanId && a.focusedPlanId === m.meta?.plan_id)} status={planStillPending ? 'WAITING_FOR_USER' : (decided || 'DECIDED')} decided={planStillPending ? null : decided} t={t} onApprove={async (decision, ack) => { await a.approvePlan(m.meta.plan_id, decision, ack); }} />}
                  {!plan && m.meta?.plan_id && planStillPending && (
                    <div className="text-[11.5px] text-warn">{t('assistant.waitingYou')} — <button type="button" className="link" onClick={() => { a.refreshSession(); }}>{t('common.refresh')}</button></div>
                  )}
                  {!isUser && content && (
                    <div className="flex items-center gap-1 flex-wrap">
                      <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[10.5px]" onClick={() => { navigator.clipboard?.writeText(content); setCopiedId(m.message_id); setTimeout(() => setCopiedId(null), 1200); }}>
                        {copiedId === m.message_id ? <Check size={11} /> : <Copy size={11} />} {copiedId === m.message_id ? t('assistant.copied') : t('assistant.copy')}
                      </button>
                      {isLastAssistant && <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[10.5px]" disabled={a.busy} onClick={() => a.regenerate()}><RefreshCw size={11} /> {t('assistant.regenerate')}</button>}
                      {m.meta?.job_id && <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[10.5px]" onClick={() => navigate(`/jobs/${m.meta.job_id}`)}><FileText size={11} /> {t('assistant.viewJob')}</button>}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
        {a.busy && (
          <div className="space-y-1.5" data-testid="assistant-streaming">
            <div className="flex items-center gap-1.5 text-[10.5px] text-muted">
              <Bot size={12} /> <Spinner className="!w-3 !h-3" />
              <span>{(() => {
                const running = (a.liveTools || []).find((c: any) => c.status === 'RUNNING');
                return running ? t('assistant.callingTool').replace('{name}', running.tool_name) : t('assistant.thinking');
              })()}</span>
              <span className="mono" data-testid="assistant-elapsed">{t('assistant.elapsed')} {fmtElapsed(elapsedMs)}</span>
              {(a.liveTools || []).length > 0 && (
                <span className="text-muted">{t('assistant.completedSteps')} {(a.liveTools || []).filter((c: any) => c.status !== 'RUNNING').length}/{(a.liveTools || []).length}</span>
              )}
            </div>
            {a.liveTools.length > 0 && (
              <div className="space-y-1">
                {a.liveTools.map((c: any) => <ToolCallCard key={c.tool_call_id} call={c} t={t} />)}
              </div>
            )}
            {a.liveText && <div className="rounded-md border border-border bg-surface px-3 py-2 min-w-0 overflow-hidden"><Markdown content={a.liveText} /></div>}
          </div>
        )}
        {a.error && <div className="rounded border border-danger/40 bg-danger/5 px-2.5 py-1.5 text-[11.5px] text-danger flex items-center gap-2" role="alert"><XCircle size={13} /> <span className="flex-1">{a.error}</span><button type="button" className="btn btn-ghost btn-sm !h-6 !px-1" onClick={() => a.setError(null)}><X size={12} /></button></div>}
      </div>

      {/* composer */}
      <div className="border-t border-border p-2.5 shrink-0 space-y-2 bg-surface chat-composer-sticky">
        <div className="quick-prompts-row">
          {promptList.slice(0, 4).map((p) => (
            <button key={p} type="button" className="shrink-0 rounded-full border border-border bg-surface2 px-2 py-0.5 text-[10.5px] text-muted hover:text-ink hover:border-brand/40 max-w-[240px] truncate" title={p} onClick={() => send(p)} disabled={a.busy || a.sending}>
              {p}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1.5 flex-nowrap overflow-x-auto text-[11px]">
          <label className="flex items-center gap-1 text-muted shrink-0">
            {t('assistant.agent')}:
            <select className="select !h-6 !text-[11px] !pl-1.5 max-w-[130px]" value={selectedAgent} onChange={(e) => { if (a.currentSessionId) a.setSessionAgent(e.target.value); else a.newSession({ mode, agent_runtime: e.target.value }); }} aria-label={t('assistant.agent')} disabled={a.busy}>
              {agents.map((ag: any) => (
                <option key={ag.runtime_id} value={ag.runtime_id} disabled={!ag.available || (ag.runtime_id === 'mock' && mode !== 'DEMO')}>
                  {ag.runtime_id === 'mock' ? t('assistant.mockHint') + (mode !== 'DEMO' ? ' — DEMO only' : '') : (ag.label || ag.runtime_id)}{!ag.available ? ' — UNAVAILABLE' : ''}
                </option>
              ))}
            </select>
          </label>
          {a.currentSession?.mode === 'DEMO' && <Badge variant="warn">{t('assistant.syntheticDemo')}</Badge>}
          <div className="flex-1" />
          <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[10.5px]" onClick={exportMarkdown} disabled={!a.currentMessages.length}><Download size={11} /> {t('assistant.exportMd')}</button>
          <button type="button" className="btn btn-ghost btn-sm !h-6 !px-1.5 text-[10.5px]" onClick={openJobs}><FileText size={11} /> {t('nav.jobs')}{a.jobsWaitingCount > 0 ? ` (${a.jobsWaitingCount})` : ''}</button>
        </div>
        <div className="flex items-end gap-1.5">
          <textarea
            ref={inputRef}
            className="input !h-auto min-h-[60px] max-h-40 py-1.5 resize-y flex-1 text-[12.5px] leading-5"
            rows={2}
            placeholder={t('assistant.placeholder')}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                send();
              }
            }}
            aria-label={t('assistant.placeholder')}
            data-testid="assistant-input"
          />
          {a.busy || a.sending ? (
            <Button variant="danger" onClick={() => a.stopTurn()} title={t('assistant.stop')} data-testid="assistant-stop"><CircleStop size={14} /> {t('assistant.stop')}</Button>
          ) : (
            <Button variant="primary" onClick={() => send()} disabled={!input.trim()} title={t('assistant.send')} data-testid="assistant-send"><Send size={14} /> {t('assistant.send')}</Button>
          )}
        </div>
        <div className="text-[10px] text-muted flex items-center justify-between gap-2">
          <span>{t('assistant.composerHint')}</span>
          {a.auth?.data_version && <span className="mono">{a.auth.data_version}</span>}
        </div>
      </div>
    </div>
  );
}

export { PlanCard, ToolCallCard, ErrorBubble };
