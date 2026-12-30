import type { DataMode } from '../state/AppState';

export class ApiError extends Error {
  status: number;
  code: string;
  detail: unknown;
  constructor(status: number, code: string, message: string, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

let currentMode: DataMode = 'FORWARD_PAPER';
let currentReplayWindow = '60d';

export function configureMode(mode: DataMode, replayWindow: string) {
  currentMode = mode;
  currentReplayWindow = replayWindow;
}

export function getMode() {
  return currentMode;
}

export type QueryParams = Record<string, string | number | boolean | null | undefined>;

export function buildUrl(path: string, params?: QueryParams): string {
  const search = new URLSearchParams();
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v === null || v === undefined || v === '') continue;
      search.set(k, String(v));
    }
  }
  const qs = search.toString();
  return `/api/v1${path}${qs ? `?${qs}` : ''}`;
}

function modeHeaders(override?: Partial<{ mode: DataMode; replayWindow: string }>): Record<string, string> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const mode = override?.mode ?? currentMode;
  headers['X-QuantLab-Mode'] = mode;
  if (mode === 'HISTORICAL_REPLAY') {
    headers['X-QuantLab-Replay-Window'] = override?.replayWindow ?? currentReplayWindow;
  }
  return headers;
}

export interface ApiFetchOptions {
  signal?: AbortSignal;
  modeOverride?: Partial<{ mode: DataMode; replayWindow: string }>;
  timeoutMs?: number;
}

export async function apiGet<T = any>(path: string, params?: QueryParams, options?: ApiFetchOptions): Promise<T> {
  const url = buildUrl(path, params);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options?.timeoutMs ?? 30000);
  if (options?.signal) {
    if (options.signal.aborted) controller.abort();
    else options.signal.addEventListener('abort', () => controller.abort(), { once: true });
  }
  let res: Response;
  try {
    res = await fetch(url, { method: 'GET', headers: modeHeaders(options?.modeOverride), signal: controller.signal });
  } catch (e: any) {
    clearTimeout(timer);
    if (e?.name === 'AbortError') throw new ApiError(0, 'timeout', 'Request timeout');
    throw new ApiError(0, 'network_error', 'Network request failed');
  }
  clearTimeout(timer);
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const err = data?.error;
    throw new ApiError(res.status, err?.code || `http_${res.status}`, err?.message || `HTTP ${res.status}`, err?.detail);
  }
  return data as T;
}

export async function apiDownload(path: string, params?: QueryParams, options?: ApiFetchOptions): Promise<Response> {
  const url = buildUrl(path, params);
  const res = await fetch(url, { method: 'GET', headers: modeHeaders(options?.modeOverride) });
  if (!res.ok) {
    let data: any = null;
    try { data = await res.json(); } catch { data = null; }
    throw new ApiError(res.status, data?.error?.code || `http_${res.status}`, data?.error?.message || `HTTP ${res.status}`);
  }
  return res;
}
