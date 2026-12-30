import { createContext, useContext, useMemo, type ReactNode } from 'react';
import { useAppState } from '../state/AppState';
import en from './en';
import zh from './zh';

type Dict = Record<string, any>;
const dicts: Record<'zh' | 'en', Dict> = { zh, en };

function lookup(dict: Dict, key: string): unknown {
  return key.split('.').reduce<unknown>((acc, part) => (acc && typeof acc === 'object' ? (acc as Dict)[part] : undefined), dict);
}

export function translate(lang: 'zh' | 'en', key: string, params?: Record<string, string | number>): string {
  const raw = lookup(dicts[lang], key) ?? lookup(dicts.zh, key) ?? key;
  let text = typeof raw === 'string' ? raw : key;
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      text = text.replace(new RegExp(`\\{${k}\\}`, 'g'), String(v));
    }
  }
  return text;
}

interface I18nCtx {
  lang: 'zh' | 'en';
  t: (key: string, params?: Record<string, string | number>) => string;
}
const Ctx = createContext<I18nCtx>({ lang: 'zh', t: (k) => k });

export function I18nProvider({ children }: { children: ReactNode }) {
  const { lang } = useAppState();
  const value = useMemo<I18nCtx>(() => ({ lang, t: (key, params) => translate(lang, key, params) }), [lang]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useI18n() {
  return useContext(Ctx);
}

export function useT() {
  return useI18n().t;
}
