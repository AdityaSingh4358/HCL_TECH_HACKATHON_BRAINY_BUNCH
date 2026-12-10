import { useCallback, useState } from 'react';
import { ArrowLeft, ArrowRight, ChevronRight, CircleCheck, Plus, Search, Ticket } from 'lucide-react';
import { Link, useLocation, useParams, useSearchParams } from 'react-router';
import { Button, Loading, Notice, PageHeading, StatusBadge } from '../../components/ui.jsx';
import { ticketHome } from '../../components/WorkspaceLayout.jsx';
import { useResource } from '../../lib/useResource.js';
import AnalysisPanel from '../analyst/AnalysisPanel.jsx';
import AuditTimeline from '../analyst/AuditTimeline.jsx';
import { formatTicketTimestamp } from '../analyst/analysisFormat.js';
import ResolutionActions from '../analyst/ResolutionActions.jsx';
import { useAuth } from '../auth/AuthProvider.jsx';

const dates = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });
const showDate = (date) => Number.isFinite(Date.parse(date)) ? dates.format(new Date(date)) : '—';

function NewTicketLink() {
  return <Link to="/employee/tickets/new" className="button button-primary"><Plus aria-hidden="true" size={18} />New ticket</Link>;
}

export function TicketListPage() {
  const { request, user } = useAuth();
  const [params, setParams] = useSearchParams();
  const query = params.get('q') ?? '';
  const cursor = params.get('cursor') ?? '';
  const title = 'My tickets';
  const load = useCallback((signal) => {
    const filters = new URLSearchParams({ limit: '15' });
    if (query) filters.set('q', query);
    if (cursor) filters.set('cursor', cursor);
    return request(`/tickets?${filters}`, { signal });
  }, [request, cursor, query]);
  const tickets = useResource(load);

  function search(event) {
    event.preventDefault();
    const term = new FormData(event.currentTarget).get('q').trim();
    setParams(term ? { q: term } : {});
  }

  function page(next) {
    setParams({ ...(query && { q: query }), ...(next && { cursor: next }) });
  }

  return (
    <>
      <PageHeading title={title} description="View your service requests and follow their progress.">
        <NewTicketLink />
      </PageHeading>
      <section className="surface" aria-label={title} aria-busy={tickets.status === 'loading'}>
        <div className="table-toolbar">
          <form className="ticket-search" onSubmit={search} role="search">
            <div className="search-field"><Search aria-hidden="true" size={18} />
              <input name="q" key={query} aria-label="Search tickets" placeholder="Search tickets" defaultValue={query} maxLength={200} />
            </div>
            <Button variant="secondary" type="submit">Search</Button>
          </form>
          {query && <Button variant="subtle" onClick={() => setParams({})}>Clear search</Button>}
        </div>
        {tickets.status === 'loading' && <Loading>Loading tickets…</Loading>}
        {tickets.status === 'error' && <div className="surface-body"><Notice title="Could not load tickets"
          action={<Button variant="secondary" onClick={tickets.retry}>Try again</Button>}>{tickets.error.message}</Notice></div>}
        {tickets.status === 'ready' && (tickets.data.items.length ? (
          <>
            <div className="table-scroll">
              <table className="tickets-table">
                <thead><tr><th scope="col">Ticket</th><th scope="col">Status</th>
                  <th scope="col" className="priority-column">Priority</th><th scope="col" className="date-column">Created</th>
                  <th scope="col"><span className="sr-only">Details</span></th></tr></thead>
                <tbody>{tickets.data.items.map((ticket) => (
                  <tr key={ticket.id}>
                    <td><Link className="ticket-title" to={`${ticketHome(user.role)}/${encodeURIComponent(ticket.id)}`}>
                      <span className="ticket-icon"><Ticket aria-hidden="true" size={18} /></span>
                      <span><strong>{ticket.title}</strong><small>{ticket.category ?? 'Uncategorized'}</small>
                        <small className="ticket-mobile-date">{showDate(ticket.createdAt)}</small></span>
                    </Link></td>
                    <td><StatusBadge status={ticket.status} /></td>
                    <td className="priority-column">{ticket.priority ?? '—'}</td>
                    <td className="date-column">{showDate(ticket.createdAt)}</td>
                    <td><ChevronRight className="row-chevron" aria-hidden="true" size={17} /></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <div className="table-footer"><span>{tickets.data.items.length} {tickets.data.items.length === 1 ? 'ticket' : 'tickets'} on this page</span>
              <div>
                {cursor && <Button variant="secondary" onClick={() => page('')}><ArrowLeft size={16} />First page</Button>}
                {tickets.data.nextCursor && <Button variant="secondary" onClick={() => page(tickets.data.nextCursor)}>Next page<ArrowRight size={16} /></Button>}
              </div>
            </div>
          </>
        ) : (
          <div className="empty-state"><span className="empty-icon"><Ticket aria-hidden="true" size={25} /></span>
            <h2>{query ? 'No tickets match your search' : 'No tickets yet'}</h2>
            <p>{query ? 'Try another keyword or clear your search.' : 'Tickets you can access will appear here.'}</p>
            {cursor && <Button variant="secondary" onClick={() => page('')}>Return to first page</Button>}
          </div>
        ))}
      </section>
    </>
  );
}

export function TicketDetailPage() {
  const { ticketId } = useParams();
  return <TicketDetailContent key={ticketId} ticketId={ticketId} />;
}

function TicketDetailContent({ ticketId }) {
  const { state } = useLocation();
  const { request, user } = useAuth();
  const isAnalyst = user.role === 'analyst';
  const load = useCallback((signal) => request(`/tickets/${encodeURIComponent(ticketId)}`, { signal }), [request, ticketId]);
  const resource = useResource(load);
  const [changes, setChanges] = useState(null);
  const [auditRevision, setAuditRevision] = useState(0);
  const ticket = resource.data && { ...resource.data, ...changes };

  function refreshAudit() {
    setAuditRevision((value) => value + 1);
  }

  function updateTicket(update) {
    setChanges((current) => ({ ...current, ...update }));
    refreshAudit();
  }

  return (
    <>
      <Link className="back-link" to={{ pathname: ticketHome(user.role), search: isAnalyst ? state?.queueSearch : undefined }}
        state={isAnalyst ? { queueCursors: state?.queueCursors } : undefined}>
        <ArrowLeft size={16} aria-hidden="true" />{isAnalyst ? 'Back to ticket queue' : 'Back to tickets'}
      </Link>
      {state?.submittedTicketId === ticketId && <div className="ticket-success" role="status">
        <CircleCheck size={19} aria-hidden="true" /><p>Ticket submitted successfully.</p>
      </div>}
      {resource.status === 'loading' && <div className="surface"><Loading>Loading ticket…</Loading></div>}
      {resource.status === 'error' && <Notice title="Could not load the ticket"
        action={resource.error.status !== 404 && <Button variant="secondary" onClick={resource.retry}>Try again</Button>}>
        {resource.error.message}
      </Notice>}
      {ticket && <>
        <PageHeading title={ticket.title} description={`Created ${isAnalyst
          ? formatTicketTimestamp(ticket.createdAt) : showDate(ticket.createdAt)}`}>
          <StatusBadge status={ticket.status} />
        </PageHeading>
        <div className="detail-grid">
          <section className="surface surface-body">
            <h2>{isAnalyst ? 'Original ticket description' : 'Description'}</h2><p className="ticket-description">{ticket.description}</p>
            {ticket.symptoms?.length > 0 && <><h2 className="ticket-detail-heading">Symptoms</h2>
              <ul className="ticket-symptoms">{ticket.symptoms.map((symptom, index) => <li key={index}>{symptom}</li>)}</ul></>}
            {ticket.businessImpact && <><h2 className="ticket-detail-heading">Business impact</h2>
              <p className="ticket-description">{ticket.businessImpact}</p></>}
            {ticket.resolution && <><h2 className="ticket-detail-heading">Resolution</h2>
              <p className="ticket-resolution-date">Resolved {isAnalyst ? formatTicketTimestamp(ticket.resolvedAt) : showDate(ticket.resolvedAt)}</p>
              <p className="ticket-description">{ticket.resolution.summary}</p></>}
          </section>
          <section className="surface surface-body">
            <h2>Ticket details</h2>
            <dl className="ticket-details">
              {Object.entries({ ...(isAnalyst ? { 'Ticket ID': ticket.id, 'Submitted by': ticket.createdBy }
                : { Category: ticket.category, Priority: ticket.priority }), Application: ticket.application,
                Environment: ticket.environment,
                'Affected service': ticket.affectedService, 'Assignment group': ticket.assignmentGroup })
                .map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>)}
              {!isAnalyst && <div><dt>Analysis</dt><dd><StatusBadge status={ticket.analysisStatus} />
                {ticket.analysis?.source === 'mock' && <small className="demo-label">Synthetic test fixture</small>}</dd></div>}
            </dl>
          </section>
        </div>
        {isAnalyst && <>
          <AnalysisPanel key={ticket.analysis?.analysisId} ticket={ticket} onFeedbackSaved={refreshAudit} />
          <div className="analyst-ticket-actions">
            <ResolutionActions ticket={ticket} onUpdate={updateTicket} />
            <AuditTimeline key={auditRevision} ticketId={ticket.id} />
          </div>
        </>}
      </>}
    </>
  );
}
