import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { after, before, test } from 'node:test';
import { createAiService } from '../services/aiService.js';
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

async function analystAnalysis(ticketId) {
  const response = await api(`/api/tickets/${ticketId}`, { token: analyst.token });
  assert.equal(response.status, 200);
  return response.result.analysis;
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
  const aiService = createAiService({ NODE_ENV: 'test', AI_MODE: 'mock' });
  server = createApp(database, { aiService }).listen(0, '127.0.0.1');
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
  assert.deepEqual(repository.listAudit(id).map(({ action }) => action),
    ['ticket_resolved', 'status_changed', 'analysis_saved', 'ai_confidence', 'ai_recommendations',
      'ai_evidence_retrieved', 'ai_classification', 'ticket_created']);
});

test('analysts can record all feedback decisions on the match or recommendation they reviewed', async () => {
  const { result: ticket } = await submit(employee.token, { assignmentGroup: 'Access' });
  const { analysisId, result } = await analystAnalysis(ticket.id);
  const targetMatch = result.matches[0].ticketId;
  const targetRecommendation = result.recommendations[0].id;
  const path = `/api/tickets/${ticket.id}/feedback`;
  for (const [targetType, targetId, decision] of [['match', targetMatch, 'Useful'],
    ['recommendation', targetRecommendation, 'Incorrect'], ['match', targetMatch, 'Unresolved']]) {
    const response = await api(path, { method: 'POST', token: analyst.token,
      body: { analysisId, targetType, targetId, decision, comment: 'Synthetic analyst note' } });
    assert.equal(response.status, 201);
    const feedback = response.result;
    assert.equal(feedback.ticketId, ticket.id);
    assert.equal(feedback.traceId, ticket.traceId);
    assert.equal(feedback.analysisVersion, ticket.analysis.analysisVersion);
    assert.equal(feedback.targetId, targetId);
    assert.equal(feedback.analystId, analyst.user.id);
    assert.equal(feedback.decision, decision.toLowerCase());
    assert.equal(new Date(feedback.createdAt).toISOString(), feedback.createdAt);
    const stored = repository.getFeedback(feedback.id);
    assert.deepEqual([stored.ticket_id, stored.analysis_id, stored.analysis_version, stored.target_id,
      stored.analyst_id, stored.comment, stored.created_at],
    [ticket.id, analysisId, feedback.analysisVersion, targetId, analyst.user.id, 'Synthetic analyst note', feedback.createdAt]);
  }
  assert.equal(repository.listFeedback(analysisId).length, 3);
});

test('feedback and audit endpoints enforce authentication, role, and ticket scope', async () => {
  const { result: ticket } = await submit(employee.token, { assignmentGroup: 'Access' });
  const { result: external } = await submit(other.token, { assignmentGroup: 'Network' });
  const { result: visible } = await submit(employee.token, { assignmentGroup: 'Access' });
  const analysis = await analystAnalysis(ticket.id);
  const body = { analysisId: analysis.analysisId, targetType: 'match',
    targetId: analysis.result.matches[0].ticketId, decision: 'useful' };

  for (const [token, id, expected] of [[undefined, ticket.id, 401], [employee.token, ticket.id, 403],
    [analyst.token, external.id, 404]]) {
    const response = await api(`/api/tickets/${id}/feedback`, { method: 'POST', token, body });
    assert.equal(response.status, expected);
    assert.equal((await api(`/api/tickets/${id}/audit`, { token })).status, expected);
  }
  assert.equal((await api(`/api/tickets/${visible.id}/feedback`, { method: 'POST', token: analyst.token, body })).status, 404);

  for (const invalid of [{ decision: 'unknown' }, { targetId: 'unrelated' }, { targetType: 'recommendation' },
    { analystId: employee.user.id }, { analysisVersion: 2 }]) {
    const response = await api(`/api/tickets/${ticket.id}/feedback`, { method: 'POST', token: analyst.token,
      body: { ...body, ...invalid } });
    assert.equal(response.status, 400);
  }
  assert.equal(repository.listFeedback(body.analysisId).length, 0);
});

test('authorized audit history is paginated, trace-linked, and excludes sensitive source text', async () => {
  const sensitive = { description: 'Private synthetic ticket input', comment: 'Private synthetic analyst note',
    resolution: 'Private synthetic resolution details' };
  const { result: ticket } = await submit(employee.token, { assignmentGroup: 'Access', description: sensitive.description });
  const { analysisId, analysisVersion, result } = await analystAnalysis(ticket.id);
  const base = `/api/tickets/${ticket.id}`;
  const feedback = await api(`${base}/feedback`, { method: 'POST', token: analyst.token,
    body: { analysisId, targetType: 'recommendation', targetId: result.recommendations[0].id,
      decision: 'useful', comment: sensitive.comment } });
  assert.equal(feedback.status, 201);
  const resolution = await api(`${base}/resolution`, { method: 'POST', token: analyst.token,
    body: { resolutionSummary: sensitive.resolution } });
  assert.equal(resolution.status, 201);

  const items = [];
  let cursor;
  do {
    const page = await api(`${base}/audit?limit=3${cursor ? `&cursor=${cursor}` : ''}`, { token: analyst.token });
    assert.equal(page.status, 200);
    assert.equal(page.result.traceId, ticket.traceId);
    assert(page.result.items.length <= 3);
    items.push(...page.result.items);
    cursor = page.result.nextCursor;
  } while (cursor && items.length < 20);
  assert.equal(cursor, null);
  assert.equal(new Set(items.map(({ id }) => id)).size, items.length);
  assert.deepEqual(items.map(({ action }) => action), ['ticket_resolved', 'feedback_recorded', 'analysis_saved',
    'ai_confidence', 'ai_recommendations', 'ai_evidence_retrieved', 'ai_classification', 'ticket_created']);
  assert(items.every((entry) => entry.traceId === ticket.traceId && entry.ticketId === ticket.id));
  assert(items.filter(({ analysisId }) => analysisId !== null)
    .every((entry) => entry.analysisId === analysisId && entry.analysisVersion === analysisVersion));
  assert.deepEqual(items.find(({ action }) => action === 'ai_evidence_retrieved').details, { matchCount: 1, evidenceCount: 1 });
  assert.equal(items.find(({ action }) => action === 'feedback_recorded').details.feedbackId, feedback.result.id);
  assert.equal(items.find(({ action }) => action === 'ai_confidence').details.confidence, result.confidence);
  for (const privateText of [...Object.values(sensitive), result.classification.basis, result.recommendations[0].evidence[0].excerpt]) {
    assert(!JSON.stringify(items).includes(privateText));
  }
  assert.equal((await api(`${base}/audit?cursor=invalid`, { token: analyst.token })).status, 400);
});

test('ticket search combines keyword, taxonomy, routing, status, and date filters', async () => {
  const base = {
    createdBy: employee.user.id, title: 'Remote sign-in issue', description: 'FR07 remote login search fixture',
    category: 'Access', subcategory: 'VPN', priority: 'P2', application: 'Remote Portal', environment: 'Training',
    assignmentGroup: 'Access', affectedService: 'Remote Access', createdAt: '2026-03-10T09:00:00.000Z',
  };
  const expected = repository.createTicket(base);
  for (const mismatch of [
    { description: 'Different keyword' }, { category: 'Application' }, { subcategory: 'Email' }, { priority: 'P3' },
    { application: 'Other Portal' }, { environment: 'Sandbox' }, { assignmentGroup: 'Network' },
    { affectedService: 'Directory' }, { createdAt: '2026-03-09T23:59:59.999Z' }, { createdAt: '2026-03-11T00:00:00.000Z' },
  ]) repository.createTicket({ ...base, ...mismatch });
  const lowerBoundary = repository.createTicket({ ...base, createdAt: '2026-03-10T00:00:00.000Z' });
  const inProgress = repository.createTicket(base);
  repository.updateTicketStatus({ ticketId: inProgress, actorId: analyst.user.id, status: 'in_progress',
    createdAt: '2026-03-10T10:00:00.000Z' });

  const filters = new URLSearchParams({ q: 'fr07 REMOTE', category: base.category, subcategory: base.subcategory,
    priority: base.priority, application: base.application, environment: base.environment, assignmentGroup: base.assignmentGroup,
    affectedService: base.affectedService, status: 'open', from: '2026-03-10', to: '2026-03-11' });
  const response = await api(`/api/tickets?${filters}`, { token: employee.token });
  assert.equal(response.status, 200);
  assert.deepEqual(response.result.items.map(({ id }) => id), [expected, lowerBoundary]);
  assert.equal(response.result.items[0].subcategory, 'VPN');
  assert.equal(response.result.items[0].affectedService, 'Remote Access');
  assert.equal(response.result.nextCursor, null);

  filters.set('status', 'in_progress');
  const active = await api(`/api/tickets?${filters}`, { token: employee.token });
  assert.deepEqual(active.result.items.map(({ id }) => id), [inProgress]);
});

test('ticket search returns empty results for unmatched filters and rejects invalid queries', async () => {
  repository.createTicket({ createdBy: employee.user.id, title: 'Literal search fixture', description: 'Ticket for FR07' });
  for (const query of ['application=NoSuchApp', 'q=%25_', 'q=Literal%20search&subcategory=NoSuchSubcategory']) {
    const response = await api(`/api/tickets?${query}`, { token: employee.token });
    assert.equal(response.status, 200);
    assert.deepEqual(response.result, { items: [], nextCursor: null });
  }
  for (const query of ['sortBy=description', 'sortOrder=random', 'priority=P1&priority=P2',
    'affectedService=%20', 'from=2026-02-30', 'from=2026-03-12&to=2026-03-11', 'limit=101']) {
    const response = await api(`/api/tickets?${query}`, { token: employee.token });
    assert.equal(response.status, 400);
    assert.equal(response.result.error.code, 'INVALID_INPUT');
  }
});

test('ticket search applies employee ownership and analyst queue scope before filtering', async () => {
  const base = { title: 'FR07 scope fixture', description: 'Search visibility', application: 'FR07 scoped app' };
  const own = repository.createTicket({ ...base, createdBy: employee.user.id, assignmentGroup: 'Access' });
  const otherInGroup = repository.createTicket({ ...base, createdBy: other.user.id, assignmentGroup: 'Access' });
  repository.createTicket({ ...base, createdBy: other.user.id, assignmentGroup: 'Network' });
  const unassigned = repository.createTicket({ ...base, createdBy: other.user.id });
  const path = '/api/tickets?q=FR07%20scope&application=FR07%20scoped%20app&sortBy=title';

  assert.equal((await api(path)).status, 401);
  const employeeResult = await api(path, { token: employee.token });
  assert.deepEqual(employeeResult.result.items.map(({ id }) => id), [own]);
  const analystResult = await api(path, { token: analyst.token });
  assert.deepEqual(new Set(analystResult.result.items.map(({ id }) => id)), new Set([own, otherInGroup, unassigned]));
  const forbiddenGroup = await api(`${path}&assignmentGroup=Network`, { token: analyst.token });
  assert.deepEqual(forbiddenGroup.result, { items: [], nextCursor: null });
});

test('ticket sorting and cursor pagination handle ties and missing priorities', async () => {
  const base = { createdBy: employee.user.id, description: 'FR07 sorting fixture', createdAt: '2026-03-12T01:00:00.000Z' };
  for (const [id, title, priority] of [['sort-a', 'Alpha', 'P1'], ['sort-b', 'alpha', 'P1'],
    ['sort-c', 'Charlie', 'P2'], ['sort-d', 'Bravo', undefined]]) {
    repository.createTicket({ ...base, id, title, priority });
  }

  for (const [sortBy, sortOrder, expected] of [
    ['priority', 'asc', ['sort-a', 'sort-b', 'sort-c', 'sort-d']],
    ['priority', 'desc', ['sort-c', 'sort-b', 'sort-a', 'sort-d']],
    ['title', 'asc', ['sort-a', 'sort-b', 'sort-d', 'sort-c']],
    ['createdAt', 'desc', ['sort-d', 'sort-c', 'sort-b', 'sort-a']],
    ['status', 'asc', ['sort-a', 'sort-b', 'sort-c', 'sort-d']],
  ]) {
    const path = `/api/tickets?q=FR07%20sorting&limit=1&sortBy=${sortBy}&sortOrder=${sortOrder}`;
    let cursor;
    for (const id of expected) {
      const page = await api(`${path}${cursor ? `&cursor=${cursor}` : ''}`, { token: employee.token });
      assert.equal(page.status, 200);
      assert.deepEqual(page.result.items.map((item) => item.id), [id]);
      cursor = page.result.nextCursor;
      if (id !== expected.at(-1)) assert(cursor);
    }
    assert.equal(cursor, null);
  }
  const first = await api('/api/tickets?q=FR07%20sorting&limit=1&sortBy=priority', { token: employee.token });
  const mixedOrder = await api(`/api/tickets?q=FR07%20sorting&sortBy=title&cursor=${first.result.nextCursor}`,
    { token: employee.token });
  assert.equal(mixedOrder.status, 400);
  const legacyCursor = Buffer.from(JSON.stringify([base.createdAt, 'sort-d'])).toString('base64url');
  const legacy = await api(`/api/tickets?q=FR07%20sorting&limit=1&cursor=${legacyCursor}`, { token: employee.token });
  assert.deepEqual(legacy.result.items.map(({ id }) => id), ['sort-c']);
});

test('analytics are analyst-only and summarize only the caller’s ticket scope', async () => {
  const createdAt = '2024-04-05T08:00:00.000Z';
  const draft = { createdBy: employee.user.id, title: 'Analytics scope fixture', description: 'Test data.', createdAt };
  const visible = repository.createTicket({ ...draft, assignmentGroup: 'Access' });
  repository.createTicket({ ...draft, assignmentGroup: 'Another group' });
  repository.recordResolution({ ticketId: visible, resolvedBy: analyst.user.id, summary: 'Fixed.',
    resolvedAt: '2024-04-05T08:10:00.000Z' });

  for (const endpoint of ['summary', 'mttr']) {
    const path = `/api/analytics/${endpoint}?from=2024-04-05&to=2024-04-06`;
    assert.equal((await api(path)).status, 401);
    assert.equal((await api(path, { token: employee.token })).status, 403);
    const response = await api(path, { token: analyst.token });
    assert.equal(response.status, 200);
    assert.equal(response.result.dataset, 'measured');
    assert.deepEqual((response.result.mttr ?? response.result).manual, { sampleSize: 1, meanSeconds: 600 });
    if (endpoint === 'summary') assert.equal(response.result.totalTickets, 1);
  }
  for (const query of ['dataset=unknown', 'from=2024-04-06&to=2024-04-05']) {
    assert.equal((await api(`/api/analytics/summary?${query}`, { token: analyst.token })).status, 400);
  }
});

test('analysts can attribute a manual action to the ready analysis that assisted their resolution', async () => {
  const { result: ticket } = await submit(employee.token, { assignmentGroup: 'Access' });
  const resolve = (analysisId) => api(`/api/tickets/${ticket.id}/resolution`, { method: 'POST', token: analyst.token,
    body: { mode: 'ai_assisted', analysisId, resolutionSummary: 'Used the mock recommendation in the demo.' } });
  assert.equal((await resolve('missing-analysis')).status, 400);
  const response = await resolve(ticket.analysis.analysisId);
  assert.equal(response.status, 201);
  assert.equal(response.result.mode, 'ai_assisted');
  assert.equal(response.result.analysisId, ticket.analysis.analysisId);
  const demo = await api('/api/analytics/mttr?dataset=demo', { token: analyst.token });
  assert.equal(demo.result.label, 'Simulated demonstration data');
  assert.equal(demo.result.aiAssisted.sampleSize, 1);
  const measured = await api('/api/analytics/mttr', { token: analyst.token });
  assert.equal(measured.result.aiAssisted.sampleSize, 0);
});

test('employee submissions persist business impact and restrict history, resolutions, and historical evidence', async () => {
  const content = { title: 'Employee portal history fixture', description: 'The portal is unavailable.',
    symptoms: ['Sign-in fails'], application: 'Employee Portal', affectedService: 'Authentication',
    environment: 'Production', businessImpact: '  Staff cannot start their shift.  ' };
  const created = await submit(employee.token, content);
  assert.equal(created.status, 201);
  const ticket = created.result;
  assert.deepEqual({ ...content, businessImpact: content.businessImpact.trim() }, Object.fromEntries(
    Object.keys(content).map((key) => [key, ticket[key]])));
  assert.equal(repository.getTicket(ticket.id).metadata.businessImpact, 'Staff cannot start their shift.');
  assert.equal((await submit(employee.token, { businessImpact: 'x'.repeat(2001) })).status, 400);
  assert.deepEqual(ticket.analysis.result, { status: 'recommendation_ready' });
  assert.equal(new Date(ticket.createdAt).toISOString(), ticket.createdAt);

  const path = `/api/tickets/${ticket.id}`;
  const analystView = await analystAnalysis(ticket.id);
  assert(analystView.result.matches.length);
  assert(analystView.result.recommendations[0].evidence.length);
  const cached = await api(`${path}/analysis`, { method: 'POST', token: employee.token });
  assert.deepEqual(cached.result.result, { status: 'recommendation_ready' });
  assert.equal((await api(`${path}/audit`, { token: employee.token })).status, 403);
  const resolution = await api(`${path}/resolution`, { method: 'POST', token: analyst.token,
    body: { resolutionSummary: 'The service was restored.' } });
  assert.equal(resolution.status, 201);
  const owner = await api(path, { token: employee.token });
  assert.deepEqual(owner.result.resolution, { mode: 'manual', summary: 'The service was restored.' });
  assert.equal(owner.result.resolvedAt, resolution.result.resolvedAt);
  assert.deepEqual(owner.result.analysis.result, { status: 'recommendation_ready' });
  assert.equal((await api(path, { token: other.token })).status, 404);
  assert.equal((await api(`${path}/analysis`, { method: 'POST', token: other.token })).status, 404);
  const listing = '/api/tickets?q=Employee%20portal%20history';
  assert.deepEqual((await api(listing, { token: employee.token })).result.items.map(({ id }) => id), [ticket.id]);
  assert.deepEqual((await api(listing, { token: other.token })).result.items, []);
});

test('analyst queue exposes scoped filter options, confidence, escalations, and duplicate counts', async () => {
  const { result: ready } = await submit(employee.token, { title: 'Analyst dashboard ready', assignmentGroup: 'Access',
    application: 'Analyst scoped portal', environment: 'Analyst training' });
  const reviewId = repository.createTicket({ id: 'FIXTURE-NEEDS-REVIEW', title: 'Analyst dashboard escalated',
    description: 'Synthetic queue test', createdBy: employee.user.id, assignmentGroup: 'Access' });
  assert.equal((await api(`/api/tickets/${reviewId}/analysis`, { method: 'POST', token: analyst.token })).status, 201);
  await submit(other.token, { title: 'Analyst dashboard outside', assignmentGroup: 'Other team',
    application: 'Restricted choice', environment: 'Restricted environment' });

  const base = '/api/tickets?q=Analyst%20dashboard';
  const response = await api(`${base}&includeFilterOptions=true`, { token: analyst.token });
  assert.equal(response.status, 200);
  const { items, filterOptions } = response.result;
  assert.deepEqual(new Set(items.map(({ id }) => id)), new Set([ready.id, reviewId]));
  const readyRow = items.find(({ id }) => id === ready.id);
  assert.deepEqual([readyRow.confidence, readyRow.potentialDuplicateCount, readyRow.isSynthetic], [0.91, 1, true]);
  const reviewRow = items.find(({ id }) => id === reviewId);
  assert.deepEqual([reviewRow.analysisStatus, reviewRow.confidence, reviewRow.potentialDuplicateCount], ['needs_review', 0.25, 0]);
  assert(filterOptions.application.includes('Analyst scoped portal'));
  assert(filterOptions.environment.includes('Analyst training'));
  assert(!filterOptions.application.includes('Restricted choice'));
  assert(!filterOptions.environment.includes('Restricted environment'));
  assert(!filterOptions.assignmentGroup.includes('Other team'));
  assert.equal((await analystAnalysis(ready.id)).potentialDuplicateThreshold, 0.8);

  const employeeView = await api(base, { token: employee.token });
  assert(employeeView.result.items.every((item) => !Object.hasOwn(item, 'confidence') && !Object.hasOwn(item, 'potentialDuplicateCount')));
  assert.equal((await api(`${base}&includeFilterOptions=true`, { token: employee.token })).status, 403);
});
