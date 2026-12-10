import assert from 'node:assert/strict';
import { once } from 'node:events';
import { test } from 'node:test';
import { setTimeout } from 'node:timers/promises';
import { createAiService } from '../services/aiService.js';
import { createAiAdapter } from '../src/ai/adapter.js';
import { createApp } from '../src/app.js';
import { createSessionStore } from '../src/auth/sessions.js';
import { openDatabase } from '../src/db/database.js';
import { createRepository } from '../src/db/repository.js';

const mockEnvironment = { AI_MODE: 'mock', NODE_ENV: 'test' };
const draft = { title: 'Account locked', description: 'The test employee sees an account lockout message.' };

async function setup(t, configureService) {
  const database = openDatabase(':memory:');
  const repository = createRepository(database);
  const sessions = createSessionStore(database);
  const employeeId = repository.createUser({ email: 'employee@example.invalid', displayName: 'Employee' });
  const otherId = repository.createUser({ email: 'other@example.invalid', displayName: 'Other employee' });
  const analystId = repository.createUser({ email: 'analyst@example.invalid', displayName: 'Analyst', role: 'analyst',
    assignmentGroup: 'Private routing group' });
  const employee = sessions.create(employeeId).token;
  const other = sessions.create(otherId).token;
  const analyst = sessions.create(analystId).token;

  const server = createApp(database, { aiService: configureService(repository) }).listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(async () => {
    await new Promise((resolve) => server.close(resolve));
    database.close();
  });

  async function request(path, { token = employee, method = 'GET', body, key } = {}) {
    const headers = new Headers();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    if (body) headers.set('Content-Type', 'application/json');
    if (key) headers.set('Idempotency-Key', key);
    const response = await fetch(`http://127.0.0.1:${server.address().port}/api/tickets${path}`, {
      method, headers, body: JSON.stringify(body),
    });
    return { status: response.status, location: response.headers.get('Location'), json: await response.json() };
  }

  return { repository, request, employeeId, other, analyst };
}

test('submission sends a redacted request and persists the full labelled mock result', async (t) => {
  const mock = createAiAdapter(mockEnvironment);
  const requests = [];
  const { request, repository, other, analyst } = await setup(t, (repository) => createAiService(mockEnvironment, {
    async analyze(payload) {
      requests.push({ payload, persisted: Boolean(repository.getTicket(payload.ticketId)) });
      return mock.analyze(payload);
    },
  }));

  const rejected = await request('', { method: 'POST', token: null, body: draft });
  assert.equal(rejected.status, 401);
  assert.equal((await request('', { method: 'POST', body: { title: '' } })).status, 400);
  assert.equal(requests.length, 0);

  const body = { title: 'Account locked for person@example.invalid',
    description: 'Login failed on https://demo.invalid?token=test-url-secret.\nAuthorization: Bearer test-bearer-secret\npassword="test password".',
    symptoms: ['Call 555-555-0123', 'Server address 192.0.2.17'], affectedService: 'Sign-in',
    application: 'Portal', environment: 'Testing', assignmentGroup: 'Private routing group', businessImpact: 'Sensitive impact note' };
  const submitted = await request('', { method: 'POST', body });
  assert.equal(submitted.status, 201);
  assert.equal(submitted.json.description, body.description);
  assert.equal(submitted.json.analysisStatus, 'recommendation_ready');
  assert.equal(submitted.json.analysis.fixture, 'SYNTHETIC_TEST_FIXTURE');
  assert.equal(submitted.json.analysis.source, 'mock');
  assert.equal(submitted.json.category, 'Access');
  assert.equal(submitted.json.recommendedAt, submitted.json.analysis.recommendedAt);
  assert.equal(new Date(submitted.json.recommendedAt).toISOString(), submitted.json.recommendedAt);

  const snapshot = repository.getAnalysis(submitted.json.analysis.analysisId);
  assert.deepEqual(submitted.json.analysis.result, { status: 'recommendation_ready' });
  const analystView = await request(`/${submitted.json.id}`, { token: analyst });
  assert.deepEqual(snapshot.response, analystView.json.analysis.result);
  assert.deepEqual(requests[0], { payload: snapshot.request, persisted: true });
  assert.deepEqual(snapshot.request.metadata, { application: 'Portal', environment: 'Testing' });
  for (const sensitive of ['person@example.invalid', 'test-url-secret', 'test-bearer-secret', 'test password',
    '555-555-0123', '192.0.2.17', 'Private routing group', 'Sensitive impact note', submitted.json.createdBy]) {
    assert(!JSON.stringify(snapshot.request).includes(sensitive));
  }
  assert.equal(repository.listHistoricalReferences(snapshot.id)[0].rank, 1);
  assert.deepEqual((await request(`/${submitted.json.id}`)).json.analysis, submitted.json.analysis);
  assert.equal((await request(`/${submitted.json.id}/analysis`, { method: 'POST', token: other })).status, 404);
  assert.equal(requests.length, 1);
});

test('a FastAPI timeout or invalid response preserves the ticket and queues it for review', async (t) => {
  let calls = 0;
  const real = { AI_MODE: 'real', AI_TIMEOUT_MS: '25' };
  const { request, repository, analyst } = await setup(t, () => createAiService(real, createAiAdapter(real,
    async (_url, { signal }) => {
      calls += 1;
      if (calls === 1) await setTimeout(1000, undefined, { signal });
      return Response.json({ status: 'recommendation_ready' });
    })));

  const submitted = await request('', { method: 'POST', body: draft });
  assert.equal(submitted.status, 201);
  assert.equal(submitted.json.analysisStatus, 'needs_review');
  assert.equal(submitted.json.analysisErrorCode, 'AI_TIMEOUT');
  assert.equal(submitted.json.analysis, null);
  assert.equal(submitted.json.recommendedAt, null);
  const { id } = submitted.json;
  assert.equal(repository.getTicket(id).status, 'open');
  assert.equal(repository.getLatestAnalysis(id), undefined);
  assert.deepEqual(repository.listAudit(id)[0].details, { errorCode: 'AI_TIMEOUT' });
  const escalation = repository.listAudit(id).find(({ action }) => action === 'ai_escalation');
  assert.deepEqual(escalation.details, { reviewAction: 'human_review', errorCode: 'AI_TIMEOUT' });
  assert.equal(escalation.trace_id, submitted.json.traceId);

  const retry = await request(`/${id}/analysis`, { method: 'POST', token: analyst });
  assert.equal(retry.status, 502);
  assert.equal(retry.json.error.code, 'AI_INVALID_RESPONSE');
  const queue = await request('', { token: analyst });
  assert.equal(queue.json.items[0].analysisStatus, 'needs_review');
  assert.equal(queue.json.items[0].analysisErrorCode, 'AI_INVALID_RESPONSE');
  assert.equal(repository.getLatestAnalysis(id), undefined);
  assert.equal(calls, 2);
});

test('concurrent submissions and repeated analysis calls use one SQLite claim and one mock result', async (t) => {
  const mock = createAiAdapter(mockEnvironment);
  const called = Promise.withResolvers();
  const release = Promise.withResolvers();
  let calls = 0;
  const { request, repository, analyst } = await setup(t, () => createAiService(mockEnvironment, {
    async analyze(payload) {
      calls += 1;
      called.resolve(payload.ticketId);
      await release.promise;
      return mock.analyze(payload);
    },
  }));

  const submission = { method: 'POST', body: draft, key: 'submit-once' };
  const first = request('', submission);
  try {
    const id = await Promise.race([called.promise, first.then(() => assert.fail('Submission skipped the mock adapter'))]);
    const [replayed, duplicate] = await Promise.all([request('', submission),
      request(`/${id}/analysis`, { method: 'POST', token: analyst })]);
    assert.equal(replayed.status, 200);
    assert.equal(replayed.json.id, id);
    assert.equal(replayed.json.analysisStatus, 'in_progress');
    assert.equal(duplicate.status, 202);
    assert.equal(calls, 1);
    assert.equal((await request('', { ...submission, body: { ...draft, title: 'A different request' } })).status, 409);
  } finally {
    release.resolve();
  }

  const completed = await first;
  assert.equal(completed.status, 201);
  const { id, analysis } = completed.json;
  const cached = await request(`/${id}/analysis`, { method: 'POST' });
  assert.equal(cached.status, 200);
  assert.deepEqual(cached.json, analysis);
  assert.equal(calls, 1);
  assert.equal(repository.listAudit(id).filter(({ action }) => action === 'analysis_saved').length, 1);
});

test('a valid low-confidence mock result is saved for human review without a recommendation timestamp', async (t) => {
  const { request, repository, employeeId, analyst } = await setup(t, () => createAiService(mockEnvironment));
  const id = repository.createTicket({ ...draft, id: 'FIXTURE-NEEDS-REVIEW', createdBy: employeeId });
  const retry = await request(`/${id}/analysis`, { method: 'POST' });
  assert.equal(retry.status, 201);
  assert.equal(retry.json.fixture, 'SYNTHETIC_TEST_FIXTURE');
  assert.deepEqual(retry.json.result, { status: 'needs_review' });
  assert.equal(retry.json.recommendedAt, null);
  const detail = await request(`/${id}`);
  assert.equal(detail.json.analysisStatus, 'needs_review');
  assert.equal(detail.json.analysisErrorCode, null);
  assert.equal(detail.json.recommendedAt, null);
  const analystDetail = await request(`/${id}`, { token: analyst });
  assert.equal(analystDetail.json.analysis.result.review.action, 'clarify');
  const audit = await request(`/${id}/audit`, { token: analyst });
  const escalation = audit.json.items.find(({ action }) => action === 'ai_escalation');
  assert.deepEqual(escalation.details, { reviewAction: 'clarify' });
  assert.equal(escalation.traceId, detail.json.traceId);
  assert.equal(escalation.analysisVersion, retry.json.analysisVersion);
});

test('manual resolution clears a pending claim and discards a late mock result', async (t) => {
  const mock = createAiAdapter(mockEnvironment);
  const called = Promise.withResolvers();
  const release = Promise.withResolvers();
  const { request, repository, analyst, employeeId } = await setup(t, () => createAiService(mockEnvironment, {
    async analyze(payload) {
      called.resolve();
      await release.promise;
      return mock.analyze(payload);
    },
  }));

  const id = repository.createTicket({ ...draft, createdBy: employeeId });
  const analysis = request(`/${id}/analysis`, { method: 'POST' });
  try {
    await Promise.race([called.promise, analysis.then(() => assert.fail('Analysis skipped the mock adapter'))]);
    const resolution = await request(`/${id}/resolution`, {
      method: 'POST', token: analyst, body: { resolutionSummary: 'Resolved manually before the AI response.' },
    });
    assert.equal(resolution.status, 201);
  } finally {
    release.resolve();
  }
  assert.equal((await analysis).status, 409);
  assert.equal(repository.getTicket(id).status, 'resolved');
  assert.equal(repository.getLatestAnalysis(id), undefined);
  assert.equal(repository.getTicket(id).recommended_at, null);
});
