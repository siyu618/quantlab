import { useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';

export function useUrlParam(key: string, defaultValue = ''): [string, (v: string) => void] {
  const [sp, setSp] = useSearchParams();
  const value = sp.get(key) ?? defaultValue;
  const set = useCallback((v: string) => {
    const next = new URLSearchParams(sp);
    if (v === '' || v === defaultValue) next.delete(key); else next.set(key, v);
    setSp(next, { replace: true });
  }, [key, defaultValue, sp, setSp]);
  return [value, set];
}

export function useUrlParams(keys: string[]) {
  const [sp, setSp] = useSearchParams();
  const values: Record<string, string> = {};
  keys.forEach((k) => { values[k] = sp.get(k) ?? ''; });
  const update = useCallback((patch: Record<string, string | null>) => {
    const next = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === '') next.delete(k); else next.set(k, v);
    }
    setSp(next, { replace: true });
  }, [sp, setSp]);
  return [values, update] as const;
}
