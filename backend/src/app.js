import express from 'express';
import { authenticate } from './auth/middleware.js';
import { createSessionStore } from './auth/sessions.js';
import { createRepository } from './db/repository.js';
import { handleError, HttpError } from './http/errors.js';
import { createAuthRouter } from './routes/auth.js';
import { createHealthRouter } from './routes/health.js';
import { createTicketRouter } from './routes/tickets.js';

export function createApp(database) {
  const app = express();
  const sessions = createSessionStore(database);
  const requireAuth = authenticate(sessions);
  app.disable('x-powered-by');
  app.use('/api', (_request, response, next) => {
    response.set('Cache-Control', 'no-store');
    next();
  });
  app.use('/api/health', createHealthRouter(database));
  app.use('/api', express.json({ limit: '32kb' }));
  app.use('/api/auth', createAuthRouter(sessions, requireAuth));
  app.use('/api/tickets', createTicketRouter(createRepository(database), requireAuth));

  app.use((_request, _response, next) => {
    next(new HttpError(404, 'NOT_FOUND', 'Route not found.'));
  });
  app.use(handleError);

  return app;
}
