import { createHash } from 'node:crypto';
import { Router } from 'express';
import { z } from 'zod';
import { requireRole } from '../auth/middleware.js';
import { isDateRangeOrdered, utcDateBoundary } from '../http/date-range.js';
import { HttpError } from '../http/errors.js';
import { decodeCursor, encodeCursor, pageCursor, pageSize } from '../http/pagination.js';
import { createTicketReviewRouter } from './ticket-review.js';

const shortText = z.string().trim().min(1).max(100);
const ticketId = z.string().min(1).max(128);
const sortField = z.enum(['createdAt', 'title', 'priority', 'status']);
const sortDirection = z.enum(['asc', 'desc']);
const activeStatus = z.enum(['open', 'in_progress']);
const createTicketSchema = z.strictObject({
  title: z.string().trim().min(1).max(200),
  description: z.string().trim().min(1).max(8000),
  symptoms: z.array(z.string().trim().min(1).max(200)).max(20).optional(),
  affectedService: shortText.optional(),
  application: shortText.optional(),
  environment: shortText.optional(),
  businessImpact: z.string().trim().min(1).max(2000).optional(),
  assignmentGroup: shortText.optional(),
});
const listQuery = z.strictObject({
  q: z.string().trim().min(1).max(200).optional(),
  status: z.enum(['open', 'in_progress', 'resolved']).optional(),
  application: shortText.optional(),
  environment: shortText.optional(),
  category: shortText.optional(),
  subcategory: shortText.optional(),
  priority: shortText.optional(),
  assignmentGroup: shortText.optional(),
  affectedService: shortText.optional(),
  from: utcDateBoundary.optional(),
  to: utcDateBoundary.optional(),
  sortBy: sortField.default('createdAt'),
  sortOrder: sortDirection.default('desc'),
  includeFilterOptions: z.literal('true').optional(),
  limit: pageSize,
  cursor: pageCursor,
}).refine(isDateRangeOrdered, { path: ['to'], message: 'Must be after from.' });
const cursorSchema = z.union([
  z.tuple([z.iso.datetime({ precision: 3 }), ticketId]),
  z.tuple([sortField, sortDirection, z.string().max(2048), ticketId, z.union([z.literal(0), z.literal(1)])]),
]);
const statusBody = z.strictObject({ status: activeStatus });
const resolutionSummaryField = z.string().trim().min(1).max(4000);
const resolutionBody = z.union([
  z.strictObject({ resolutionSummary: resolutionSummaryField, mode: z.literal('manual').optional() }),
  z.strictObject({ resolutionSummary: resolutionSummaryField, mode: z.literal('ai_assisted'), analysisId: ticketId }),
]);
const submissionKeyHeader = z.string().regex(/^[A-Za-z0-9_.:\-]{1,128}$/).optional();

function searchCursor(encoded, sortBy, sortOrder) {
  const cursor = decodeCursor(encoded, cursorSchema);
  if (!cursor) return null;
  const [field, direction, value, id, missing] = cursor.length === 2
    ? ['createdAt', 'desc', ...cursor, 0] : cursor;
  if (field !== sortBy || direction !== sortOrder) {
    throw new HttpError(400, 'INVALID_INPUT', 'The cursor does not match the requested sorting.');
  }
  return { value, id, missing };
}

function ticketSummary(ticket) {
  return {
    id: ticket.id, title: ticket.title, status: ticket.status, category: ticket.category,
    subcategory: ticket.subcategory, priority: ticket.priority, affectedService: ticket.affected_service,
    application: ticket.application, environment: ticket.environment, assignmentGroup: ticket.assignment_group,
    createdAt: ticket.created_at, recommendedAt: ticket.recommended_at, resolvedAt: ticket.resolved_at,
  };
}

function ticketDetail(ticket, user) {
  return {
    ...ticketSummary(ticket), traceId: ticket.trace_id, description: ticket.description, createdBy: ticket.created_by,
    symptoms: ticket.symptoms, businessImpact: ticket.metadata?.businessImpact ?? null,
    ...(user.role === 'analyst' && { intent: ticket.intent }), isSynthetic: Boolean(ticket.is_synthetic),
    resolution: ticket.resolved_at ? { mode: ticket.resolution_mode, summary: ticket.resolution_summary } : null,
  };
}

export function createTicketRouter(repository, requireAuth, ticketAnalysis) {
  const router = Router();
  router.use(requireAuth);

  function visibleTicket(request) {
    const id = ticketId.parse(request.params.ticketId);
    const ticket = repository.getVisibleTicket(request.auth.user, id);
    if (!ticket) throw new HttpError(404, 'TICKET_NOT_FOUND', 'Ticket not found.');
    return ticket;
  }

  function detailWithAnalysis(ticket, user) {
    return { ...ticketDetail(ticket, user), ...ticketAnalysis.read(ticket, user) };
  }

  router.post('/', requireRole('employee'), async (request, response) => {
    const input = createTicketSchema.parse(request.body);
    const user = request.auth.user;
    const submissionKey = submissionKeyHeader.parse(request.get('Idempotency-Key'));
    const submissionFingerprint = submissionKey ? createHash('sha256').update(JSON.stringify(input)).digest('hex') : null;
    const { businessImpact, ...ticket } = input;
    const metadata = businessImpact === undefined ? {} : { businessImpact };
    const { id, created } = repository.submitTicket({ ...ticket, metadata, createdBy: user.id, submissionKey, submissionFingerprint });
    if (created) await ticketAnalysis.run(user, id);
    response.location(`/api/tickets/${id}`).status(created ? 201 : 200).json(detailWithAnalysis(repository.getVisibleTicket(user, id), user));
  });

  router.get('/', (request, response) => {
    const { limit = 25, cursor, sortBy, sortOrder, includeFilterOptions, ...filters } = listQuery.parse(request.query);
    const { user } = request.auth;
    const isAnalyst = user.role === 'analyst';
    if (includeFilterOptions && !isAnalyst) throw new HttpError(403, 'FORBIDDEN', 'This role cannot perform the operation.');
    const rows = repository.listVisibleTickets(user, {
      ...filters, sortBy, sortOrder, cursor: searchCursor(cursor, sortBy, sortOrder), limit: limit + 1,
    });
    const items = rows.slice(0, limit).map((ticket) => ({
      ...ticketSummary(ticket), ...ticketAnalysis.summary(ticket),
      ...(isAnalyst && {
        confidence: ticket.analysis_confidence, potentialDuplicateCount: ticket.potential_duplicate_count,
        isSynthetic: Boolean(ticket.is_synthetic || ticket.analysis_fixture),
      }),
    }));
    const last = rows[limit - 1];
    const nextCursor = rows.length > limit
      ? encodeCursor(sortBy, sortOrder, last.sort_value, last.id, last.sort_missing)
      : null;
    response.json({ items, nextCursor, ...(includeFilterOptions && { filterOptions: repository.listTicketFilterOptions(user) }) });
  });

  router.get('/:ticketId', (request, response) => response.json(detailWithAnalysis(visibleTicket(request), request.auth.user)));

  router.post('/:ticketId/analysis', async (request, response) => {
    const id = ticketId.parse(request.params.ticketId);
    const outcome = await ticketAnalysis.run(request.auth.user, id);
    if (outcome.error) throw outcome.error;
    if (outcome.analysis) return response.status(outcome.status === 'created' ? 201 : 200).json(outcome.analysis);
    if (outcome.status === 'superseded') {
      const ticket = visibleTicket(request);
      if (ticket.status === 'resolved') throw new HttpError(409, 'TICKET_RESOLVED', 'Ticket is already resolved.');
      const state = ticketAnalysis.read(ticket, request.auth.user);
      if (state.analysis) return response.json(state.analysis);
      if (state.analysisStatus === 'in_progress') return response.status(202).json(state);
      throw new HttpError(409, 'AI_ATTEMPT_SUPERSEDED', 'Another attempt has already taken over this analysis.');
    }
    return response.status(202).json({ analysisStatus: 'in_progress', analysisErrorCode: null, analysis: null });
  });

  router.patch('/:ticketId/status', requireRole('analyst'), (request, response) => {
    const ticket = visibleTicket(request);
    const { status } = statusBody.parse(request.body);
    const { user } = request.auth;
    repository.updateTicketStatus({ ticketId: ticket.id, actorId: user.id, status });
    response.json(detailWithAnalysis(repository.getVisibleTicket(user, ticket.id), user));
  });

  router.post('/:ticketId/resolution', requireRole('analyst'), (request, response) => {
    const ticket = visibleTicket(request);
    const { resolutionSummary, mode, analysisId } = resolutionBody.parse(request.body);
    repository.recordResolution({ ticketId: ticket.id, resolvedBy: request.auth.user.id,
      summary: resolutionSummary, mode, analysisId });
    const resolution = repository.getResolution(ticket.id);
    response.status(201).json({ id: resolution.id, ticketId: resolution.ticket_id, mode: resolution.mode,
      ...(resolution.analysis_id && { analysisId: resolution.analysis_id }),
      resolutionSummary: resolution.summary, resolvedAt: resolution.resolved_at });
  });

  router.use('/:ticketId', createTicketReviewRouter(repository, visibleTicket));

  return router;
}
