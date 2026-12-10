import { ticketScope, ticketScopeBindings } from './repository.js';

const inPeriod = (column) => `(@from IS NULL OR ${column} >= @from) AND (@to IS NULL OR ${column} < @to)`;
const scopedTickets = `WITH scoped_tickets AS (
  SELECT t.id, t.created_at, t.status, t.category, t.priority
  FROM tickets t WHERE ${ticketScope}
    AND (t.is_synthetic = 1 OR EXISTS (
      SELECT 1 FROM ai_analyses mock WHERE mock.ticket_id = t.id AND mock.source = 'mock'
    )) = @demo
)`;

export function summarizeMttr(rows) {
  function cohort(mode) {
    const row = rows.find((item) => item.mode === mode);
    return { sampleSize: row?.sampleSize ?? 0, meanSeconds: Number.isFinite(row?.meanMs) ? row.meanMs / 1000 : null };
  }

  const manual = cohort('manual');
  const aiAssisted = cohort('ai_assisted');
  const reductionPercentage = manual.meanSeconds > 0 && aiAssisted.meanSeconds !== null
    ? (manual.meanSeconds - aiAssisted.meanSeconds) / manual.meanSeconds * 100 : null;
  return { manual, aiAssisted, reductionPercentage };
}

export function createAnalytics(database) {
  const resolutions = database.prepare(`${scopedTickets}, durations AS (
    SELECT r.mode,
      round(unixepoch(r.resolved_at, 'subsec') * 1000) - round(unixepoch(t.created_at, 'subsec') * 1000) AS duration_ms
    FROM scoped_tickets t JOIN resolution_records r ON r.ticket_id = t.id
    WHERE t.status = 'resolved' AND ${inPeriod('r.resolved_at')}
  )
  SELECT mode, count(*) AS sampleSize, avg(duration_ms) AS meanMs
  FROM durations WHERE duration_ms >= 0 GROUP BY mode`);

  const totals = database.prepare(`${scopedTickets}
    SELECT count(*) AS totalTickets,
      count(*) FILTER (WHERE status IN ('open', 'in_progress')) AS openTickets,
      count(*) FILTER (WHERE status = 'resolved') AS resolvedTickets,
      count(*) FILTER (WHERE EXISTS (
        SELECT 1 FROM audit_logs event WHERE event.ticket_id = t.id AND event.action IN ('ai_escalation', 'analysis_failed')
      ) OR EXISTS (
        SELECT 1 FROM ai_analyses a WHERE a.ticket_id = t.id AND a.status = 'needs_review'
      )) AS escalatedTickets
    FROM scoped_tickets t WHERE ${inPeriod('t.created_at')}`);

  const distribution = (field) => database.prepare(`${scopedTickets}
    SELECT nullif(trim(t.${field}), '') AS ${field}, count(*) AS count
    FROM scoped_tickets t WHERE ${inPeriod('t.created_at')}
    GROUP BY nullif(trim(t.${field}), '') ORDER BY count DESC, ${field} ASC`);
  const categories = distribution('category');
  const priorities = distribution('priority');

  const feedback = database.prepare(`${scopedTickets}
    SELECT count(*) AS sampleSize,
      count(*) FILTER (WHERE f.decision = 'useful') AS useful,
      count(*) FILTER (WHERE f.decision = 'incorrect') AS incorrect,
      count(*) FILTER (WHERE f.decision = 'unresolved') AS unresolved
    FROM scoped_tickets t JOIN analyst_feedback f ON f.ticket_id = t.id WHERE ${inPeriod('f.created_at')}`);

  const latency = database.prepare(`${scopedTickets}
    SELECT count(a.latency_ms) AS sampleSize, avg(a.latency_ms) AS averageMs
    FROM scoped_tickets t JOIN ai_analyses a ON a.ticket_id = t.id
    WHERE a.source = 'fastapi' AND a.latency_ms >= 0 AND ${inPeriod('a.created_at')}`);

  function reportContext(user, { dataset = 'measured', from = null, to = null } = {}) {
    const isSimulated = dataset === 'demo';
    return {
      metadata: { dataset, isSimulated, label: isSimulated ? 'Simulated demonstration data' : 'Measured ticket data',
        period: { from, to } },
      bindings: { ...ticketScopeBindings(user), demo: Number(isSimulated), from, to },
    };
  }

  return {
    mttr(user, filters) {
      const { metadata, bindings } = reportContext(user, filters);
      return { ...metadata, ...summarizeMttr(resolutions.all(bindings)) };
    },
    summary: database.transaction((user, filters) => {
      const { metadata, bindings } = reportContext(user, filters);
      return {
        ...metadata,
        ...totals.get(bindings),
        categoryDistribution: categories.all(bindings),
        priorityDistribution: priorities.all(bindings),
        feedback: feedback.get(bindings),
        aiLatency: latency.get(bindings),
        mttr: summarizeMttr(resolutions.all(bindings)),
      };
    }),
  };
}
