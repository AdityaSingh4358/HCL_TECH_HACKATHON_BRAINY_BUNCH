import { HttpError } from '../http/errors.js';

export function authenticate(sessions) {
  return (request, _response, next) => {
    const match = /^Bearer ([A-Za-z0-9_-]{43})$/i.exec(request.get('Authorization') ?? '');
    const user = match && sessions.find(match[1]);
    if (!user) throw new HttpError(401, 'UNAUTHENTICATED', 'A valid session is required.');
    request.auth = { user, token: match[1] };
    next();
  };
}

export function requireRole(role) {
  return (request, _response, next) => {
    if (request.auth.user.role !== role) throw new HttpError(403, 'FORBIDDEN', 'This role cannot perform the operation.');
    next();
  };
}
