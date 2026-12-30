import { Check, ExternalLink, Keyboard, Monitor, Moon, Palette, ShieldCheck, Sun } from 'lucide-react';
import { useMetaContext } from '../api/hooks';
import { PageBody, PageHeader } from '../components/PageHeader';
import { Badge, InfoNote, KeyValue, Panel } from '../components/ui';
import { useI18n, useT } from '../i18n';
import { MODE_DESC_KEYS } from './modeText';
import { useAppState, type ColorConvention, type Lang, type ThemePref } from '../state/AppState';

export default function SettingsPage() {
  const t = useT();
  const { lang } = useI18n();
  const { theme, setTheme, lang: curLang, setLang, colorConvention, setColorConvention } = useAppState();
  const { data: ctx } = useMetaContext();
  const themes: { value: ThemePref; label: string; icon: any }[] = [
    { value: 'light', label: t('common.light'), icon: Sun },
    { value: 'dark', label: t('common.dark'), icon: Moon },
    { value: 'system', label: t('common.system'), icon: Monitor },
  ];
  const langs: { value: Lang; label: string; sub: string }[] = [
    { value: 'zh', label: '中文', sub: t('settings.defaultLang') },
    { value: 'en', label: 'English', sub: t('settings.completeEnglish') },
  ];
  const convs: { value: ColorConvention; label: string; desc: string; upColor: string; downColor: string }[] = [
    { value: 'red_up', label: t('settings.redUp'), desc: t('settings.redUpDesc'), upColor: 'text-[#b91c1c] dark:text-[#f87171]', downColor: 'text-[#15803d] dark:text-[#34d399]' },
    { value: 'green_up', label: t('settings.greenUp'), desc: t('settings.greenUpDesc'), upColor: 'text-[#15803d] dark:text-[#34d399]', downColor: 'text-[#b91c1c] dark:text-[#f87171]' },
  ];
  return (
    <PageBody className="max-w-[1100px]">
      <PageHeader title={t('settings.title')} subtitle={t('settings.subtitle')} />
      <div className="space-y-3.5">
        <Panel title={<><Palette size={14} /> {t('settings.appearance')}</>}>
          <div className="space-y-4">
            <div>
              <div className="section-label mb-1.5">{t('settings.theme')}</div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                {themes.map((th) => (
                  <button key={th.value} type="button" onClick={() => setTheme(th.value)} className={`flex items-center gap-2.5 rounded-md border px-3 py-2.5 text-left ${theme === th.value ? 'border-brand bg-brandweak' : 'border-border hover:bg-surface2'}`}>
                    <th.icon size={16} className={theme === th.value ? 'text-brand' : 'text-muted'} />
                    <div className="flex-1"><div className="text-[12.5px] font-medium">{th.label}</div><div className="text-[10.5px] text-muted mono">{th.value}</div></div>
                    {theme === th.value && <Check size={14} className="text-brand" />}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <div className="section-label mb-1.5">{t('settings.language')}</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {langs.map((l) => (
                  <button key={l.value} type="button" onClick={() => setLang(l.value)} className={`flex items-center gap-2.5 rounded-md border px-3 py-2.5 text-left ${curLang === l.value ? 'border-brand bg-brandweak' : 'border-border hover:bg-surface2'}`}>
                    <div className="flex-1"><div className="text-[12.5px] font-medium">{l.label}</div><div className="text-[10.5px] text-muted">{l.sub}</div></div>
                    {curLang === l.value && <Check size={14} className="text-brand" />}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <div className="section-label mb-1.5">{t('settings.colorConvention')}</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {convs.map((c) => (
                  <button key={c.value} type="button" onClick={() => setColorConvention(c.value)} className={`rounded-md border px-3 py-2.5 text-left ${colorConvention === c.value ? 'border-brand bg-brandweak' : 'border-border hover:bg-surface2'}`}>
                    <div className="flex items-center gap-2"><span className="text-[12.5px] font-medium flex-1">{c.label}</span>{colorConvention === c.value && <Check size={14} className="text-brand" />}</div>
                    <div className="text-[11px] text-muted mt-0.5">{c.desc}</div>
                    <div className="flex items-center gap-3 mt-1.5 text-[12px] mono">
                      <span data-testid={`convention-preview-up-${c.value}`} className={c.upColor}>▲ +12.35%</span>
                      <span data-testid={`convention-preview-down-${c.value}`} className={c.downColor}>▼ -4.82%</span>
                      <span className="text-muted">— N/A</span>
                    </div>
                  </button>
                ))}
              </div>
              <InfoNote className="mt-2">{t('settings.riskIndependent')}</InfoNote>
            </div>
          </div>
        </Panel>
        <Panel title={<><ShieldCheck size={14} /> {t('settings.dataPrefs')}</>}>
          <div className="space-y-3">
            <InfoNote tone="blue">{t('settings.readOnlyNote')}</InfoNote>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <KeyValue label={t('settings.modeDefault')} mono>{ctx?.default_mode || 'FORWARD_PAPER'}</KeyValue>
              <KeyValue label={t('common.dataVersion')} mono>{ctx?.data_version || '—'}</KeyValue>
              <KeyValue label={t('common.latestTradingDay')} mono>{ctx?.latest_trading_day || '—'}</KeyValue>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
              {(['FORWARD_PAPER', 'HISTORICAL_REPLAY', 'DEMO'] as const).map((m) => (
                <div key={m} className="border border-border rounded-md p-2.5">
                  <div className="flex items-center gap-2"><Badge variant={m === 'FORWARD_PAPER' ? 'blue' : m === 'HISTORICAL_REPLAY' ? 'warn' : 'neutral'} className="mono">{m}</Badge></div>
                  <div className="text-[11.5px] text-muted mt-1 leading-4">{t(MODE_DESC_KEYS[m])}</div>
                </div>
              ))}
            </div>
            <div className="text-[11.5px] text-muted">{t('settings.modeNote')} {t('settings.storageNote')}</div>
          </div>
        </Panel>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <Panel title={<><Keyboard size={14} /> {t('settings.keyboard')}</>}>
            <div className="space-y-1.5 text-[12px]">
              <div className="flex items-center justify-between"><span>{t('settings.kbdSearch')}</span><kbd className="mono border border-border rounded px-1.5 py-0.5 bg-surface2">⌘ / Ctrl + K</kbd></div>
              <div className="flex items-center justify-between"><span>{t('settings.kbdEsc')}</span><kbd className="mono border border-border rounded px-1.5 py-0.5 bg-surface2">Esc</kbd></div>
            </div>
          </Panel>
          <Panel title={t('settings.about')}>
            <div className="grid grid-cols-2 gap-2.5">
              <KeyValue label={t('settings.version')} mono>{ctx?.server_version || '0.1.0'}</KeyValue>
              <KeyValue label={t('settings.apiDocs')}><a className="link inline-flex items-center gap-1" href="/api/docs" target="_blank" rel="noopener noreferrer">/api/docs <ExternalLink size={11} /></a></KeyValue>
              <KeyValue label={t('settings.density')} className="col-span-2">{t('settings.densityNote')}</KeyValue>
              <KeyValue label={t('settings.artifactVersion')} mono className="col-span-2">{ctx?.artifact_version || '—'}</KeyValue>
            </div>
          </Panel>
        </div>
      </div>
    </PageBody>
  );
}
