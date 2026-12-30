import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { translate } from './index';
import en from './en';
import zh from './zh';

function keys(obj: any, prefix = ''): string[] {
  return Object.entries(obj).flatMap(([k, v]) => {
    const key = prefix ? `${prefix}.${k}` : k;
    return v && typeof v === 'object' ? keys(v, key) : [key];
  });
}

describe('i18n', () => {
  it('zh and en dictionaries have identical key sets', () => {
    expect(keys(en).sort()).toEqual(keys(zh).sort());
  });
  it('resolves both languages and falls back to zh', () => {
    expect(translate('zh', 'nav.overview')).toBe('总览');
    expect(translate('en', 'nav.overview')).toBe('Overview');
    expect(translate('en', 'palette.resultCount', { n: 3 })).toBe('3 results');
  });
  it('returns key when missing', () => {
    expect(translate('en', 'does.not.exist')).toBe('does.not.exist');
  });
  it('every statically referenced t()/translate() key exists in both dictionaries', () => {
    const allKeys = new Set(keys(en));
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        const p = join(dir, name);
        if (statSync(p).isDirectory()) walk(p);
        else if (/\.(ts|tsx)$/.test(name) && !name.endsWith('.test.ts') && !name.endsWith('.test.tsx') && !p.includes('/i18n/')) files.push(p);
      }
    };
    walk(join(process.cwd(), 'src'));
    const missing: { file: string; key: string }[] = [];
    const lit = /\bt\(\s*'([^']+)'/g;
    for (const f of files) {
      const text = readFileSync(f, 'utf8');
      let m: RegExpExecArray | null;
      while ((m = lit.exec(text))) {
        const key = m[1];
        if (!key.includes('.') && key.length < 3) continue;
        if (!allKeys.has(key)) missing.push({ file: f.replace(process.cwd() + '/', ''), key });
      }
    }
    expect(missing).toEqual([]);
  });
  it('no dead i18n dead-branch marker remains in pages', () => {
    const dead = "in {} ?";
    const files = readdirSync(join(process.cwd(), 'src/pages'), { recursive: true } as any) as string[];
    const hits = files.filter((f) => String(f).endsWith('.tsx')).filter((f) => readFileSync(join(process.cwd(), 'src/pages', String(f)), 'utf8').includes(dead));
    expect(hits).toEqual([]);
  });
});
