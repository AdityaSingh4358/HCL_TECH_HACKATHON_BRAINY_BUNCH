import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { setTimeout } from 'node:timers/promises';
import { test } from 'node:test';
import { AiServiceError, createAiAdapter } from '../src/ai/adapter.js';
import { analysisRequestSchema, analysisResponseSchema } from '../src/ai/schemas.js';

const ticket = {
  ticketId: 'DEMO-001',
  title: 'Account lockout',
  description: 'The demo user sees an account lockout message.',
};

test('the published wire examples match the JavaScript schemas', async () => {
  const doc = await readFile(new URL('../../docs/API_CONTRACT.md', import.meta.url), 'utf8');
  const examples = [...doc.matchAll(/```json\s+([\s\S]*?)```/g)].map((match) => JSON.parse(match[1]));
  assert.equal(examples.length, 3);
  analysisRequestSchema.parse(examples[0]);
  analysisResponseSchema.parse(examples[1]);
  analysisResponseSchema.parse(examples[2]);
});

test('mock requires explicit development or test and returns labelled fixtures without I/O', async () => {
  for (const NODE_ENV of ['production', 'staging', undefined]) {
    assert.throws(() => createAiAdapter({ AI_MODE: 'mock', NODE_ENV }), /requires NODE_ENV/);
  }

  for (const NODE_ENV of ['development', 'test']) {
    const mock = createAiAdapter({ AI_MODE: 'mock', NODE_ENV }, () => assert.fail('Mock attempted HTTP'));
    const ready = await mock.analyze(ticket);
    const review = await mock.analyze({ ...ticket, ticketId: 'FIXTURE-NEEDS-REVIEW' });
    assert.equal(ready.source, 'mock');
    assert.equal(ready.fixture, 'SYNTHETIC_TEST_FIXTURE');
    assert.equal(ready.result.status, 'recommendation_ready');
    assert.equal(review.fixture, 'SYNTHETIC_TEST_FIXTURE');
    assert.equal(review.result.status, 'needs_review');
    await assert.rejects(mock.analyze({ ...ticket, title: ' ' }), { name: 'ZodError' });
  }
});

test('real is the default and sends only a validated JSON request', async () => {
  const result = {
    status: 'needs_review', confidence: 0.3, classification: null, matches: [], recommendations: [],
    review: { action: 'human_review', reason: 'There is insufficient supporting evidence.' },
  };
  let requests = 0;
  const real = createAiAdapter({}, async (url, options) => {
    requests += 1;
    assert.equal(url.href, 'http://127.0.0.1:8000/analyze');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['Content-Type'], 'application/json');
    assert.deepEqual(JSON.parse(options.body), ticket);
    return Response.json(result);
  });

  await assert.rejects(real.analyze({ ...ticket, unexpected: true }), { name: 'ZodError' });
  assert.equal(requests, 0);
  assert.deepEqual(await real.analyze(ticket), { source: 'fastapi', result });
  assert.equal(requests, 1);
});

test('real upstream failures surface with status and code without a mock fallback', async () => {
  for (const [fetchImpl, code, status] of [
    [async () => { throw new TypeError('Connection refused'); }, 'AI_UNAVAILABLE', 502],
    [async () => Response.json({ detail: 'upstream failure' }, { status: 422 }), 'AI_UPSTREAM_ERROR', 502],
    [async () => new Response('not JSON'), 'AI_INVALID_RESPONSE', 502],
    [async () => Response.json({ status: 'recommendation_ready' }), 'AI_INVALID_RESPONSE', 502],
    [async (_url, { signal }) => setTimeout(2000, undefined, { signal }), 'AI_TIMEOUT', 504],
  ]) {
    const real = createAiAdapter({ AI_MODE: 'real', NODE_ENV: 'development', AI_TIMEOUT_MS: '50' }, fetchImpl);
    await assert.rejects(real.analyze(ticket), { name: AiServiceError.name, code, status });
  }
});
