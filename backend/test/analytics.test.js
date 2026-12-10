import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createAnalytics, summarizeMttr } from '../src/db/analytics.js';
import { openDatabase } from '../src/db/database.js';
import { createRepository } from '../src/db/repository.js';
import { seedSyntheticData } from '../src/db/seed.js';

const createdAt = '2026-01-10T09:00:00.000Z';
const recommendedAt = '2026-01-10T09:01:00.000Z';
const draft = { title: 'Synthetic analytics test', description: 'Fixed timestamps for the test.' };
const ready = { status: 'recommendation_ready', confidence: 0.8,
  classification: { category: 'Access', priority: 'P2', confidence: 0.9, basis: 'Test classification.' },
  matches: [], recommendations: [{ id: 'REC', title: 'Review access', steps: ['Review the record.'], evidence: [
    { sourceType: 'knowledge', sourceId: 'KB', excerpt: 'Test excerpt.', rationale: 'Test evidence.' },
  ] }], review: null };
const needsReview = { status: 'needs_review', confidence: 0.2, classification: null, matches: [], recommendations: [],
  review: { action: 'human_review', reason: 'Test review path.' } };

function setup(t) {
  const database = openDatabase(':memory:');
  t.after(() => database.close());
  const repository = createRepository(database);
  const id = repository.createUser({ email: 'analytics@example.invalid', displayName: 'Analyst', role: 'analyst' });
  const analyst = { id, role: 'analyst', assignment_group: 'Demo service desk' };

  return {
    database, repository, analyst, analytics: createAnalytics(database),
    ticket: (fields = {}) => repository.createTicket({ ...draft, createdBy: id, createdAt, ...fields }),
    analyze(ticketId, { result = ready, source = 'fastapi', latencyMs = null } = {}) {
      const envelope = { source, result, ...(source === 'mock' && { fixture: 'SYNTHETIC_TEST_FIXTURE' }) };
      return repository.saveAnalysis({ ticketId, requestedBy: id, request: { ...draft, ticketId }, envelope,
        createdAt: recommendedAt, latencyMs });
    },
    resolve(ticketId, resolvedAt, analysisId) {
      repository.recordResolution({ ticketId, resolvedBy: id, summary: 'Test resolution.', resolvedAt,
        ...(analysisId && { mode: 'ai_assisted', analysisId }) });
    },
  };
}

test('MTTR reduction handles empty cohorts, zero baseline, and slower AI-assisted resolution', () => {
  const manual = { mode: 'manual', sampleSize: 2, meanMs: 120000 };
  const assisted = { mode: 'ai_assisted', sampleSize: 3, meanMs: 60000 };
  assert.deepEqual(summarizeMttr([]), { manual: { sampleSize: 0, meanSeconds: null },
    aiAssisted: { sampleSize: 0, meanSeconds: null }, reductionPercentage: null });
  assert.equal(summarizeMttr([manual]).reductionPercentage, null);
  assert.equal(summarizeMttr([{ ...manual, meanMs: 0 }, assisted]).reductionPercentage, null);
  assert.equal(summarizeMttr([manual, { ...assisted, meanMs: 0 }]).reductionPercentage, 100);
  assert.equal(summarizeMttr([manual, assisted]).reductionPercentage, 50);
  assert.equal(summarizeMttr([manual, { ...assisted, meanMs: 180000 }]).reductionPercentage, -50);
});

test('analytics use ticket resolution time, per-event sample sizes, and measured AI latency', (t) => {
  const { repository, analytics, analyst, ticket, analyze, resolve } = setup(t);
  resolve(ticket({ category: 'Configuration', priority: 'P3' }), '2026-01-10T09:20:00.250Z');
  resolve(ticket(), '2026-01-10T09:39:59.750Z');
  const assisted = ticket();
  const analysisId = analyze(assisted, { latencyMs: 100 });
  resolve(assisted, '2026-01-10T09:15:00.000Z', analysisId);
  const open = ticket();
  analyze(open, { latencyMs: 300, result: needsReview });
  analyze(ticket());
  repository.recordFeedback({ ticketId: assisted, analysisId, analystId: analyst.id, targetType: 'recommendation',
    targetId: 'REC', decision: 'useful', createdAt: recommendedAt });
  const outside = ticket({ assignmentGroup: 'Other group' });
  resolve(outside, '2026-01-10T09:05:00.000Z');

  const summary = analytics.summary(analyst);
  assert.deepEqual(summary.mttr, { manual: { sampleSize: 2, meanSeconds: 1800 },
    aiAssisted: { sampleSize: 1, meanSeconds: 900 }, reductionPercentage: 50 });
  assert.deepEqual([summary.totalTickets, summary.openTickets, summary.resolvedTickets, summary.escalatedTickets], [5, 2, 3, 1]);
  assert.deepEqual(summary.aiLatency, { sampleSize: 2, averageMs: 200 });
  assert.deepEqual(summary.feedback, { sampleSize: 1, useful: 1, incorrect: 0, unresolved: 0 });
  assert.deepEqual(summary.categoryDistribution, [{ category: null, count: 2 }, { category: 'Access', count: 2 },
    { category: 'Configuration', count: 1 }]);
  assert.deepEqual(summary.priorityDistribution, [{ priority: null, count: 2 }, { priority: 'P2', count: 2 },
    { priority: 'P3', count: 1 }]);

  const period = analytics.summary(analyst, { from: '2026-01-10T09:15:00.000Z', to: '2026-01-10T09:20:00.250Z' });
  assert.equal(period.totalTickets, 0);
  assert.equal(period.mttr.aiAssisted.meanSeconds, 900);
  assert.equal(period.mttr.manual.sampleSize, 0);
  assert.deepEqual(period.aiLatency, { sampleSize: 0, averageMs: null });
});

test('MTTR omits unresolved tickets, missing resolution records, and negative durations', (t) => {
  const { database, analytics, analyst, ticket, resolve } = setup(t);
  ticket();
  const missing = ticket();
  database.prepare("UPDATE tickets SET status = 'resolved' WHERE id = ?").run(missing);
  const corrupt = ticket();
  resolve(corrupt, '2026-01-10T09:05:00.000Z');
  database.prepare('UPDATE resolution_records SET resolved_at = ? WHERE ticket_id = ?').run('2026-01-10T08:00:00.000Z', corrupt);
  resolve(ticket(), createdAt);

  const result = analytics.mttr(analyst);
  assert.deepEqual(result.manual, { sampleSize: 1, meanSeconds: 0 });
  assert.deepEqual(result.aiAssisted, { sampleSize: 0, meanSeconds: null });
  assert.equal(result.reductionPercentage, null);
});

test('simulated seed and mock-backed tickets are excluded from measured analytics', (t) => {
  const { database, analytics, analyst, ticket, analyze, resolve } = setup(t);
  seedSyntheticData(database);
  const mock = ticket();
  resolve(mock, '2026-01-10T09:20:00.000Z', analyze(mock, { source: 'mock', latencyMs: 99 }));
  const measured = analytics.summary(analyst);
  assert.equal(measured.isSimulated, false);
  assert.equal(measured.totalTickets, 0);
  assert.deepEqual(measured.mttr.manual, { sampleSize: 0, meanSeconds: null });
  const demo = analytics.summary(analyst, { dataset: 'demo' });
  assert.equal(demo.label, 'Simulated demonstration data');
  assert.equal(demo.isSimulated, true);
  assert.equal(demo.totalTickets, 4);
  assert.deepEqual(demo.mttr.manual, { sampleSize: 1, meanSeconds: 3600 });
  assert.deepEqual(demo.mttr.aiAssisted, { sampleSize: 2, meanSeconds: 1200 });
  assert.deepEqual(demo.aiLatency, { sampleSize: 0, averageMs: null });
});
