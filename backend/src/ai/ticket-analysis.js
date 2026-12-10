import { HttpError } from '../http/errors.js';
import { potentialDuplicateThreshold } from './duplicate-policy.js';

function presentAnalysis(analysis, user) {
  return {
    analysisId: analysis.id,
    analysisVersion: analysis.version,
    ticketId: analysis.ticket_id,
    analyzedAt: analysis.created_at,
    recommendedAt: analysis.recommended_at,
    source: analysis.source,
    ...(analysis.fixture_label && { fixture: analysis.fixture_label }),
    ...(user.role === 'analyst' && { potentialDuplicateThreshold }),
    result: user.role === 'analyst' ? analysis.response : { status: analysis.status },
  };
}

function analysisState(ticket, completedStatus) {
  if (completedStatus) return { analysisStatus: completedStatus, analysisErrorCode: null };
  if (ticket.analysis_lease_until && ticket.analysis_lease_until > new Date().toISOString()) {
    return { analysisStatus: 'in_progress', analysisErrorCode: null };
  }
  const failure = ticket.analysis_error_code ?? (ticket.analysis_attempt_id ? 'AI_INTERRUPTED' : null);
  return { analysisStatus: failure ? 'needs_review' : 'not_requested', analysisErrorCode: failure };
}

export function createTicketAnalysis(repository, aiService) {
  return {
    summary: (ticket) => analysisState(ticket, ticket.latest_analysis_status),
    read(ticket, user) {
      const analysis = repository.getLatestAnalysis(ticket.id);
      return { ...analysisState(ticket, analysis?.status), analysis: analysis ? presentAnalysis(analysis, user) : null };
    },
    async run(user, ticketId) {
      // Leave time for the database write after the upstream timeout.
      const attempt = repository.beginTicketAnalysis({ user, ticketId, leaseMs: aiService.timeoutMs + 5000 });
      if (attempt.status === 'not_found') throw new HttpError(404, 'TICKET_NOT_FOUND', 'Ticket not found.');
      if (attempt.status === 'existing') return { status: 'existing', analysis: presentAnalysis(attempt.analysis, user) };
      if (attempt.status === 'in_progress') return { status: 'in_progress' };

      const identity = { ticketId, requestedBy: user.id, attemptId: attempt.attemptId };
      let analyzed;
      try {
        analyzed = await aiService.analyzeTicket(attempt.ticket);
      } catch (error) {
        const recorded = repository.failTicketAnalysis({ ...identity, errorCode: error.code ?? 'AI_UNAVAILABLE' });
        if (!recorded) return { status: 'superseded' };
        return { status: 'failed', error: new HttpError(error.status ?? 502, error.code ?? 'AI_UNAVAILABLE',
          'AI analysis could not be completed. The ticket is available for manual review.') };
      }

      const analysis = repository.completeTicketAnalysis({ ...identity, request: analyzed.request,
        envelope: analyzed.envelope, latencyMs: analyzed.latencyMs });
      return analysis ? { status: 'created', analysis: presentAnalysis(analysis, user) } : { status: 'superseded' };
    },
  };
}
