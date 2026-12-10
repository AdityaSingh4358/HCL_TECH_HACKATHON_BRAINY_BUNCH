import { useCallback, useState } from 'react';
import { Activity, CircleCheck, Flag, FlaskConical, Inbox, Ticket } from 'lucide-react';
import { useSearchParams } from 'react-router';
import { Button, Loading, Notice, PageHeading } from '../../components/ui.jsx';
import { useResource } from '../../lib/useResource.js';
import { useAuth } from '../auth/AuthProvider.jsx';
import { DistributionChart, ResolutionChart } from './AnalyticsCharts.jsx';
import { formatCount, formatDuration, formatLatency, formatReduction, nextUtcDay } from './analyticsFormat.js';

const ticketMetrics = [
  ['totalTickets', 'Total tickets', Ticket, 'mint'], ['openTickets', 'Open tickets', Inbox, 'blue'],
  ['resolvedTickets', 'Resolved tickets', CircleCheck, 'mint'], ['escalatedTickets', 'Escalated tickets', Flag, 'amber'],
];

function AnalyticsFilters({ dataset, from, until, onApply, onReset }) {
  const [error, setError] = useState('');

  function apply(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const start = form.get('from');
    const end = form.get('until');
    if (start && end && start > end) {
      setError('Choose an end date on or after the start date.');
      return;
    }
    setError('');
    const source = form.get('dataset');
    onApply({ ...(source === 'demo' && { dataset: source }), ...(start && { from: start }), ...(end && { until: end }) });
  }

  return (
    <form className="surface analytics-filters" aria-label="Analytics filters" onSubmit={apply}>
      <div className="analytics-filter-grid">
        <div className="field"><label htmlFor="analytics-dataset">Data source</label>
          <select id="analytics-dataset" name="dataset" defaultValue={dataset}>
            <option value="measured">Measured tickets</option><option value="demo">Simulated demo</option>
          </select></div>
        <div className="field"><label htmlFor="analytics-from">Start date</label>
          <input type="date" id="analytics-from" name="from" defaultValue={from} /></div>
        <div className="field"><label htmlFor="analytics-until">End date</label>
          <input type="date" id="analytics-until" name="until" defaultValue={until} /></div>
        <div className="analytics-filter-actions"><Button type="submit">Apply</Button>
          {(from || until || dataset === 'demo' || error) && <Button variant="subtle" onClick={(event) => {
            event.currentTarget.form.reset();
            setError('');
            onReset();
          }}>Reset</Button>}
        </div>
      </div>
      {error && <Notice>{error}</Notice>}
    </form>
  );
}

export function AnalyticsReport({ summary, mttr }) {
  const { manual, aiAssisted, reductionPercentage } = mttr;
  const comparisonText = manual.sampleSize === 0 || aiAssisted.sampleSize === 0 ? 'Insufficient resolved tickets in one or both groups.'
    : manual.meanSeconds === 0 ? 'Reduction is unavailable with a zero manual baseline.'
      : reductionPercentage < 0 ? 'The AI-assisted mean was higher.' : 'Change relative to the manual baseline.';

  return (
    <div className="analytics-content">
      {(summary.isSimulated || mttr.isSimulated) && <div className="analytics-demo" role="status">
        <FlaskConical size={19} aria-hidden="true" /><div><strong>{summary.isSimulated ? summary.label : mttr.label}</strong>
          <p>Includes synthetic and mock-backed tickets.</p></div>
      </div>}
      <dl className="analytics-ticket-metrics" aria-label="Ticket counts">
        {ticketMetrics.map(([field, label, Icon, color]) => <div className="surface analytics-kpi" key={field}>
          <span className={`analytics-icon analytics-icon-${color}`}><Icon size={20} aria-hidden="true" /></span>
          <dt>{label}</dt><dd>{formatCount(summary[field])}</dd>
        </div>)}
      </dl>

      <section className="surface surface-body analytics-mttr" aria-labelledby="mttr-heading">
        <div className="chart-heading"><h2 id="mttr-heading">Mean time to resolve</h2><span>From ticket creation to resolution</span></div>
        <dl className="mttr-metrics">
          <div><dt>Manual MTTR</dt><dd>{formatDuration(manual.meanSeconds)}<small>{formatCount(manual.sampleSize)} resolved tickets</small></dd></div>
          <div><dt>AI-assisted MTTR</dt><dd>{formatDuration(aiAssisted.meanSeconds)}<small>{formatCount(aiAssisted.sampleSize)} resolved tickets</small></dd></div>
          <div><dt>MTTR reduction</dt><dd>{formatReduction(reductionPercentage)}<small>{comparisonText}</small></dd></div>
        </dl>
      </section>

      <div className="analytics-distributions">
        <DistributionChart id="category-distribution" title="Tickets by category" distribution={summary.categoryDistribution}
          field="category" missingLabel="Uncategorized" color="#19725b" sampleSize={summary.totalTickets} />
        <DistributionChart id="priority-distribution" title="Tickets by priority" distribution={summary.priorityDistribution}
          field="priority" missingLabel="Unassigned" color="#526fa6" sampleSize={summary.totalTickets} />
      </div>

      <div className="analytics-resolution-grid">
        <ResolutionChart manual={manual} aiAssisted={aiAssisted} />
        <div className="analytics-side-metrics">
          <section className="surface surface-body" aria-labelledby="feedback-stats-heading">
            <div className="chart-heading"><h2 id="feedback-stats-heading">Analyst feedback</h2><span>{formatCount(summary.feedback.sampleSize)} decisions</span></div>
            <dl className="feedback-statistics">
              {Object.entries({ useful: 'Useful', incorrect: 'Incorrect', unresolved: 'Unresolved' }).map(([field, label]) => (
                <div key={field}><dt>{label}</dt><dd>{formatCount(summary.feedback[field])}</dd></div>
              ))}
            </dl>
          </section>
          <section className="surface surface-body analytics-latency" aria-labelledby="latency-heading">
            <div className="chart-heading"><h2 id="latency-heading"><Activity size={17} aria-hidden="true" />AI request latency</h2>
              <span>{formatCount(summary.aiLatency.sampleSize)} measured requests</span></div>
            <strong>{formatLatency(summary.aiLatency.averageMs)}</strong>
            <p>{summary.aiLatency.sampleSize ? 'Average round-trip time for successful FastAPI analyses.' : 'No measured FastAPI requests in this period.'}</p>
          </section>
        </div>
      </div>
    </div>
  );
}

export default function AnalyticsDashboard() {
  const { request } = useAuth();
  const [params, setParams] = useSearchParams();
  const dataset = params.get('dataset') === 'demo' ? 'demo' : 'measured';
  const from = params.get('from') ?? '';
  const until = params.get('until') ?? '';
  const query = new URLSearchParams({ dataset });
  if (from) query.set('from', from);
  if (until) query.set('to', nextUtcDay(until));
  const queryString = query.toString();

  const load = useCallback(async (signal) => {
    const [summary, mttr] = await Promise.all([
      request(`/analytics/summary?${queryString}`, { signal }), request(`/analytics/mttr?${queryString}`, { signal }),
    ]);
    return { summary, mttr };
  }, [queryString, request]);
  const report = useResource(load);

  return (
    <>
      <PageHeading title="Analytics" description="Track ticket volume, analyst feedback, and resolution performance." />
      <AnalyticsFilters key={queryString} dataset={dataset} from={from} until={until}
        onApply={(selected) => setParams(selected)} onReset={() => setParams({})} />
      {report.status === 'loading' && <div className="surface analytics-content"><Loading>Loading analytics…</Loading></div>}
      {report.status === 'error' && <div className="analytics-content"><Notice title="Could not load analytics"
        action={<Button variant="secondary" onClick={report.retry}>Try again</Button>}>{report.error.message}</Notice></div>}
      {report.status === 'ready' && <AnalyticsReport {...report.data} />}
    </>
  );
}
