import { randomUUID } from 'node:crypto';
import { analysisRequestSchema, analysisResponseSchema } from '../ai/schemas.js';

const utcNow = () => new Date().toISOString();

export class TicketConflictError extends Error {}

const ticketScope = `((@employeeId IS NOT NULL AND t.created_by = @employeeId)
  OR (@employeeId IS NULL AND (t.assignment_group IS NULL OR t.assignment_group = @analystGroup)))`;

function ticketScopeBindings(user) {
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
      priority, intent, is_synthetic, created_at)
    VALUES (@id, @createdBy, @title, @description, @symptoms, @metadata,
      @affectedService, @application, @environment, @assignmentGroup, @category, @subcategory,
      @priority, @intent, @isSynthetic, @createdAt)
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
  const selectVisibleTickets = database.prepare(`
    SELECT t.id, t.title, t.status, t.category, t.priority, t.application, t.environment,
      t.assignment_group, t.created_at, t.recommended_at, r.resolved_at
    FROM tickets t LEFT JOIN resolution_records r ON r.ticket_id = t.id
    WHERE ${ticketScope}
      AND (@q IS NULL OR instr(lower(t.title), lower(@q)) > 0 OR instr(lower(t.description), lower(@q)) > 0)
      AND (@status IS NULL OR t.status = @status)
      AND (@application IS NULL OR t.application = @application)
      AND (@environment IS NULL OR t.environment = @environment)
      AND (@category IS NULL OR t.category = @category)
      AND (@assignmentGroup IS NULL OR t.assignment_group = @assignmentGroup)
      AND (@from IS NULL OR t.created_at >= @from)
      AND (@to IS NULL OR t.created_at < @to)
      AND (@cursorTime IS NULL OR (t.created_at, t.id) < (@cursorTime, @cursorId))
    ORDER BY t.created_at DESC, t.id DESC LIMIT @limit
  `);
  const insertAnalysis = database.prepare(`
    INSERT INTO ai_analyses (id, ticket_id, requested_by, source, fixture_label, status,
      confidence, classification_confidence, request_json, response_json, created_at, recommended_at)
    VALUES (@id, @ticketId, @requestedBy, @source, @fixture, @status,
      @confidence, @classificationConfidence, @request, @response, @createdAt, @recommendedAt)
  `);
  const selectAnalysis = database.prepare('SELECT * FROM ai_analyses WHERE id = ?');
  const latestAnalysisTime = database.prepare(`
    SELECT created_at FROM ai_analyses WHERE ticket_id = ? ORDER BY created_at DESC, id DESC LIMIT 1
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
    INSERT INTO analyst_feedback (id, analysis_id, analyst_id, target_type, target_id, decision, comment, created_at)
    VALUES (@id, @analysisId, @analystId, @targetType, @targetId, @decision, @comment, @createdAt)
  `);
  const selectFeedback = database.prepare('SELECT * FROM analyst_feedback WHERE analysis_id = ? ORDER BY created_at, id');
  const insertAudit = database.prepare(`
    INSERT INTO audit_logs (ticket_id, analysis_id, actor_id, action, details_json, created_at)
    VALUES (@ticketId, @analysisId, @actorId, @action, @details, @createdAt)
  `);
  const selectAudit = database.prepare('SELECT * FROM audit_logs WHERE ticket_id = ? ORDER BY created_at DESC, id DESC');
  const insertResolution = database.prepare(`
    INSERT INTO resolution_records (id, ticket_id, analysis_id, resolved_by, mode, summary, resolved_at)
    VALUES (@id, @ticketId, @analysisId, @resolvedBy, @mode, @summary, @resolvedAt)
  `);
  const selectResolution = database.prepare('SELECT * FROM resolution_records WHERE ticket_id = ?');
  const setStatus = database.prepare('UPDATE tickets SET status = ? WHERE id = ?');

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

  function getAnalysis(id) {
    const row = selectAnalysis.get(id);
    if (!row) return undefined;
    const { request_json, response_json, ...analysis } = row;
    return { ...analysis, request: JSON.parse(request_json), response: JSON.parse(response_json) };
  }

  const createTicket = database.transaction(({
    id = randomUUID(), createdBy, title, description, symptoms = [], metadata = {},
    affectedService = null, application = null, environment = null, assignmentGroup = null,
    category = null, subcategory = null, priority = null, intent = null, isSynthetic = false, createdAt = utcNow(),
  }) => {
    insertTicket.run({ id, createdBy, title, description, symptoms: JSON.stringify(symptoms),
      metadata: JSON.stringify(metadata), affectedService, application, environment, assignmentGroup,
      category, subcategory, priority, intent, isSynthetic: Number(isSynthetic), createdAt });
    audit({ ticketId: id, actorId: createdBy, action: 'ticket_created', createdAt });
    return id;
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
    id = randomUUID(), ticketId, requestedBy, request, envelope, createdAt = utcNow(),
  }) => {
    requireOpenTicket(ticketId, createdAt);
    const validatedRequest = analysisRequestSchema.parse(request);
    if (validatedRequest.ticketId !== ticketId) throw new Error('Analysis request belongs to a different ticket.');
    const response = analysisResponseSchema.parse(envelope.result);
    const { classification, confidence, matches, status } = response;
    const recommendedAt = status === 'recommendation_ready' ? createdAt : null;

    insertAnalysis.run({ id, ticketId, requestedBy, source: envelope.source, fixture: envelope.fixture ?? null,
      status, confidence, classificationConfidence: classification?.confidence ?? null, createdAt, recommendedAt,
      request: JSON.stringify(validatedRequest), response: JSON.stringify(response) });
    matches.forEach((match, index) => insertMatch.run({ ...match, analysisId: id, rank: index + 1 }));
    updateTicketAnalysis.run({ ticketId, recommendedAt, category: classification?.category ?? null,
      subcategory: classification?.subcategory ?? null, priority: classification?.priority ?? null,
      intent: classification?.intent ?? null });
    audit({ ticketId, analysisId: id, actorId: requestedBy, action: 'analysis_saved', createdAt,
      details: { status, source: envelope.source, fixture: envelope.fixture ?? null } });
    return id;
  });

  const recordFeedback = database.transaction(({
    id = randomUUID(), ticketId, analysisId, analystId, targetType, targetId, decision, comment = null, createdAt = utcNow(),
  }) => {
    requireCanonicalUtc(createdAt);
    const analysis = getAnalysis(analysisId);
    if (!analysis || analysis.ticket_id !== ticketId) throw new Error('Analysis does not belong to this ticket.');
    if (createdAt < analysis.created_at) throw new Error('Feedback timestamp precedes the analysis.');
    const targetExists = (targetType === 'match' && analysis.response.matches.some((match) => match.ticketId === targetId)) ||
      (targetType === 'recommendation' && analysis.response.recommendations.some((item) => item.id === targetId));
    if (!targetExists) throw new Error('Feedback target does not belong to this analysis.');

    insertFeedback.run({ id, analysisId, analystId, targetType, targetId, decision, comment, createdAt });
    audit({ ticketId, analysisId, actorId: analystId, action: 'feedback_recorded', createdAt,
      details: { feedbackId: id, targetType, targetId, decision, comment } });
    return id;
  });

  const recordResolution = database.transaction(({
    id = randomUUID(), ticketId, resolvedBy, summary, mode = 'manual', analysisId = null, resolvedAt = utcNow(),
  }) => {
    requireOpenTicket(ticketId, resolvedAt);
    if (mode === 'ai_assisted') {
      const analysis = selectAnalysis.get(analysisId);
      if (!analysis || analysis.ticket_id !== ticketId || analysis.status !== 'recommendation_ready') {
        throw new Error('AI-assisted resolution requires a ready recommendation for this ticket.');
      }
    }

    insertResolution.run({ id, ticketId, analysisId, resolvedBy, mode, summary, resolvedAt });
    setStatus.run('resolved', ticketId);
    audit({ ticketId, analysisId, actorId: resolvedBy, action: 'ticket_resolved', createdAt: resolvedAt,
      details: { resolutionId: id, mode, summary } });
    return id;
  });

  return {
    createUser({ id = randomUUID(), email, displayName, passwordHash = null, isActive = true, createdAt = utcNow(),
      role = 'employee', assignmentGroup = null }) {
      insertUser.run({ id, email, displayName, passwordHash, isActive: Number(isActive), createdAt, role, assignmentGroup });
      return id;
    },
    createTicket: createTicket.immediate,
    getTicket,
    getVisibleTicket(user, id) {
      return decodeTicket(selectVisibleTicket.get({ id, ...ticketScopeBindings(user) }));
    },
    listVisibleTickets(user, { q = null, status = null, application = null, environment = null, category = null,
      assignmentGroup = null, from = null, to = null, cursor = null, limit }) {
      const [cursorTime, cursorId] = cursor ?? [null, null];
      return selectVisibleTickets.all({ ...ticketScopeBindings(user), q, status, application, environment,
        category, assignmentGroup, from, to, cursorTime, cursorId, limit });
    },
    updateTicketStatus: updateTicketStatus.immediate,
    saveAnalysis: saveAnalysis.immediate,
    getAnalysis,
    listHistoricalReferences: (analysisId) => selectMatches.all(analysisId),
    recordFeedback: recordFeedback.immediate,
    listFeedback: (analysisId) => selectFeedback.all(analysisId),
    recordResolution: recordResolution.immediate,
    getResolution: (ticketId) => selectResolution.get(ticketId),
    listAudit(ticketId) {
      return selectAudit.all(ticketId).map(({ details_json, ...row }) => ({ ...row, details: JSON.parse(details_json) }));
    },
  };
}
