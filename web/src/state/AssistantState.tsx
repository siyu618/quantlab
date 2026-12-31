import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useLocation } from 'react-router-dom';
import { assistantFetch, bootstrapAuth, openSessionEvents, resetAssistantAuth, type AuthInfo, type SSEHandle } from '../api/assistant';
import { useAppState } from './AppState';

const ACTIVE_STATUSES = ['INITIALIZING', 'RUNNING', 'WAITING_FOR_TOOL', 'CANCELLING'];

export interface ContextSpec {
  context_type: string;
  entity_id?: string | null;
  filters?: Record<string, any>;
}

export interface AssistantContextValue {
  auth: AuthInfo | null;
  authError: string | null;
  agents: any[];
  toolsCount: number;
  refreshAgents: () => Promise<void>;
  panelOpen: boolean;
  openPanel: () => void;
  closePanel: () => void;
  togglePanel: () => void;
  panelWidth: number;
  setPanelWidth: (w: number) => void;
  panelCollapsed: boolean;
  setPanelCollapsed: (v: boolean) => void;
  focusedPlanId: string | null;
  setFocusedPlanId: (id: string | null) => void;
  sessions: any[];
  currentSessionId: string | null;
  currentSession: any | null;
  currentMessages: any[];
  liveText: string;
  liveTools: any[];
  liveProgress: string | null;
  busy: boolean;
  sending: boolean;
  error: string | null;
  setError: (e: string | null) => void;
  refreshSessions: () => Promise<void>;
  refreshSession: (id?: string) => Promise<any | null>;
  newSession: (opts?: { title?: string; agent_runtime?: string; mode?: string; context?: ContextSpec | null; contextObject?: any }) => Promise<any>;
  selectSession: (id: string) => Promise<void>;
  renameSession: (id: string, title: string) => Promise<void>;
  setSessionAgent: (runtime: string) => Promise<void>;
  sendMessage: (content: string, contextSpec?: ContextSpec | null, opts?: { agent_runtime?: string; model?: string }) => Promise<void>;
  stopTurn: () => Promise<void>;
  regenerate: () => Promise<void>;
  context: any | null;
  contextLoading: boolean;
  setContextFromSpec: (spec: ContextSpec | null, opts?: { persist?: boolean }) => Promise<void>;
  approvePlan: (planId: string, decision: 'EXECUTE' | 'MODIFY' | 'CANCEL', budgetAcknowledged?: boolean) => Promise<any>;
  notifications: any[];
  unreadCount: number;
  unreadActionCount: number;
  refreshNotifications: () => Promise<void>;
  markNotificationRead: (id: string) => Promise<void>;
  markAllNotificationsRead: () => Promise<void>;
  jobsWaitingCount: number;
  refreshJobsBadge: () => Promise<void>;
  modeMismatch: boolean;
  registerPageContextSpec: (spec: ContextSpec | null) => void;
}

const Ctx = createContext<AssistantContextValue | null>(null);

function lsGet(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}
function lsSet(key: string, value: string | null) {
  try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value); } catch { /* ignore */ }
}

export function AssistantProvider({ children }: { children: ReactNode }) {
  const { mode, replayWindow } = useAppState();
  const location = useLocation();
  const [auth, setAuth] = useState<AuthInfo | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [agents, setAgents] = useState<any[]>([]);
  const [toolsCount, setToolsCount] = useState(0);
  const [panelOpen, setPanelOpen] = useState<boolean>(() => lsGet('ql_assistant_open') === '1');
  const [panelWidth, setPanelWidthState] = useState<number>(() => {
    const v = Number(lsGet('ql_assistant_width') || 440);
    return Number.isFinite(v) ? Math.max(380, Math.min(720, v)) : 440;
  });
  const [panelCollapsed, setPanelCollapsedState] = useState<boolean>(() => lsGet('ql_assistant_collapsed') === '1');
  const [focusedPlanId, setFocusedPlanId] = useState<string | null>(() => new URLSearchParams(window.location.search).get('plan_id'));
  const [sessions, setSessions] = useState<any[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(() => lsGet('ql_assistant_session'));
  const [currentSession, setCurrentSession] = useState<any | null>(null);
  const [liveText, setLiveText] = useState('');
  const [liveTools, setLiveTools] = useState<any[]>([]);
  const [liveProgress, setLiveProgress] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [context, setContext] = useState<any | null>(null);
  const [contextLoading, setContextLoading] = useState(false);
  const [notifications, setNotifications] = useState<any[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [unreadActionCount, setUnreadActionCount] = useState(0);
  const [jobsWaitingCount, setJobsWaitingCount] = useState(0);
  const pageContextSpecRef = useRef<ContextSpec | null>(null);
  const sseRef = useRef<SSEHandle | null>(null);
  const liveTextRef = useRef('');
  const activeTurnRef = useRef<string | null>(null);
  const sseStateRef = useRef<{ sessionId: string | null; turnId: string | null; lastSeq: number; seen: Set<number> }>({ sessionId: null, turnId: null, lastSeq: 0, seen: new Set() });

  useEffect(() => { liveTextRef.current = liveText; }, [liveText]);

  const refreshAgents = useCallback(async () => {
    try {
      const res = await assistantFetch('/assistant/agents');
      setAgents(res.data?.runtimes || []);
    } catch (e: any) {
      setAuthError(e?.message || 'agent discovery failed');
    }
  }, []);

  const refreshSessions = useCallback(async () => {
    try {
      const res = await assistantFetch('/assistant/sessions');
      setSessions(res.sessions || []);
    } catch { /* ignore */ }
  }, []);

  const refreshNotifications = useCallback(async () => {
    try {
      const res = await assistantFetch('/notifications?limit=50');
      setNotifications([...(res.system_notices || []), ...(res.items || [])]);
      setUnreadCount(res.unread_count || 0);
      setUnreadActionCount(res.unread_action_count || 0);
    } catch { /* ignore */ }
  }, []);

  const refreshJobsBadge = useCallback(async () => {
    try {
      const res = await assistantFetch('/jobs?limit=1');
      const active = ['QUEUED', 'STARTING', 'RUNNING', 'WAITING_FOR_USER', 'WAITING_FOR_DATA', 'BLOCKED', 'CANCELLING'].reduce((n: number, k: string) => n + Number(res.counts?.[k] || 0), 0);
      setJobsWaitingCount(active);
    } catch { /* ignore */ }
  }, []);

  // initial bootstrap
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const info = await bootstrapAuth();
        if (cancelled) return;
        setAuth(info);
        setAgents(info.agents || []);
        setToolsCount(info.tools_count || 0);
        await Promise.all([refreshSessions(), refreshNotifications(), refreshJobsBadge()]);
        const urlSid0 = new URLSearchParams(window.location.search).get('session_id');
        const sid = urlSid0 || lsGet('ql_assistant_session');
        if (sid) {
          try {
            const res = await assistantFetch(`/assistant/sessions/${encodeURIComponent(sid)}`);
            if (!cancelled) {
              setCurrentSession(res.session);
              setContext(res.session?.context || null);
            }
          } catch {
            lsSet('ql_assistant_session', null);
            setCurrentSessionId(null);
          }
        }
      } catch (e: any) {
        if (!cancelled) setAuthError(e?.message || 'failed to bootstrap local session');
      }
    })();
    return () => { cancelled = true; };
  }, [refreshSessions, refreshNotifications, refreshJobsBadge]);

  // Deep link support: /assistant?session_id=...&plan_id=... (notifications / job "back to chat").
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const urlSid = params.get('session_id');
    const urlPlan = params.get('plan_id');
    if (urlPlan) setFocusedPlanId(urlPlan);
    if (!urlSid) return;
    if (urlSid === currentSessionId && currentSession) {
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const res = await assistantFetch(`/assistant/sessions/${encodeURIComponent(urlSid)}`);
        if (cancelled) return;
        const sess = res.session;
        setCurrentSession(sess);
        setCurrentSessionId(sess.session_id);
        lsSet('ql_assistant_session', sess.session_id);
        setContext(sess.context || null);
        setLiveText('');
        setLiveTools([]);
        setBusy(ACTIVE_STATUSES.includes(sess.status));
        setError(null);
      } catch {
        if (!cancelled) setError(`无法打开目标会话 ${urlSid}`);
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.search]);

  useEffect(() => {
    const t = window.setInterval(() => { refreshNotifications(); refreshJobsBadge(); }, 15000);
    return () => window.clearInterval(t);
  }, [refreshNotifications, refreshJobsBadge]);

  useEffect(() => {
    const t = window.setInterval(() => { refreshSessions(); }, 20000);
    return () => window.clearInterval(t);
  }, [refreshSessions]);

  const refreshSession = useCallback(async (id?: string) => {
    const sid = id || currentSessionId;
    if (!sid) return null;
    try {
      const res = await assistantFetch(`/assistant/sessions/${encodeURIComponent(sid)}`);
      const sess = res.session;
      setCurrentSession((prev: any) => (prev && prev.session_id !== sid ? prev : sess));
      if (sess?.context) setContext(sess.context);
      if (sess && !ACTIVE_STATUSES.includes(sess.status)) {
        setBusy(false);
        setLiveProgress(null);
      }
      setSessions((prev) => prev.map((s) => (s.session_id === sid ? { ...s, ...sess } : s)));
      return sess;
    } catch {
      return null;
    }
  }, [currentSessionId]);

  // SSE subscription for active turns: keep one stream per (session, active turn), resume from the
  // last sequence and dedupe by sequence/event_id; status-poll refreshes do not restart the stream.
  useEffect(() => {
    if (sseRef.current) { sseRef.current.close(); sseRef.current = null; }
    if (!currentSessionId || !currentSession || !ACTIVE_STATUSES.includes(currentSession.status)) return;
    const sid = currentSessionId;
    const activeTurn = currentSession.active_turn_id;
    if (!activeTurn) return;
    activeTurnRef.current = activeTurn;
    let st = sseStateRef.current;
    if (st.sessionId !== sid || st.turnId !== activeTurn) {
      const first = Number(currentSession.active_turn_first_sequence || 0);
      st = { sessionId: sid, turnId: activeTurn, lastSeq: first > 0 ? first - 1 : 0, seen: new Set<number>() };
      sseStateRef.current = st;
      setLiveText('');
      setLiveTools([]);
    }
    const handleEvent = (evt: any) => {
      if (!evt || evt.session_id !== sid) return;
      const p = evt.payload || {};
      if (activeTurn && p.turn_id && p.turn_id !== activeTurn) return;
      const evSeq = Number(evt.sequence || 0);
      if (evSeq > 0 && st.seen.has(evSeq)) return;
      if (evSeq > 0) { st.seen.add(evSeq); if (evSeq > st.lastSeq) st.lastSeq = evSeq; }
      if (evt.event_type === 'agent_delta') {
        setLiveText((prev) => prev + String(p.delta || ''));
        setBusy(true);
      } else if (evt.event_type === 'tool_started') {
        setLiveTools((prev) => [...prev.filter((t) => t.tool_call_id !== p.tool_call_id), { tool_call_id: p.tool_call_id, tool_name: p.tool_name, status: 'RUNNING', arguments: p.arguments, started_at: evt.timestamp }]);
        setLiveProgress(`tool_started:${p.tool_name}`);
        setBusy(true);
      } else if (evt.event_type === 'tool_completed' || evt.event_type === 'tool_failed') {
        setLiveTools((prev) => prev.map((t) => (t.tool_call_id === p.tool_call_id ? { ...t, status: evt.event_type === 'tool_completed' ? 'OK' : 'ERROR', summary: p.summary, error: p.error, duration_ms: p.duration_ms, cache_hit: p.cache_hit } : t)));
        setLiveProgress(null);
      } else if (evt.event_type === 'agent_message_final') {
        setLiveText(String(p.content || ''));
        refreshSession(sid);
      } else if (evt.event_type === 'waiting_for_user' || evt.event_type === 'research_plan_created') {
        refreshSession(sid);
        refreshNotifications();
        refreshJobsBadge();
      } else if (evt.event_type === 'turn_completed') {
        setBusy(false);
        setSending(false);
        setLiveProgress(null);
        refreshSession(sid);
        refreshNotifications();
        refreshJobsBadge();
        refreshSessions();
      } else if (evt.event_type === 'agent_error') {
        setError(String(p.error || p.error_code || 'agent error'));
      }
    };
    sseRef.current = openSessionEvents(sid, st.lastSeq, handleEvent, () => undefined);
    return () => { sseRef.current?.close(); sseRef.current = null; };
  }, [currentSessionId, currentSession?.active_turn_id, refreshSession, refreshNotifications, refreshJobsBadge, refreshSessions]);

  // polling fallback while busy (covers SSE reconnect)
  useEffect(() => {
    if (!busy || !currentSessionId) return;
    const t = window.setInterval(() => { refreshSession(currentSessionId); }, 2000);
    return () => window.clearInterval(t);
  }, [busy, currentSessionId, refreshSession]);

  const newSession = useCallback(async (opts?: { title?: string; agent_runtime?: string; mode?: string; context?: ContextSpec | null; contextObject?: any }) => {
    setError(null);
    const body: any = { title: opts?.title || '新对话', agent_runtime: opts?.agent_runtime, mode: opts?.mode || mode };
    if (opts?.contextObject) body.context = opts.contextObject;
    else if (opts?.context) {
      const built = await assistantFetch('/assistant/context', { method: 'POST', body: { ...opts.context, mode: opts?.mode || mode, replay_window: replayWindow } });
      body.context = built.context;
    } else if (pageContextSpecRef.current) {
      try {
        const built = await assistantFetch('/assistant/context', { method: 'POST', body: { ...pageContextSpecRef.current, mode: opts?.mode || mode, replay_window: replayWindow } });
        body.context = built.context;
      } catch { /* no context */ }
    }
    const res = await assistantFetch('/assistant/sessions', { method: 'POST', body, mode: opts?.mode || mode });
    const sess = res.session;
    setCurrentSession(sess);
    setCurrentSessionId(sess.session_id);
    lsSet('ql_assistant_session', sess.session_id);
    setContext(sess.context || body.context || null);
    setLiveText('');
    setLiveTools([]);
    setBusy(false);
    setLiveProgress(null);
    await refreshSessions();
    return sess;
  }, [mode, replayWindow, refreshSessions]);

  const selectSession = useCallback(async (id: string) => {
    setError(null);
    try {
      const res = await assistantFetch(`/assistant/sessions/${encodeURIComponent(id)}`);
      const sess = res.session;
      setCurrentSession(sess);
      setCurrentSessionId(id);
      lsSet('ql_assistant_session', id);
      setContext(sess.context || null);
      setLiveText('');
      setLiveTools([]);
      setLiveProgress(null);
      const active = ACTIVE_STATUSES.includes(sess.status);
      setBusy(active);
      if (!active && sess.messages?.length) {
        const last = sess.messages[sess.messages.length - 1];
        if (last.role === 'assistant' && last.status === 'STREAMING') setLiveText(last.content || '');
      }
    } catch (e: any) {
      setError(e?.message || '无法加载会话');
    }
  }, []);

  const renameSession = useCallback(async (id: string, title: string) => {
    await assistantFetch(`/assistant/sessions/${encodeURIComponent(id)}`, { method: 'PATCH', body: { title } });
    await refreshSessions();
    if (currentSessionId === id) await refreshSession(id);
  }, [refreshSessions, refreshSession, currentSessionId]);

  const setSessionAgent = useCallback(async (runtime: string) => {
    if (!currentSessionId) return;
    await assistantFetch(`/assistant/sessions/${encodeURIComponent(currentSessionId)}`, { method: 'PATCH', body: { agent_runtime: runtime } });
    await refreshSession(currentSessionId);
    await refreshSessions();
  }, [currentSessionId, refreshSession, refreshSessions]);

  const setContextFromSpec = useCallback(async (spec: ContextSpec | null, opts?: { persist?: boolean }) => {
    setError(null);
    if (!spec) {
      setContext(null);
      if (currentSessionId && opts?.persist !== false) {
        try { await assistantFetch(`/assistant/sessions/${encodeURIComponent(currentSessionId)}`, { method: 'PATCH', body: { context: null } }); } catch { /* ignore */ }
      }
      return;
    }
    setContextLoading(true);
    try {
      const res = await assistantFetch('/assistant/context', { method: 'POST', body: { ...spec, mode, replay_window: replayWindow } });
      setContext(res.context);
      if (currentSessionId && opts?.persist !== false) {
        try {
          const upd = await assistantFetch(`/assistant/sessions/${encodeURIComponent(currentSessionId)}`, { method: 'PATCH', body: { context: res.context } });
          setCurrentSession(upd.session);
        } catch { /* ignore */ }
      }
    } catch (e: any) {
      setError(e?.message || '上下文加载失败');
    } finally {
      setContextLoading(false);
    }
  }, [mode, replayWindow, currentSessionId]);

  const registerPageContextSpec = useCallback((spec: ContextSpec | null) => { pageContextSpecRef.current = spec; }, []);

  const sendMessage = useCallback(async (content: string, contextSpec?: ContextSpec | null, opts?: { agent_runtime?: string; model?: string }) => {
    const text = content.trim();
    if (!text || sending || busy) return;
    setError(null);
    setSending(true);
    try {
      let sid = currentSessionId;
      // Strict mode isolation: if the page mode changed, start a fresh session in the current mode.
      if (currentSession && currentSession.mode && currentSession.mode !== mode) {
        const sess = await newSession({ mode, agent_runtime: opts?.agent_runtime || currentSession.agent_runtime, context: contextSpec || pageContextSpecRef.current || undefined });
        sid = sess.session_id;
      } else if (!sid) {
        const sess = await newSession({ mode, agent_runtime: opts?.agent_runtime, context: contextSpec || pageContextSpecRef.current || undefined });
        sid = sess.session_id;
      }
      let ctxPayload: any = undefined;
      if (contextSpec) {
        ctxPayload = contextSpec;
      } else if (context && context.data_mode !== mode) {
        ctxPayload = pageContextSpecRef.current || undefined;
      }
      const body: any = { content: text, context: ctxPayload, agent_runtime: opts?.agent_runtime, model: opts?.model };
      setLiveText('');
      setLiveTools([]);
      setLiveProgress('agent_message_started');
      setBusy(true);
      const res = await assistantFetch(`/assistant/sessions/${encodeURIComponent(sid!)}/messages`, { method: 'POST', body, mode });
      sseStateRef.current = { sessionId: sid!, turnId: res.turn_id || null, lastSeq: Number(res.event_sequence_before_turn ?? 0), seen: new Set<number>() };
      if (res.session) setCurrentSession(res.session);
      setSending(false);
      await refreshSession(sid!);
      await refreshSessions();
    } catch (e: any) {
      setSending(false);
      setBusy(false);
      setLiveProgress(null);
      setError(e?.message || '发送失败');
    }
  }, [sending, busy, currentSessionId, currentSession, mode, newSession, context, refreshSession, refreshSessions]);

  const stopTurn = useCallback(async () => {
    if (!currentSessionId) return;
    try {
      const res = await assistantFetch(`/assistant/sessions/${encodeURIComponent(currentSessionId)}/stop`, { method: 'POST', body: {} });
      if (res.session) setCurrentSession(res.session);
    } catch (e: any) {
      setError(e?.message || '停止失败');
    }
    window.setTimeout(() => { refreshSession(); }, 600);
  }, [currentSessionId, refreshSession]);

  const regenerate = useCallback(async () => {
    if (!currentSessionId || busy || sending) return;
    setError(null);
    setSending(true);
    setLiveText('');
    setLiveTools([]);
    setBusy(true);
    try {
      const res = await assistantFetch(`/assistant/sessions/${encodeURIComponent(currentSessionId)}/regenerate`, { method: 'POST', body: {} });
      sseStateRef.current = { sessionId: currentSessionId, turnId: res.turn_id || null, lastSeq: Number(res.event_sequence_before_turn ?? 0), seen: new Set<number>() };
      if (res.session) setCurrentSession(res.session);
      setSending(false);
      await refreshSession(currentSessionId);
    } catch (e: any) {
      setSending(false);
      setBusy(false);
      setError(e?.message || '重新生成失败');
    }
  }, [currentSessionId, busy, sending, refreshSession]);

  const approvePlan = useCallback(async (planId: string, decision: 'EXECUTE' | 'MODIFY' | 'CANCEL', budgetAcknowledged = false) => {
    setError(null);
    try {
      const res = await assistantFetch(`/assistant/research/plans/${encodeURIComponent(planId)}/approve`, { method: 'POST', body: { decision, budget_acknowledged: budgetAcknowledged } });
      await refreshSession(currentSessionId || undefined);
      await refreshNotifications();
      await refreshJobsBadge();
      await refreshSessions();
      return res;
    } catch (e: any) {
      setError(e?.message || '计划操作失败');
      throw e;
    }
  }, [currentSessionId, refreshSession, refreshNotifications, refreshJobsBadge, refreshSessions]);

  const markNotificationRead = useCallback(async (id: string) => {
    try {
      await assistantFetch(`/notifications/${encodeURIComponent(id)}/read`, { method: 'POST', body: {} });
      await refreshNotifications();
    } catch { /* ignore */ }
  }, [refreshNotifications]);

  const markAllNotificationsRead = useCallback(async () => {
    try {
      await assistantFetch('/notifications/read-all', { method: 'POST', body: {} });
      await refreshNotifications();
    } catch { /* ignore */ }
  }, [refreshNotifications]);

  const openPanel = useCallback(() => { setPanelOpen(true); setPanelCollapsedState(false); lsSet('ql_assistant_open', '1'); lsSet('ql_assistant_collapsed', '0'); }, []);
  const closePanel = useCallback(() => { setPanelOpen(false); lsSet('ql_assistant_open', '0'); }, []);
  const togglePanel = useCallback(() => { setPanelOpen((v) => { const n = !v; lsSet('ql_assistant_open', n ? '1' : '0'); return n; }); }, []);
  const setPanelWidth = useCallback((w: number) => {
    const clamped = Math.max(380, Math.min(720, Math.round(w)));
    setPanelWidthState(clamped);
    lsSet('ql_assistant_width', String(clamped));
  }, []);
  const setPanelCollapsed = useCallback((v: boolean) => {
    setPanelCollapsedState(v);
    lsSet('ql_assistant_collapsed', v ? '1' : '0');
  }, []);

  const currentMessages = useMemo(() => currentSession?.messages || [], [currentSession]);
  const modeMismatch = Boolean(currentSession && currentSession.mode && currentSession.mode !== mode);

  const value: AssistantContextValue = {
    auth, authError, agents, toolsCount, refreshAgents,
    panelOpen, openPanel, closePanel, togglePanel, panelWidth, setPanelWidth,
    panelCollapsed, setPanelCollapsed, focusedPlanId, setFocusedPlanId,
    sessions, currentSessionId, currentSession, currentMessages, liveText, liveTools, liveProgress, busy, sending, error, setError,
    refreshSessions, refreshSession, newSession, selectSession, renameSession, setSessionAgent,
    sendMessage, stopTurn, regenerate, context, contextLoading, setContextFromSpec, approvePlan,
    notifications, unreadCount, unreadActionCount, refreshNotifications, markNotificationRead, markAllNotificationsRead,
    jobsWaitingCount, refreshJobsBadge, modeMismatch, registerPageContextSpec,
  };

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAssistant(): AssistantContextValue {
  const v = useContext(Ctx);
  if (!v) throw new Error('useAssistant must be used within AssistantProvider');
  return v;
}

export function useAssistantOptional(): AssistantContextValue | null {
  return useContext(Ctx);
}

export function useAssistantReset() {
  return useCallback(() => { resetAssistantAuth(); }, []);
}
