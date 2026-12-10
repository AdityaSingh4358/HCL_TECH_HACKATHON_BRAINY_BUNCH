import { Router } from 'express';
import { z } from 'zod';
import { requireRole } from '../auth/middleware.js';
import { isDateRangeOrdered, utcDateBoundary } from '../http/date-range.js';

const querySchema = z.strictObject({
  dataset: z.enum(['measured', 'demo']).default('measured'),
  from: utcDateBoundary.optional(),
  to: utcDateBoundary.optional(),
}).refine(isDateRangeOrdered, { path: ['to'], message: 'Must be after from.' });

export function createAnalyticsRouter(analytics, requireAuth) {
  const router = Router();
  router.use(requireAuth, requireRole('analyst'));
  router.get('/mttr', (request, response) => {
    response.json(analytics.mttr(request.auth.user, querySchema.parse(request.query)));
  });
  router.get('/summary', (request, response) => {
    response.json(analytics.summary(request.auth.user, querySchema.parse(request.query)));
  });
  return router;
}
