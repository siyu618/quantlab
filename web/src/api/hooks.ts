import { keepPreviousData, useQuery, type UseQueryOptions } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useAppState } from '../state/AppState';
import { apiGet, type QueryParams } from './client';

function normalizeParams(params?: QueryParams): Record<string, string> {
  const out: Record<string, string> = {};
  if (!params) return out;
  for (const k of Object.keys(params).sort()) {
    const v = params[k];
    if (v !== null && v !== undefined && v !== '') out[k] = String(v);
  }
  return out;
}

export function useApiQuery<T = any>(
  key: string,
  path: string,
  params?: QueryParams,
  options?: Omit<UseQueryOptions<T, Error>, 'queryKey' | 'queryFn'> & { keepPrevious?: boolean },
) {
  const { mode, replayWindow } = useAppState();
  const norm = normalizeParams(params);
  const queryKey = ['api', mode, mode === 'HISTORICAL_REPLAY' ? replayWindow : '', key, norm];
  return useQuery<T, Error>({
    queryKey,
    queryFn: ({ signal }) => apiGet<T>(path, params, { signal, modeOverride: { mode, replayWindow } }),
    staleTime: options?.staleTime ?? 15000,
    retry: options?.retry ?? 1,
    placeholderData: options?.keepPrevious ? keepPreviousData : undefined,
    ...options,
  });
}

export function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(t);
  }, [value, delay]);
  return debounced;
}

export function useMetaContext() {
  return useApiQuery<any>('meta-context', '/meta/context', undefined, { staleTime: 30000 });
}
