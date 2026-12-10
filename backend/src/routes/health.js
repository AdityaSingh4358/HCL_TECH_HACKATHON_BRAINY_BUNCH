import { Router } from 'express';

export function createHealthRouter(database) {
  const router = Router();

  router.use((_request, response, next) => {
    response.set('Cache-Control', 'no-store');
    next();
  });

  router.get('/', (_request, response) => {
    response.json({ status: 'ok', service: 'resolveiq-backend' });
  });

  router.get('/ready', (_request, response) => {
    try {
      database.prepare('SELECT count(*) FROM sqlite_schema').get();
      response.json({ status: 'ready', checks: { sqlite: 'ok' } });
    } catch {
      response.status(503).json({ status: 'unavailable', checks: { sqlite: 'error' } });
    }
  });

  return router;
}
