import { Activity, Database } from 'lucide-react';
import { Button, Loading, Notice, PageHeading } from '../../components/ui.jsx';
import { requestApi } from '../../lib/api.js';
import { useResource } from '../../lib/useResource.js';

const loadReadiness = (signal) => requestApi('/health/ready', { signal });

export default function SystemStatus() {
  const health = useResource(loadReadiness);
  return (
    <>
      <PageHeading title="Service status" description="Check the application API and database connection.">
        <Button variant="secondary" onClick={health.retry} disabled={health.status === 'loading'}>Refresh status</Button>
      </PageHeading>
      <section className="surface surface-body" aria-label="Application services">
        {health.status === 'loading' && <Loading>Checking service readiness…</Loading>}
        {health.status === 'error' && <Notice title="Service check failed">{health.error.message}</Notice>}
        {health.status === 'ready' && (
          <div className="service-list">
            <div><Activity size={21} aria-hidden="true" /><h2>Express API</h2><span>{health.data.status === 'ready' ? 'Ready' : 'Unavailable'}</span></div>
            <div><Database size={21} aria-hidden="true" /><h2>SQLite database</h2><span>{health.data.checks?.sqlite === 'ok' ? 'Ready' : 'Unavailable'}</span></div>
          </div>
        )}
      </section>
    </>
  );
}
