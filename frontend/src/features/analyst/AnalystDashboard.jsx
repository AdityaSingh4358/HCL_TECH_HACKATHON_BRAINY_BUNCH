import { useCallback } from 'react';
import { ArrowLeft, ArrowRight, ChevronRight, Copy, Flag, Search, Ticket } from 'lucide-react';
import { Link, useLocation, useSearchParams } from 'react-router';
import { Button, Loading, Notice, PageHeading, StatusBadge } from '../../components/ui.jsx';
import { useResource } from '../../lib/useResource.js';
import { useAuth } from '../auth/AuthProvider.jsx';
import { formatConfidence, formatTicketTimestamp } from './analysisFormat.js';

const queuePath = '/analyst/tickets';
const filterNames = { application: 'Application', category: 'Category', priority: 'Priority', status: 'Ticket status',
  assignmentGroup: 'Assignment group', environment: 'Environment' };
const filterKeys = ['q', ...Object.keys(filterNames)];
const statuses = { open: 'Open', in_progress: 'In progress', resolved: 'Resolved' };

function QueueFilters({ filters, choices, onApply, onClear }) {
  return (
    <form className="analyst-filters" role="search" onSubmit={(event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      onApply(Object.fromEntries(filterKeys.map((key) => [key, form.get(key).trim()]).filter(([, value]) => value)));
    }}>
      <div className="analyst-search-row">
        <div className="search-field"><Search aria-hidden="true" size={18} />
          <input name="q" aria-label="Search tickets" placeholder="Search title, ID or description" maxLength={200} defaultValue={filters.get('q') ?? ''} />
        </div>
        <Button type="submit">Apply filters</Button>
        {filters.size > 0 && <Button variant="subtle" onClick={onClear}>Clear</Button>}
      </div>
      {choices.status === 'error' && <Notice title="Filter options unavailable"
        action={<Button variant="secondary" onClick={choices.retry}>Retry options</Button>}>
        You can still enter the filter values directly.
      </Notice>}
      <div className="analyst-filter-grid">
        {Object.entries(filterNames).map(([name, label]) => {
          const current = filters.get(name) ?? '';
          const values = name === 'status' ? Object.keys(statuses) : choices.data?.[name] ?? [];
          const options = current && !values.includes(current) ? [current, ...values] : values;
          return <div className="field" key={name}>
            <label htmlFor={`filter-${name}`}>{label}</label>
            {choices.status === 'error' && name !== 'status'
              ? <input id={`filter-${name}`} name={name} defaultValue={current} maxLength={100} />
              : <select id={`filter-${name}`} name={name} defaultValue={current}>
                <option value="">All</option>
                {options.map((value) => <option key={value} value={value}>{name === 'status' ? statuses[value] ?? value : value}</option>)}
              </select>}
          </div>;
        })}
      </div>
    </form>
  );
}

function QueueTable({ tickets, queueSearch, queueCursors }) {
  return (
    <div className="table-scroll" role="region" aria-label="Support ticket table" tabIndex={0}>
      <table className="tickets-table analyst-table">
        <thead><tr>{['Ticket ID', 'Title', 'Category', 'Priority', 'Confidence', 'Analysis status', 'Ticket status', 'Created']
          .map((column) => <th key={column} scope="col">{column}</th>)}</tr></thead>
        <tbody>{tickets.map((ticket) => {
          const escalated = ticket.analysisStatus === 'needs_review';
          return <tr key={ticket.id} className={escalated ? 'queue-escalated' : undefined}>
            <td className="queue-ticket-id">{ticket.id}</td>
            <td className="queue-ticket-name">
              <Link to={`${queuePath}/${encodeURIComponent(ticket.id)}`} state={{ queueSearch, queueCursors }}>
                {ticket.title}<ChevronRight size={15} aria-hidden="true" />
              </Link>
              {(escalated || ticket.potentialDuplicateCount > 0 || ticket.isSynthetic) && <div className="queue-flags">
                {escalated && <span className="queue-flag flag-escalated"><Flag size={12} aria-hidden="true" />Escalated</span>}
                {ticket.potentialDuplicateCount > 0 && <span className="queue-flag flag-duplicate"><Copy size={12} aria-hidden="true" />
                  {ticket.potentialDuplicateCount === 1 ? 'Potential duplicate' : `${ticket.potentialDuplicateCount} potential duplicates`}</span>}
                {ticket.isSynthetic && <span className="queue-flag flag-demo">Synthetic data</span>}
              </div>}
            </td>
            <td>{ticket.category ?? '—'}</td><td>{ticket.priority ?? '—'}</td>
            <td className="queue-confidence">{formatConfidence(ticket.confidence)}</td>
            <td><StatusBadge status={ticket.analysisStatus} /></td><td><StatusBadge status={ticket.status} /></td>
            <td><time dateTime={ticket.createdAt}>{formatTicketTimestamp(ticket.createdAt)}</time></td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  );
}

export default function AnalystDashboard() {
  const { request } = useAuth();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const filters = new URLSearchParams([...params].filter(([key]) => filterKeys.includes(key)));
  const cursor = params.get('cursor') ?? '';
  const queueCursors = cursor && Array.isArray(location.state?.queueCursors) ? location.state.queueCursors : [];
  const query = new URLSearchParams(filters);
  query.set('limit', '15');
  if (cursor) query.set('cursor', cursor);
  const queryString = query.toString();

  const load = useCallback((signal) => request(`/tickets?${queryString}`, { signal }), [queryString, request]);
  const loadChoices = useCallback(async (signal) => {
    const response = await request('/tickets?limit=1&includeFilterOptions=true', { signal });
    return response.filterOptions;
  }, [request]);
  const tickets = useResource(load);
  const choices = useResource(loadChoices);

  function page(next, trail) {
    const nextParams = new URLSearchParams(filters);
    if (next) nextParams.set('cursor', next);
    setParams(nextParams, { state: { queueCursors: trail } });
  }

  return (
    <>
      <PageHeading title="Ticket queue" description="Review incoming support requests and prioritize tickets that need attention." />
      <section className="surface" aria-label="Analyst ticket queue" aria-busy={tickets.status === 'loading'}>
        <QueueFilters key={filters.toString()} filters={filters} choices={choices}
          onApply={(selected) => setParams(selected)} onClear={() => setParams({})} />
        {tickets.status === 'loading' && <Loading>Loading ticket queue…</Loading>}
        {tickets.status === 'error' && <div className="surface-body"><Notice title="Could not load the queue"
          action={<Button variant="secondary" onClick={tickets.retry}>Try again</Button>}>{tickets.error.message}</Notice></div>}
        {tickets.status === 'ready' && <>
          {tickets.data.items.length ? <QueueTable tickets={tickets.data.items} queueSearch={location.search}
            queueCursors={queueCursors} /> : <div className="empty-state">
            <span className="empty-icon"><Ticket aria-hidden="true" size={25} /></span>
            <h2>{filters.size ? 'No tickets match these filters' : 'No tickets in this queue'}</h2>
            <p>{filters.size ? 'Change or clear the filters to see more results.' : 'Incoming tickets you can access will appear here.'}</p>
          </div>}
          {(tickets.data.items.length > 0 || cursor) && <div className="table-footer">
            <span>{tickets.data.items.length} {tickets.data.items.length === 1 ? 'ticket' : 'tickets'} on this page</span>
            <div>
              {cursor && <Button variant="secondary" onClick={() => page(queueCursors.at(-1), queueCursors.slice(0, -1))}>
                <ArrowLeft size={16} aria-hidden="true" />{queueCursors.length ? 'Previous page' : 'First page'}</Button>}
              {tickets.data.nextCursor && <Button variant="secondary" onClick={() => page(tickets.data.nextCursor, [...queueCursors, cursor])}>
                Next page<ArrowRight size={16} aria-hidden="true" /></Button>}
            </div>
          </div>}
        </>}
      </section>
    </>
  );
}
