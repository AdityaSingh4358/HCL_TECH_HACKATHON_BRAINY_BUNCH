import { Router } from 'express';
import { z } from 'zod';
import { requireRole } from '../auth/middleware.js';
import { HttpError } from '../http/errors.js';

const shortText = z.string().trim().min(1).max(100);
const ticketId = z.string().min(1).max(128);
const timestamp = z.iso.datetime().transform((value) => new Date(value).toISOString());
const activeStatus = z.enum(['open', 'in_progress']);
const createTicketSchema = z.strictObject({
  title: z.string().trim().min(1).max(200),
  description: z.string().trim().min(1).max(8000),
  symptoms: z.array(z.string().trim().min(1).max(200)).max(20).optional(),
  affectedService: shortText.optional(),
  application: shortText.optional(),
  environment: shortText.optional(),
  assignmentGroup: shortText.optional(),
});
const listQuery = z.strictObject({
  q: z.string().trim().min(1).max(200).optional(),
  status: z.enum(['open', 'in_progress', 'resolved']).optional(),
  application: shortText.optional(),
  environment: shortText.optional(),
  category: shortText.optional(),
  assignmentGroup: shortText.optional(),
  from: timestamp.optional(),
  to: timestamp.optional(),
  limit: z.string().regex(/^\d{1,3}$/).transform(Number).pipe(z.number().min(1).max(100)).optional(),
  cursor: z.string().max(1024).regex(/^[A-Za-z0-9_-]+$/).optional(),
}).refine(({ from, to }) => !from || !to || from < to, { path: ['to'], message: 'Must be after from.' });
const cursorSchema = z.tuple([z.iso.datetime({ precision: 3 }), ticketId]);
const statusBody = z.strictObject({ status: activeStatus });
const resolutionBody = z.strictObject({ resolutionSummary: z.string().trim().min(1).max(4000) });

function decodeCursor(cursor) {
  if (!cursor) return null;
  try {
    return cursorSchema.parse(JSON.parse(Buffer.from(cursor, 'base64url').toString('utf8')));
  } catch {
    throw new HttpError(400, 'INVALID_INPUT', 'Invalid ticket cursor.');
  }
}

function ticketSummary(ticket) {
  return {
    id: ticket.id, title: ticket.title, status: ticket.status, category: ticket.category, priority: ticket.priority,
    application: ticket.application, environment: ticket.environment, assignmentGroup: ticket.assignment_group,
    createdAt: ticket.created_at, recommendedAt: ticket.recommended_at, resolvedAt: ticket.resolved_at,
  };
}

function ticketDetail(ticket) {
  return {
    ...ticketSummary(ticket), description: ticket.description, createdBy: ticket.created_by,
    symptoms: ticket.symptoms, affectedService: ticket.affected_service, subcategory: ticket.subcategory,
    intent: ticket.intent, isSynthetic: Boolean(ticket.is_synthetic),
    resolution: ticket.resolved_at ? { mode: ticket.resolution_mode, summary: ticket.resolution_summary } : null,
  };
}

export function createTicketRouter(repository, requireAuth) {
  const router = Router();
  router.use(requireAuth);

  function visibleTicket(request) {
    const id = ticketId.parse(request.params.ticketId);
    const ticket = repository.getVisibleTicket(request.auth.user, id);
    if (!ticket) throw new HttpError(404, 'TICKET_NOT_FOUND', 'Ticket not found.');
    return ticket;
  }

  router.post('/', requireRole('employee'), (request, response) => {
    const input = createTicketSchema.parse(request.body);
    const user = request.auth.user;
    const id = repository.createTicket({ ...input, createdBy: user.id });
    response.location(`/api/tickets/${id}`).status(201).json(ticketDetail(repository.getVisibleTicket(user, id)));
  });

  router.get('/', (request, response) => {
    const { limit = 25, cursor, ...filters } = listQuery.parse(request.query);
    const rows = repository.listVisibleTickets(request.auth.user, {
      ...filters, cursor: decodeCursor(cursor), limit: limit + 1,
    });
    const items = rows.slice(0, limit).map(ticketSummary);
    const last = rows[limit - 1];
    const nextCursor = rows.length > limit
      ? Buffer.from(JSON.stringify([last.created_at, last.id])).toString('base64url')
      : null;
    response.json({ items, nextCursor });
  });

  router.get('/:ticketId', (request, response) => response.json(ticketDetail(visibleTicket(request))));

  router.patch('/:ticketId/status', requireRole('analyst'), (request, response) => {
    const ticket = visibleTicket(request);
    const { status } = statusBody.parse(request.body);
    const { user } = request.auth;
    repository.updateTicketStatus({ ticketId: ticket.id, actorId: user.id, status });
    response.json(ticketDetail(repository.getVisibleTicket(user, ticket.id)));
  });

  router.post('/:ticketId/resolution', requireRole('analyst'), (request, response) => {
    const ticket = visibleTicket(request);
    const { resolutionSummary } = resolutionBody.parse(request.body);
    repository.recordResolution({ ticketId: ticket.id, resolvedBy: request.auth.user.id, summary: resolutionSummary });
    const resolution = repository.getResolution(ticket.id);
    response.status(201).json({ id: resolution.id, ticketId: resolution.ticket_id, mode: resolution.mode,
      resolutionSummary: resolution.summary, resolvedAt: resolution.resolved_at });
  });

  return router;
}
