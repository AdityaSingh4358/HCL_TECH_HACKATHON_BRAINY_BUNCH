import { Router } from 'express';
import { verifyPassword } from '../auth/passwords.js';
import { loginSchema } from '../auth/schemas.js';
import { HttpError } from '../http/errors.js';

function publicUser(user) {
  return { id: user.id, email: user.email, displayName: user.display_name, role: user.role,
    assignmentGroup: user.assignment_group };
}

export function createAuthRouter(sessions, requireAuth) {
  const router = Router();

  router.post('/login', async (request, response) => {
    const { email, password } = loginSchema.parse(request.body);
    const user = sessions.findAccount(email);
    const verified = await verifyPassword(password, user?.password_hash);
    if (!user?.is_active || !verified) throw new HttpError(401, 'INVALID_CREDENTIALS', 'Invalid email or password.');
    response.json({ ...sessions.create(user.id), user: publicUser(user) });
  });

  router.get('/me', requireAuth, (request, response) => {
    response.json(publicUser(request.auth.user));
  });

  router.post('/logout', requireAuth, (request, response) => {
    sessions.revoke(request.auth.token);
    response.status(204).end();
  });

  return router;
}
