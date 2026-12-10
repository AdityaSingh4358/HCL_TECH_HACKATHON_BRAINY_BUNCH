import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { after, before, test } from 'node:test';
import { createApp } from '../src/app.js';
import { hashPassword } from '../src/auth/passwords.js';
import { openDatabase } from '../src/db/database.js';
import { createRepository } from '../src/db/repository.js';

const password = 'synthetic-test-password';
const employeeEmail = 'employee@example.invalid';
const otherEmail = 'other@example.invalid';
const analystEmail = 'analyst@example.invalid';
let database, repository, server, origin, employee, other, analyst;

async function api(path, { method = 'GET', token, body, rawBody } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined || rawBody !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(origin + path, {
    method, headers, body: rawBody ?? JSON.stringify(body),
  });
  const result = response.status === 204 ? null : await response.json();
  return { status: response.status, headers: response.headers, result };
}

function login(email, credentials = password) {
  return api('/api/auth/login', { method: 'POST', body: { email, password: credentials } });
}

function submit(token, fields = {}) {
  return api('/api/tickets', { method: 'POST', token, body: { title: 'VPN access', description: 'Client shows a warning.', ...fields } });
}

before(async () => {
  database = openDatabase(':memory:');
  repository = createRepository(database);
  const passwordHash = await hashPassword(password);
  for (const email of [employeeEmail, otherEmail]) {
    repository.createUser({ email, displayName: email, passwordHash });
  }
  repository.createUser({ email: analystEmail, displayName: 'Analyst', passwordHash, role: 'analyst', assignmentGroup: 'Access' });
  repository.createUser({ email: 'disabled@example.invalid', displayName: 'Disabled', passwordHash, isActive: false });
  server = createApp(database).listen(0, '127.0.0.1');
  await once(server, 'listening');
  origin = `http://127.0.0.1:${server.address().port}`;
  [employee, other, analyst] = await Promise.all([employeeEmail, otherEmail, analystEmail].map(async (email) => {
    const response = await login(email);
    assert.equal(response.status, 200);
    return response.result;
  }));
});

after(async () => {
  if (server) await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  database?.close();
});

test('login exposes the account role, stores a token digest, and supports expiration and logout', async () => {
  const stored = database.prepare('SELECT password_hash FROM users WHERE id = ?').get(employee.user.id).password_hash;
  assert.match(stored, /^scrypt-v1\$/u);
  assert(!JSON.stringify(employee).includes(stored));
  assert.equal(employee.user.role, 'employee');
  assert.equal(analyst.user.role, 'analyst');
  const session = await login(employeeEmail.toUpperCase());
  const { token } = session.result;
  const digest = createHash('sha256').update(token).digest('hex');
  assert(database.prepare('SELECT 1 FROM auth_sessions WHERE token_hash = ?').get(digest));
  assert.equal(database.prepare('SELECT 1 FROM auth_sessions WHERE token_hash = ?').get(token), undefined);
  const me = await api('/api/auth/me', { token });
  assert.equal(me.headers.get('Cache-Control'), 'no-store');
  assert.deepEqual(me.result, employee.user);
  assert.equal((await api('/api/auth/logout', { method: 'POST', token })).status, 204);
  assert.equal((await api('/api/auth/me', { token })).status, 401);

  const expiring = (await login(otherEmail)).result.token;
  database.prepare('UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?')
    .run('2026-01-01T00:00:00.000Z', createHash('sha256').update(expiring).digest('hex'));
  assert.equal((await api('/api/auth/me', { token: expiring })).status, 401);
});

test('wrong, unknown and disabled accounts return the same authentication error', async () => {
  const attempts = await Promise.all([login(employeeEmail, 'wrong-password'),
    login('unknown@example.invalid'), login('disabled@example.invalid')]);
  for (const response of attempts) {
    assert.equal(response.status, 401);
    assert.equal(response.result.error.code, 'INVALID_CREDENTIALS');
    assert.deepEqual(response.result, attempts[0].result);
  }
});

test('employee ticket creation sets ownership, open status, UTC timestamps, and audit history', async () => {
  const created = await submit(employee.token, { title: '  New VPN ticket  ', application: 'Portal',
    assignmentGroup: 'Access', symptoms: ['Authentication warning'] });
  assert.equal(created.status, 201);
  const ticket = created.result;
  assert.equal(created.headers.get('Location'), `/api/tickets/${ticket.id}`);
  assert.equal(ticket.title, 'New VPN ticket');
  assert.equal(ticket.createdBy, employee.user.id);
  assert.equal(ticket.status, 'open');
  assert.equal(new Date(ticket.createdAt).toISOString(), ticket.createdAt);
  assert.equal(ticket.resolvedAt, null);
  assert.equal(repository.listAudit(ticket.id)[0].actor_id, employee.user.id);
  const fetched = await api(`/api/tickets/${ticket.id}`, { token: employee.token });
  assert.deepEqual(fetched.result, ticket);
});

test('invalid and malformed request data returns centralized errors without creating tickets', async () => {
  const count = database.prepare('SELECT count(*) FROM tickets').pluck();
  const previousCount = count.get();
  for (const fields of [{ title: '   ' }, { symptoms: 'wrong type' }, { createdBy: other.user.id }, { status: 'resolved' }]) {
    const response = await submit(employee.token, fields);
    assert.equal(response.status, 400);
    assert.equal(response.result.error.code, 'INVALID_INPUT');
  }
  const malformed = await api('/api/tickets', { method: 'POST', token: employee.token, rawBody: '{' });
  assert.equal(malformed.status, 400);
  assert.equal(malformed.result.error.code, 'INVALID_INPUT');
  for (const query of ['limit=0', 'cursor=invalid', 'status=open&status=resolved', 'from=2026-01-02T00:00:00Z&to=2026-01-01T00:00:00Z']) {
    assert.equal((await api(`/api/tickets?${query}`, { token: employee.token })).status, 400);
  }
  assert.equal(count.get(), previousCount);
});

test('ticket list and detail enforce ownership and analyst assignment-group scope', async () => {
  const first = (await submit(employee.token, { title: 'Scoped demo one', assignmentGroup: 'Access' })).result;
  const denied = (await submit(other.token, { title: 'Scoped demo two', assignmentGroup: 'Network' })).result;
  const queued = (await submit(other.token, { title: 'Scoped demo three' })).result;
  for (const [token, expected] of [[employee.token, [first.id]], [other.token, [denied.id, queued.id]],
    [analyst.token, [first.id, queued.id]]]) {
    const page = await api('/api/tickets?q=Scoped%20demo&limit=1', { token });
    assert.equal(page.status, 200);
    const listed = page.result.items.map(({ id }) => id);
    if (page.result.nextCursor) {
      const next = await api(`/api/tickets?q=Scoped%20demo&limit=1&cursor=${page.result.nextCursor}`, { token });
      assert.equal(next.result.nextCursor, null);
      listed.push(...next.result.items.map(({ id }) => id));
    }
    assert.deepEqual(new Set(listed), new Set(expected));
  }
  assert.equal((await api(`/api/tickets/${first.id}`)).status, 401);
  assert.equal((await api(`/api/tickets/${first.id}`, { token: other.token })).status, 404);
  assert.equal((await api(`/api/tickets/${denied.id}`, { token: analyst.token })).status, 404);
  assert.equal((await api(`/api/tickets/${queued.id}`, { token: analyst.token })).status, 200);
  assert.equal((await submit(analyst.token)).status, 403);

  const wrongGroup = await api(`/api/tickets/${denied.id}/resolution`, {
    method: 'POST', token: analyst.token, body: { resolutionSummary: 'Unauthorized update' },
  });
  assert.equal(wrongGroup.status, 404);
});

test('analysts can change status and record one manual resolution with an audit trail', async () => {
  const { id } = (await submit(employee.token, { assignmentGroup: 'Access' })).result;
  const path = `/api/tickets/${id}`;
  const patch = (token, status) => api(`${path}/status`, { method: 'PATCH', token, body: { status } });
  const resolve = (token, resolutionSummary) => api(`${path}/resolution`, { method: 'POST', token, body: { resolutionSummary } });
  assert.equal((await patch(employee.token, 'in_progress')).status, 403);
  assert.equal((await resolve(employee.token, 'Denied')).status, 403);
  assert.equal((await patch(analyst.token, 'resolved')).status, 400);
  assert.equal((await patch(analyst.token, 'in_progress')).result.status, 'in_progress');
  assert.equal((await resolve(analyst.token, '   ')).status, 400);
  const results = await Promise.all([resolve(analyst.token, ' Restored access. '), resolve(analyst.token, 'Retried')]);
  assert.deepEqual(results.map(({ status }) => status).sort(), [201, 409]);
  const resolution = results.find(({ status }) => status === 201).result;
  assert.equal(resolution.mode, 'manual');
  assert.equal(new Date(resolution.resolvedAt).toISOString(), resolution.resolvedAt);
  assert.equal((await patch(analyst.token, 'open')).status, 409);

  const { result: detail } = await api(path, { token: employee.token });
  assert.equal(detail.status, 'resolved');
  assert.equal(detail.resolvedAt, resolution.resolvedAt);
  assert.equal(detail.resolution.summary, resolution.resolutionSummary);
  assert.deepEqual(repository.listAudit(id).map(({ action }) => action), ['ticket_resolved', 'status_changed', 'ticket_created']);
});
