import { useCallback, useState } from 'react';
import { ArrowLeft, ArrowRight, History } from 'lucide-react';
import { Button, Loading, Notice } from '../../components/ui.jsx';
import { useResource } from '../../lib/useResource.js';
import { useAuth } from '../auth/AuthProvider.jsx';
import { feedbackLabels, formatConfidence, formatTicketTimestamp, reviewActions } from './analysisFormat.js';

const eventLabels = {
  ticket_created: 'Ticket submitted', status_changed: 'Ticket status changed', ai_classification: 'Classification evaluated',
  ai_evidence_retrieved: 'Historical cases and evidence retrieved', ai_recommendations: 'Resolution paths evaluated',
  ai_confidence: 'Confidence recorded', ai_escalation: 'Flagged for human review', analysis_saved: 'Analysis saved',
  analysis_failed: 'Analysis could not finish', feedback_recorded: 'Analyst feedback recorded', ticket_resolved: 'Ticket resolved',
};
const statusLabels = { open: 'Open', in_progress: 'In progress', resolved: 'Resolved' };

function eventDescription({ action, details }) {
  switch (action) {
    case 'status_changed': return `${statusLabels[details.from]} → ${statusLabels[details.to]}`;
    case 'ai_classification': return details.classified ? 'Classification saved.' : 'Classification unavailable.';
    case 'ai_evidence_retrieved': return `${details.matchCount} matches · ${details.evidenceCount} evidence items`;
    case 'ai_recommendations': return `${details.recommendationCount} resolution paths`;
    case 'ai_confidence': return `Overall analysis ${formatConfidence(details.confidence)} · Classification ${formatConfidence(details.classificationConfidence)}`;
    case 'ai_escalation': return [reviewActions[details.reviewAction], details.errorCode].filter(Boolean).join(' · ');
    case 'analysis_saved': return details.fixture ? 'Synthetic test fixture' : '';
    case 'analysis_failed': return details.errorCode;
    case 'feedback_recorded': return `${feedbackLabels[details.decision]} · ${details.targetType === 'match' ? 'Historical match' : 'Recommendation'}`;
    case 'ticket_resolved': return details.mode === 'ai_assisted' ? 'AI-assisted resolution' : 'Manual resolution';
    default: return '';
  }
}

export default function AuditTimeline({ ticketId }) {
  const { request } = useAuth();
  const [pages, setPages] = useState([null]);
  const cursor = pages.at(-1);
  const load = useCallback((signal) => {
    const params = new URLSearchParams({ limit: '15' });
    if (cursor) params.set('cursor', cursor);
    return request(`/tickets/${encodeURIComponent(ticketId)}/audit?${params}`, { signal });
  }, [cursor, request, ticketId]);
  const audit = useResource(load);

  return (
    <section className="surface surface-body audit-timeline" aria-labelledby="audit-heading" aria-busy={audit.status === 'loading'}>
      <div className="analysis-header"><h2 id="audit-heading"><History size={18} aria-hidden="true" />Audit timeline</h2>
        <Button variant="secondary" disabled={audit.status === 'loading'} onClick={audit.retry}>Refresh</Button></div>
      {audit.status === 'loading' && <Loading>Loading the audit timeline…</Loading>}
      {audit.status === 'error' && <Notice title="Could not load the audit timeline">{audit.error.message}</Notice>}
      {audit.status === 'ready' && <>
        {audit.data.traceId && <p className="audit-trace">Trace ID <code>{audit.data.traceId}</code></p>}
        {audit.data.items.length === 0 ? <p className="analysis-note">No audit events on this page.</p> : (
          <ol className="audit-events">{audit.data.items.map((item) => {
            const description = eventDescription(item);
            return <li key={item.id}>
              <div className="audit-event-header"><h3>{eventLabels[item.action] ?? 'Ticket event'}</h3>
                <time dateTime={item.createdAt}>{formatTicketTimestamp(item.createdAt)}</time></div>
              {description && <p>{description}</p>}
              <div className="audit-actor">Actor <code>{item.actorId}</code>
                {item.analysisVersion && <span>Analysis v{item.analysisVersion}</span>}</div>
            </li>;
          })}</ol>
        )}
        {(pages.length > 1 || audit.data.nextCursor) && <div className="audit-navigation">
          {pages.length > 1 && <Button variant="secondary" onClick={() => setPages(pages.slice(0, -1))}>
            <ArrowLeft size={15} aria-hidden="true" />Newer events</Button>}
          {audit.data.nextCursor && <Button variant="secondary" onClick={() => setPages([...pages, audit.data.nextCursor])}>
            Older events<ArrowRight size={15} aria-hidden="true" /></Button>}
        </div>}
      </>}
    </section>
  );
}
