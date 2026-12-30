import { Activity } from 'lucide-react';
import HealthView from '../components/HealthView';
import { PageBody, PageHeader } from '../components/PageHeader';
import { useT } from '../i18n';

export default function HealthPage() {
  const t = useT();
  return (
    <PageBody>
      <PageHeader title={<span className="flex items-center gap-2"><Activity size={18} /> {t('health.title')}</span>} subtitle={t('health.subtitle')} meta={<span>{t('common.readOnly')} · {t('common.nullHint')}</span>} />
      <HealthView />
    </PageBody>
  );
}
