import { Router } from 'express';
import { z } from 'zod';
import { requireRole } from '../auth/middleware.js';
import { decodeCursor, encodeCursor, pageCursor, pageSize } from '../http/pagination.js';

const identifier = z.string().min(1).max(256);
const feedbackSchema = z.strictObject({
  analysisId: identifier,
  targetType: z.enum(['match', 'recommendation']),
  targetId: z.string().regex(/\S/u, 'Expected a target ID.'),
  decision: z.string().trim().toLowerCase().pipe(z.enum(['useful', 'incorrect', 'unresolved'])),
  comment: z.string().trim().min(1).max(2000).optional(),
});
const auditQuery = z.strictObject({ limit: pageSize, cursor: pageCursor });
const auditCursor = z.tuple([z.iso.datetime({ precision: 3 }), z.int().positive()]);

const visibleAuditFields = new Map([
  ['status_changed', ['from', 'to']],
  ['ai_classification', ['classified']],
  ['ai_evidence_retrieved', ['matchCount', 'evidenceCount']],
  ['ai_recommendations', ['recommendationCount']],
  ['ai_confidence', ['confidence', 'classificationConfidence']],
  ['ai_escalation', ['reviewAction', 'errorCode']],
  ['analysis_saved', ['status', 'source', 'fixture']],
  ['analysis_failed', ['errorCode']],
  ['feedback_recorded', ['feedbackId', 'targetType', 'decision']],
  ['ticket_resolved', ['resolutionId', 'mode']],
]);

function presentAudit(row) {
  const keys = visibleAuditFields.get(row.action) ?? [];
  const details = Object.fromEntries(keys.filter((key) => Object.hasOwn(row.details, key))
    .map((key) => [key, row.details[key]]));
  return {
    id: row.id, ticketId: row.ticket_id, traceId: row.trace_id, actorId: row.actor_id,
    analysisId: row.analysis_id, analysisVersion: row.analysis_version,
    action: row.action, createdAt: row.created_at, details,
  };
}

export function createTicketReviewRouter(repository, visibleTicket) {
  const router = Router({ mergeParams: true });
  const analystOnly = requireRole('analyst');

  router.post('/feedback', analystOnly, (request, response) => {
    const ticket = visibleTicket(request);
    const input = feedbackSchema.parse(request.body);
    const id = repository.recordFeedback({ ...input, ticketId: ticket.id, analystId: request.auth.user.id });
    const feedback = repository.getFeedback(id);
    response.status(201).json({
      id, ticketId: ticket.id, traceId: ticket.trace_id, analystId: feedback.analyst_id,
      analysisId: feedback.analysis_id, analysisVersion: feedback.analysis_version,
      targetType: feedback.target_type, targetId: feedback.target_id, decision: feedback.decision,
      comment: feedback.comment, createdAt: feedback.created_at,
    });
  });

  router.get('/audit', analystOnly, (request, response) => {
    const ticket = visibleTicket(request);
    const { limit = 25, cursor } = auditQuery.parse(request.query);
    const rows = repository.listAudit(ticket.id, { cursor: decodeCursor(cursor, auditCursor), limit: limit + 1 });
    const last = rows[limit - 1];
    response.json({
      traceId: ticket.trace_id,
      items: rows.slice(0, limit).map(presentAudit),
      nextCursor: rows.length > limit ? encodeCursor(last.created_at, last.id) : null,
    });
  });

  return router;
}
