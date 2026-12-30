import { useNavigate } from 'react-router-dom';
import { PageBody } from '../components/PageHeader';
import { Button, EmptyState, Panel } from '../components/ui';
import { useT } from '../i18n';

export default function NotFoundPage() {
  const t = useT();
  const navigate = useNavigate();
  return (
    <PageBody>
      <Panel><EmptyState title={t('errors.notFound')} hint={window.location.pathname} action={<Button onClick={() => navigate('/')}>{t('nav.overview')}</Button>} /></Panel>
    </PageBody>
  );
}
