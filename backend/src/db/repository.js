import { randomUUID } from 'node:crypto';
import { potentialDuplicateThreshold } from '../ai/duplicate-policy.js';
import { analysisRequestSchema, analysisResponseSchema } from '../ai/schemas.js';

const utcNow = () => new Date().toISOString();

export class TicketConflictError extends Error {}
export class SubmissionConflictError extends Error {}
export class FeedbackAnalysisError extends Error {}
export class FeedbackTargetError extends Error {}
export class ResolutionAnalysisError extends Error {}

export const ticketScope = `((@employeeId IS NOT NULL AND t.created_by = @employeeId)
  OR (@employeeId IS NULL AND (t.assignment_group IS NULL OR t.assignment_group = @analystGroup)))`;

const ticketSortValues = new Map([
  ['createdAt', 't.created_at'],
  ['title', 'lower(t.title)'],
  ['priority', "lower(COALESCE(t.priority, ''))"],
  ['status', 't.status'],
]);
const ticketSortDirections = new Map([
  ['asc', { order: 'ASC', after: '>' }],
  ['desc', { order: 'DESC', after: '<' }],
]);

export function ticketScopeBindings(user) {
  if (user.role === 'employee') return { employeeId: user.id, analystGroup: null };
  if (user.role === 'analyst') return { employeeId: null, analystGroup: user.assignment_group };
  throw new Error('Unknown ticket access role.');
}

function decodeTicket(row) {
  if (!row) return undefined;
  const { symptoms_json, metadata_json, ...ticket } = row;
  return { ...ticket, symptoms: JSON.parse(symptoms_json), metadata: JSON.parse(metadata_json) };
}

function requireCanonicalUtc(value) {
  if (typeof value !== 'string' || !Number.isFinite(Date.parse(value)) || new Date(value).toISOString() !== value) {
    throw new Error('Expected a UTC timestamp such as 2026-01-01T09:00:00.000Z.');
  }
}

export function createRepository(database) {
  const insertUser = database.prepare(`
    INSERT INTO users (id, email, display_name, password_hash, is_active, created_at, role, assignment_group)
    VALUES (@id, @email, @displayName, @passwordHash, @isActive, @createdAt, @role, @assignmentGroup)
  `);
  const insertTicket = database.prepare(`
    INSERT INTO tickets (id, created_by, title, description, symptoms_json, metadata_json,
      affected_service, application, environment, assignment_group, category, subcategory,
      priority, intent, is_synthetic, created_at, submission_key, submission_fingerprint, trace_id)
    VALUES (@id, @createdBy, @title, @description, @symptoms, @metadata,
      @affectedService, @application, @environment, @assignmentGroup, @category, @subcategory,
      @priority, @intent, @isSynthetic, @createdAt, @submissionKey, @submissionFingerprint, @traceId)
  `);
  const selectSubmission = database.prepare(`
    SELECT id, submission_fingerprint FROM tickets WHERE created_by = ? AND submission_key = ?
  `);
  const selectTicket = database.prepare(`
    SELECT t.*, r.resolved_at, r.mode AS resolution_mode
    FROM tickets t LEFT JOIN resolution_records r ON r.ticket_id = t.id WHERE t.id = ?
  `);
  const selectVisibleTicket = database.prepare(`
    SELECT t.*, r.resolved_at, r.mode AS resolution_mode, r.summary AS resolution_summary
    FROM tickets t LEFT JOIN resolution_records r ON r.ticket_id = t.id
    WHERE t.id = @id AND ${ticketScope}
  `);
  const ticketSearchStatements = new Map();

  function ticketSearchStatement(sortBy, sortOrder) {
    const key = `${sortBy}:${sortOrder}`;
    if (ticketSearchStatements.has(key)) return ticketSearchStatements.get(key);
    const sortValue = ticketSortValues.get(sortBy);
    const direction = ticketSortDirections.get(sortOrder);
    if (!sortValue || !direction) throw new Error('Unsupported ticket search ordering.');

    const sortMissing = sortBy === 'priority' ? 't.priority IS NULL' : '0';
    const statement = database.prepare(`
      WITH visible_tickets AS (
        SELECT t.id, t.title, t.status, t.category, t.subcategory, t.priority, t.application, t.environment,
          t.assignment_group, t.affected_service, t.created_at, t.recommended_at, r.resolved_at, t.is_synthetic,
          t.analysis_attempt_id, t.analysis_lease_until, t.analysis_error_code,
          a.status AS latest_analysis_status,
          CASE WHEN @includeAnalystInsights THEN a.confidence END AS analysis_confidence,
          CASE WHEN @includeAnalystInsights THEN a.fixture_label END AS analysis_fixture,
          CASE WHEN @includeAnalystInsights THEN (
            SELECT count(*) FROM historical_ticket_references h
            WHERE h.analysis_id = a.id AND h.similarity >= @duplicateThreshold
          ) END AS potential_duplicate_count,
          ${sortValue} AS sort_value, (${sortMissing}) AS sort_missing
        FROM tickets t LEFT JOIN resolution_records r ON r.ticket_id = t.id
        LEFT JOIN ai_analyses a ON a.id = (
          SELECT latest.id FROM ai_analyses latest WHERE latest.ticket_id = t.id ORDER BY latest.version DESC LIMIT 1
        )
        WHERE ${ticketScope}
          AND (@q IS NULL OR instr(lower(t.id), lower(@q)) > 0 OR instr(lower(t.title), lower(@q)) > 0
            OR instr(lower(t.description), lower(@q)) > 0)
          AND (@status IS NULL OR t.status = @status)
          AND (@application IS NULL OR t.application = @application)
          AND (@environment IS NULL OR t.environment = @environment)
          AND (@category IS NULL OR t.category = @category)
          AND (@subcategory IS NULL OR t.subcategory = @subcategory)
          AND (@priority IS NULL OR t.priority = @priority)
          AND (@assignmentGroup IS NULL OR t.assignment_group = @assignmentGroup)
          AND (@affectedService IS NULL OR t.affected_service = @affectedService)
          AND (@from IS NULL OR t.created_at >= @from)
          AND (@to IS NULL OR t.created_at < @to)
      )
      SELECT * FROM visible_tickets
      WHERE @cursorId IS NULL OR sort_missing > @cursorMissing OR (
        sort_missing = @cursorMissing AND (sort_value, id) ${direction.after} (@cursorValue, @cursorId)
      )
      ORDER BY sort_missing ASC, sort_value ${direction.order}, id ${direction.order} LIMIT @limit
    `);
    ticketSearchStatements.set(key, statement);
    return statement;
  }

  const selectFilterValues = database.prepare(`
    WITH scoped_tickets AS (
      SELECT t.application, t.category, t.priority, t.assignment_group, t.environment
      FROM tickets t WHERE ${ticketScope}
    )
    SELECT DISTINCT field, value FROM (
      SELECT 'application' AS field, application AS value FROM scoped_tickets
      UNION ALL SELECT 'category', category FROM scoped_tickets
      UNION ALL SELECT 'priority', priority FROM scoped_tickets
      UNION ALL SELECT 'assignmentGroup', assignment_group FROM scoped_tickets
      UNION ALL SELECT 'environment', environment FROM scoped_tickets
    ) WHERE trim(value) <> '' ORDER BY value COLLATE NOCASE, value
  `);
  const insertAnalysis = database.prepare(`
    INSERT INTO ai_analyses (id, ticket_id, requested_by, source, fixture_label, status,
      confidence, classification_confidence, request_json, response_json, created_at, recommended_at, version, latency_ms)
    VALUES (@id, @ticketId, @requestedBy, @source, @fixture, @status,
      @confidence, @classificationConfidence, @request, @response, @createdAt, @recommendedAt, @version, @latencyMs)
  `);
  const selectAnalysis = database.prepare('SELECT * FROM ai_analyses WHERE id = ?');
  const selectLatestAnalysis = database.prepare(`
    SELECT * FROM ai_analyses WHERE ticket_id = ? ORDER BY version DESC LIMIT 1
  `);
  const latestAnalysisTime = database.prepare(`
    SELECT created_at, version FROM ai_analyses WHERE ticket_id = ? ORDER BY version DESC LIMIT 1
  `);
  const insertMatch = database.prepare(`
    INSERT INTO historical_ticket_references (analysis_id, rank, historical_ticket_id, title, similarity, reason)
    VALUES (@analysisId, @rank, @ticketId, @title, @similarity, @reason)
  `);
  const selectMatches = database.prepare('SELECT * FROM historical_ticket_references WHERE analysis_id = ? ORDER BY rank');
  const updateTicketAnalysis = database.prepare(`
    UPDATE tickets SET recommended_at = COALESCE(recommended_at, @recommendedAt),
      category = CASE WHEN @category IS NULL THEN category ELSE @category END,
      subcategory = CASE WHEN @category IS NULL THEN subcategory ELSE @subcategory END,
      priority = COALESCE(@priority, priority),
      intent = CASE WHEN @category IS NULL THEN intent ELSE @intent END
    WHERE id = @ticketId
  `);
  const insertFeedback = database.prepare(`
    INSERT INTO analyst_feedback (id, ticket_id, analysis_id, analysis_version, analyst_id, target_type, target_id, decision, comment, created_at)
    VALUES (@id, @ticketId, @analysisId, @analysisVersion, @analystId, @targetType, @targetId, @decision, @comment, @createdAt)
  `);
  const selectFeedbackById = database.prepare('SELECT * FROM analyst_feedback WHERE id = ?');
  const selectFeedback = database.prepare('SELECT * FROM analyst_feedback WHERE analysis_id = ? ORDER BY created_at, id');
  const insertAudit = database.prepare(`
    INSERT INTO audit_logs (ticket_id, trace_id, analysis_id, actor_id, action, details_json, created_at)
    VALUES (@ticketId, (SELECT trace_id FROM tickets WHERE id = @ticketId), @analysisId, @actorId, @action, @details, @createdAt)
  `);
  const selectAudit = database.prepare(`
    SELECT l.*, a.version AS analysis_version FROM audit_logs l
    LEFT JOIN ai_analyses a ON a.id = l.analysis_id
    WHERE l.ticket_id = @ticketId
      AND (@cursorTime IS NULL OR (l.created_at, l.id) < (@cursorTime, @cursorId))
    ORDER BY l.created_at DESC, l.id DESC LIMIT @limit
  `);
  const insertResolution = database.prepare(`
    INSERT INTO resolution_records (id, ticket_id, analysis_id, resolved_by, mode, summary, resolved_at)
    VALUES (@id, @ticketId, @analysisId, @resolvedBy, @mode, @summary, @resolvedAt)
  `);
  const selectResolution = database.prepare('SELECT * FROM resolution_records WHERE ticket_id = ?');
  const setStatus = database.prepare('UPDATE tickets SET status = ? WHERE id = ?');
  const claimTicketAnalysis = database.prepare(`
    UPDATE tickets SET analysis_attempt_id = @attemptId, analysis_lease_until = @leaseUntil, analysis_error_code = NULL
    WHERE id = @ticketId
  `);
  const releaseTicketAnalysis = database.prepare(`
    UPDATE tickets SET analysis_attempt_id = NULL, analysis_lease_until = NULL, analysis_error_code = @errorCode
    WHERE id = @ticketId AND analysis_attempt_id = @attemptId
  `);
  const cancelTicketAnalysis = database.prepare(`
    UPDATE tickets SET analysis_attempt_id = NULL, analysis_lease_until = NULL
    WHERE id = ?
  `);

  function audit({ ticketId, analysisId = null, actorId, action, details = {}, createdAt }) {
    insertAudit.run({ ticketId, analysisId, actorId, action, details: JSON.stringify(details), createdAt });
  }

  function requireOpenTicket(ticketId, timestamp) {
    requireCanonicalUtc(timestamp);
    const ticket = selectTicket.get(ticketId);
    if (!ticket) throw new Error('Ticket does not exist.');
    if (ticket.status === 'resolved') throw new TicketConflictError('Ticket is already resolved.');
    const earliest = latestAnalysisTime.get(ticketId)?.created_at ?? ticket.created_at;
    if (timestamp < earliest) {
      throw new Error('Timestamp precedes the ticket or its latest analysis.');
    }
    return ticket;
  }

  function getTicket(id) {
    return decodeTicket(selectTicket.get(id));
  }

  function decodeAnalysis(row) {
    if (!row) return undefined;
    const { request_json, response_json, ...analysis } = row;
    return { ...analysis, request: JSON.parse(request_json), response: JSON.parse(response_json) };
  }

  function getAnalysis(id) {
    return decodeAnalysis(selectAnalysis.get(id));
  }

  function getVisibleTicket(user, id) {
    return decodeTicket(selectVisibleTicket.get({ id, ...ticketScopeBindings(user) }));
  }

  const createTicket = database.transaction(({
    id = randomUUID(), createdBy, title, description, symptoms = [], metadata = {},
    affectedService = null, application = null, environment = null, assignmentGroup = null,
    category = null, subcategory = null, priority = null, intent = null, isSynthetic = false, createdAt = utcNow(),
    submissionKey = null, submissionFingerprint = null,
  }) => {
    insertTicket.run({ id, createdBy, title, description, symptoms: JSON.stringify(symptoms),
      metadata: JSON.stringify(metadata), affectedService, application, environment, assignmentGroup,
      category, subcategory, priority, intent, isSynthetic: Number(isSynthetic), createdAt,
      submissionKey, submissionFingerprint, traceId: randomUUID() });
    audit({ ticketId: id, actorId: createdBy, action: 'ticket_created', createdAt });
    return id;
  });

  const submitTicket = database.transaction((input) => {
    if (input.submissionKey) {
      const previous = selectSubmission.get(input.createdBy, input.submissionKey);
      if (previous) {
        if (previous.submission_fingerprint !== input.submissionFingerprint) {
          throw new SubmissionConflictError('That idempotency key was used with different ticket data.');
        }
        return { id: previous.id, created: false };
      }
    }
    return { id: createTicket(input), created: true };
  });

  const updateTicketStatus = database.transaction(({ ticketId, actorId, status, createdAt = utcNow() }) => {
    const ticket = requireOpenTicket(ticketId, createdAt);
    if (status !== 'open' && status !== 'in_progress') throw new Error('Use a resolution record to resolve a ticket.');
    if (ticket.status === status) return false;
    setStatus.run(status, ticketId);
    audit({ ticketId, actorId, action: 'status_changed', createdAt, details: { from: ticket.status, to: status } });
    return true;
  });

  const saveAnalysis = database.transaction(({
    id = randomUUID(), ticketId, requestedBy, request, envelope, createdAt = utcNow(), latencyMs = null,
  }) => {
    requireOpenTicket(ticketId, createdAt);
    const validatedRequest = analysisRequestSchema.parse(request);
    if (validatedRequest.ticketId !== ticketId) throw new Error('Analysis request belongs to a different ticket.');
    const response = analysisResponseSchema.parse(envelope.result);
    const { classification, confidence, matches, status } = response;
    const recommendedAt = status === 'recommendation_ready' ? createdAt : null;
    const version = (latestAnalysisTime.get(ticketId)?.version ?? 0) + 1;

    insertAnalysis.run({ id, ticketId, requestedBy, source: envelope.source, fixture: envelope.fixture ?? null,
      status, confidence, classificationConfidence: classification?.confidence ?? null, createdAt, recommendedAt, version,
      latencyMs: envelope.source === 'fastapi' ? latencyMs : null,
      request: JSON.stringify(validatedRequest), response: JSON.stringify(response) });
    matches.forEach((match, index) => insertMatch.run({ ...match, analysisId: id, rank: index + 1 }));
    updateTicketAnalysis.run({ ticketId, recommendedAt, category: classification?.category ?? null,
      subcategory: classification?.subcategory ?? null, priority: classification?.priority ?? null,
      intent: classification?.intent ?? null });
    const auditContext = { ticketId, analysisId: id, actorId: requestedBy, createdAt };
    audit({ ...auditContext, action: 'ai_classification', details: { classified: classification !== null } });
    audit({ ...auditContext, action: 'ai_evidence_retrieved', details: {
      matchCount: matches.length,
      evidenceCount: response.recommendations.reduce((count, item) => count + item.evidence.length, 0),
    } });
    audit({ ...auditContext, action: 'ai_recommendations', details: { recommendationCount: response.recommendations.length } });
    audit({ ...auditContext, action: 'ai_confidence', details: {
      confidence, classificationConfidence: classification?.confidence ?? null,
    } });
    if (response.review) audit({ ...auditContext, action: 'ai_escalation', details: { reviewAction: response.review.action } });
    audit({ ...auditContext, action: 'analysis_saved', details: { status, source: envelope.source, fixture: envelope.fixture ?? null } });
    return id;
  });

  const beginTicketAnalysis = database.transaction(({ ticketId, user, leaseMs }) => {
    const ticket = getVisibleTicket(user, ticketId);
    if (!ticket) return { status: 'not_found' };
    const existing = decodeAnalysis(selectLatestAnalysis.get(ticketId));
    if (existing) return { status: 'existing', analysis: existing };
    if (ticket.status === 'resolved') throw new TicketConflictError('Ticket is already resolved.');

    const now = new Date();
    if (ticket.analysis_lease_until && ticket.analysis_lease_until > now.toISOString()) return { status: 'in_progress' };
    const attemptId = randomUUID();
    const leaseUntil = new Date(now.getTime() + leaseMs).toISOString();
    claimTicketAnalysis.run({ ticketId, attemptId, leaseUntil });
    return { status: 'claimed', attemptId, ticket };
  });

  const completeTicketAnalysis = database.transaction(({ ticketId, attemptId, requestedBy, request, envelope, latencyMs }) => {
    const { changes } = releaseTicketAnalysis.run({ ticketId, attemptId, errorCode: null });
    if (!changes) return undefined;
    return getAnalysis(saveAnalysis({ ticketId, requestedBy, request, envelope, latencyMs }));
  });

  const failTicketAnalysis = database.transaction(({ ticketId, attemptId, requestedBy, errorCode }) => {
    const { changes } = releaseTicketAnalysis.run({ ticketId, attemptId, errorCode });
    if (!changes) return false;
    const auditContext = { ticketId, actorId: requestedBy, createdAt: utcNow() };
    audit({ ...auditContext, action: 'ai_escalation', details: { reviewAction: 'human_review', errorCode } });
    audit({ ...auditContext, action: 'analysis_failed', details: { errorCode } });
    return true;
  });

  const recordFeedback = database.transaction(({
    id = randomUUID(), ticketId, analysisId, analystId, targetType, targetId, decision, comment = null, createdAt = utcNow(),
  }) => {
    requireCanonicalUtc(createdAt);
    const analysis = getAnalysis(analysisId);
    if (!analysis || analysis.ticket_id !== ticketId) throw new FeedbackAnalysisError('Analysis does not belong to this ticket.');
    if (createdAt < analysis.created_at) throw new Error('Feedback timestamp precedes the analysis.');
    const targetExists = (targetType === 'match' && analysis.response.matches.some((match) => match.ticketId === targetId)) ||
      (targetType === 'recommendation' && analysis.response.recommendations.some((item) => item.id === targetId));
    if (!targetExists) throw new FeedbackTargetError('Feedback target does not belong to this analysis.');

    insertFeedback.run({ id, ticketId, analysisId, analysisVersion: analysis.version,
      analystId, targetType, targetId, decision, comment, createdAt });
    audit({ ticketId, analysisId, actorId: analystId, action: 'feedback_recorded', createdAt,
      details: { feedbackId: id, targetType, decision } });
    return id;
  });

  const recordResolution = database.transaction(({
    id = randomUUID(), ticketId, resolvedBy, summary, mode = 'manual', analysisId = null, resolvedAt = utcNow(),
  }) => {
    requireOpenTicket(ticketId, resolvedAt);
    if (mode === 'ai_assisted') {
      const analysis = selectAnalysis.get(analysisId);
      if (!analysis || analysis.ticket_id !== ticketId || analysis.status !== 'recommendation_ready') {
        throw new ResolutionAnalysisError('AI-assisted resolution requires a ready recommendation for this ticket.');
      }
    }

    insertResolution.run({ id, ticketId, analysisId, resolvedBy, mode, summary, resolvedAt });
    setStatus.run('resolved', ticketId);
    cancelTicketAnalysis.run(ticketId);
    audit({ ticketId, analysisId, actorId: resolvedBy, action: 'ticket_resolved', createdAt: resolvedAt,
      details: { resolutionId: id, mode } });
    return id;
  });

  return {
    createUser({ id = randomUUID(), email, displayName, passwordHash = null, isActive = true, createdAt = utcNow(),
      role = 'employee', assignmentGroup = null }) {
      insertUser.run({ id, email, displayName, passwordHash, isActive: Number(isActive), createdAt, role, assignmentGroup });
      return id;
    },
    createTicket: createTicket.immediate,
    submitTicket: submitTicket.immediate,
    getTicket,
    getVisibleTicket,
    listVisibleTickets(user, { q = null, status = null, application = null, environment = null,
      category = null, subcategory = null, priority = null, assignmentGroup = null, affectedService = null,
      from = null, to = null, cursor = null, limit, sortBy = 'createdAt', sortOrder = 'desc' }) {
      return ticketSearchStatement(sortBy, sortOrder).all({
        ...ticketScopeBindings(user), q, status, application, environment, category, subcategory, priority,
        assignmentGroup, affectedService, from, to, limit,
        includeAnalystInsights: Number(user.role === 'analyst'), duplicateThreshold: potentialDuplicateThreshold,
        cursorValue: cursor?.value ?? null, cursorId: cursor?.id ?? null, cursorMissing: cursor?.missing ?? 0,
      });
    },
    listTicketFilterOptions(user) {
      const values = { application: [], category: [], priority: [], assignmentGroup: [], environment: [] };
      for (const { field, value } of selectFilterValues.all(ticketScopeBindings(user))) values[field].push(value);
      return values;
    },
    updateTicketStatus: updateTicketStatus.immediate,
    saveAnalysis: saveAnalysis.immediate,
    getAnalysis,
    getLatestAnalysis: (id) => decodeAnalysis(selectLatestAnalysis.get(id)),
    beginTicketAnalysis: beginTicketAnalysis.immediate,
    completeTicketAnalysis: completeTicketAnalysis.immediate,
    failTicketAnalysis: failTicketAnalysis.immediate,
    listHistoricalReferences: (analysisId) => selectMatches.all(analysisId),
    recordFeedback: recordFeedback.immediate,
    getFeedback: (id) => selectFeedbackById.get(id),
    listFeedback: (analysisId) => selectFeedback.all(analysisId),
    recordResolution: recordResolution.immediate,
    getResolution: (ticketId) => selectResolution.get(ticketId),
    listAudit(ticketId, { cursor = null, limit = -1 } = {}) {
      const [cursorTime, cursorId] = cursor ?? [null, null];
      return selectAudit.all({ ticketId, cursorTime, cursorId, limit })
        .map(({ details_json, ...row }) => ({ ...row, details: JSON.parse(details_json) }));
    },
  };
}
