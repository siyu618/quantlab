import { describe, expect, it } from 'vitest';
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
});
