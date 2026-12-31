import { getMode } from './client';

/** Local session bootstrap + CSRF-protected execution API client (Phase 8.3). */
let csrfToken: string | null = null;
let tokenValue: string | null = null;
let bootstrapPromise: Promise<AuthInfo> | null = null;

export interface AuthInfo {
  session_id: string;
  csrf_token: string;
  session_token?: string;
  expires_at: number;
  agents: any[];
  tools_count: number;
  data_mode: string;
  data_version?: string | null;
}

export async function bootstrapAuth(force = false): Promise<AuthInfo> {
  if (!force && csrfToken) {
    return { session_id: '', csrf_token: csrfToken, expires_at: 0, agents: [], tools_count: 0, data_mode: getMode() };
  }
  if (!force && bootstrapPromise) return bootstrapPromise;
  bootstrapPromise = (async () => {
    const res = await fetch('/api/v1/auth/bootstrap', { method: 'GET', headers: { Accept: 'application/json' }, credentials: 'same-origin' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new AssistantApiError(res.status, data?.error?.code || `http_${res.status}`, data?.error?.message || 'bootstrap failed');
    csrfToken = data.csrf_token;
    tokenValue = data.session_token || null;
    return data as AuthInfo;
  })();
  try {
    return await bootstrapPromise;
  } finally {
    bootstrapPromise = null;
  }
}

export class AssistantApiError extends Error {
  status: number;
  code: string;
  detail: unknown;
  constructor(status: number, code: string, message: string, detail?: unknown) {
    super(message);
    this.name = 'AssistantApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export interface AssistantFetchOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  body?: unknown;
  mode?: string;
  replayWindow?: string;
  signal?: AbortSignal;
}

export async function assistantFetch<T = any>(path: string, opts: AssistantFetchOptions = {}): Promise<T> {
  const method = opts.method || 'GET';
  const doRequest = async () => {
    const auth = csrfToken ? { csrf_token: csrfToken } : await bootstrapAuth();
    const headers: Record<string, string> = { Accept: 'application/json', 'X-QuantLab-Mode': opts.mode || getMode() };
    if (tokenValue) headers.Authorization = `Bearer ${tokenValue}`;
    if (method !== 'GET') {
      headers['Content-Type'] = 'application/json';
      headers['X-QuantLab-CSRF'] = auth.csrf_token;
    }
    const rw = opts.replayWindow;
    if (rw) headers['X-QuantLab-Replay-Window'] = rw;
    const res = await fetch(`/api/v1${path}`, {
      method,
      headers,
      body: method === 'GET' ? undefined : JSON.stringify(opts.body ?? {}),
      credentials: 'same-origin',
      signal: opts.signal,
    });
    return res;
  };
  let res = await doRequest();
  if (res.status === 401) {
    csrfToken = null;
    await bootstrapAuth(true);
    res = await doRequest();
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error;
    throw new AssistantApiError(res.status, err?.code || `http_${res.status}`, err?.message || `HTTP ${res.status}`, err?.detail);
  }
  return data as T;
}

export interface SSEHandle {
  close: () => void;
}

export function openSessionEvents(sessionId: string, afterSequence: number, onEvent: (evt: any) => void, onError?: (err: any) => void, terminalStatuses?: string[]): SSEHandle {
  let closed = false;
  let lastSeq = Math.max(0, Number(afterSequence) || 0);
  const seenEventIds = new Set<string>();
  let source: EventSource | null = null;
  let retryTimer: number | null = null;

  const connect = () => {
    if (closed) return;
    // Query param + EventSource's own Last-Event-ID both support replay from the last seen sequence.
    const url = `/api/v1/assistant/sessions/${encodeURIComponent(sessionId)}/events?last_event_id=${lastSeq}&max_seconds=120&close_on_terminal=${terminalStatuses ? 'false' : 'true'}`;
    source = new EventSource(url, { withCredentials: true });
    const eventTypes = [
      'agent_message_started', 'agent_delta', 'agent_message_final', 'agent_error', 'agent_cancelled',
      'tool_started', 'tool_completed', 'tool_failed', 'agent_progress', 'waiting_for_user',
      'research_plan_created', 'research_plan_decided', 'session_updated', 'turn_completed', 'stream_end',
    ];
    const handler = (e: MessageEvent) => {
      if (closed) return;
      try {
        const data = JSON.parse(e.data || '{}');
        const etype = data.event_type || (e as any)?.type;
        if (etype === 'stream_end') return;
        const seq = Number(data.sequence || 0);
        const eid = String(data.event_id || '');
        // Idempotent dedupe: skip events already delivered before a reconnect/resubscribe.
        if (seq > 0 && seq <= lastSeq) return;
        if (eid && seenEventIds.has(eid)) return;
        if (seq > lastSeq) lastSeq = seq;
        if (eid) seenEventIds.add(eid);
        onEvent(data);
      } catch { /* ignore malformed */ }
    };
    eventTypes.forEach((t) => source?.addEventListener(t, handler as any));
    source.onmessage = handler as any;
    source.onerror = () => {
      if (closed) return;
      source?.close();
      source = null;
      retryTimer = window.setTimeout(connect, 1500);
      onError?.(new Error('sse_reconnect'));
    };
  };
  connect();
  return {
    close() {
      closed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      source?.close();
      source = null;
    },
  };
}

export function downloadText(filename: string, text: string, mediaType = 'text/markdown;charset=utf-8') {
  const blob = new Blob([text], { type: mediaType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function resetAssistantAuth() {
  csrfToken = null;
  tokenValue = null;
  bootstrapPromise = null;
}
