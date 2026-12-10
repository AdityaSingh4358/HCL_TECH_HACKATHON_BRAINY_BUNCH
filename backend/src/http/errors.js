import { ZodError } from 'zod';
import {
  FeedbackAnalysisError, FeedbackTargetError, ResolutionAnalysisError, SubmissionConflictError, TicketConflictError,
} from '../db/repository.js';

export class HttpError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export function handleError(error, _request, response, next) {
  if (response.headersSent) return next(error);

  if (error instanceof ZodError) {
    return response.status(400).json({ error: {
      code: 'INVALID_INPUT', message: 'Request validation failed.',
      details: error.issues.map(({ path, message }) => ({ field: path.join('.'), message })),
    } });
  }

  if (error.type === 'entity.parse.failed' || error instanceof URIError && error.status === 400) {
    error = new HttpError(400, 'INVALID_INPUT', 'Malformed request.');
  } else if (error.type === 'entity.too.large') {
    error = new HttpError(413, 'BODY_TOO_LARGE', 'Request body is too large.');
  } else if (error.status === 415 && ['charset.unsupported', 'encoding.unsupported'].includes(error.type)) {
    error = new HttpError(415, 'UNSUPPORTED_MEDIA_TYPE', 'Unsupported request encoding.');
  } else if (error instanceof TicketConflictError) {
    error = new HttpError(409, 'TICKET_RESOLVED', error.message);
  } else if (error instanceof SubmissionConflictError) {
    error = new HttpError(409, 'IDEMPOTENCY_CONFLICT', error.message);
  } else if (error instanceof FeedbackAnalysisError) {
    error = new HttpError(404, 'ANALYSIS_NOT_FOUND', 'Analysis not found for this ticket.');
  } else if (error instanceof FeedbackTargetError) {
    error = new HttpError(400, 'INVALID_FEEDBACK_TARGET', error.message);
  } else if (error instanceof ResolutionAnalysisError) {
    error = new HttpError(400, 'INVALID_RESOLUTION_ANALYSIS', error.message);
  }

  if (error instanceof HttpError) {
    if (error.status === 401) response.set('WWW-Authenticate', 'Bearer');
    return response.status(error.status).json({ error: { code: error.code, message: error.message } });
  }

  console.error('Unexpected API error:', error);
  return response.status(500).json({ error: { code: 'INTERNAL_ERROR', message: 'An unexpected error occurred.' } });
}
