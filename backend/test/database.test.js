import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openDatabase } from '../src/db/database.js';
import { createRepository } from '../src/db/repository.js';
import { seedSyntheticData } from '../src/db/seed.js';

const createdAt = '2026-01-01T09:00:00.000Z';
const analyzedAt = '2026-01-01T09:05:00.000Z';
const resolvedAt = '2026-01-01T09:15:00.000Z';
const request = { ticketId: 'T-1', title: 'Lockout', description: 'A fictional employee reported a lockout.' };
const match = { ticketId: 'HIST-1', title: 'Prior demo case', similarity: 0.8, reason: 'Same symptoms' };
const recommendation = { id: 'REC-1', title: 'Review the runbook', steps: ['Compare demo symptoms'],
  evidence: [{ sourceType: 'knowledge', sourceId: 'DEMO-KB-1', excerpt: 'Example note', rationale: 'Same service' }] };
const envelope = { source: 'fastapi', result: {
  status: 'recommendation_ready', confidence: 0.91,
  classification: { category: 'Access', confidence: 0.93, basis: 'Lockout reported', priority: 'P3' },
  matches: [match, { ...match, ticketId: 'HIST-2', similarity: 0.6 }], recommendations: [recommendation], review: null,
} };

function setup(t) {
  const database = openDatabase(':memory:');
  t.after(() => database.close());
  const repository = createRepository(database);
  const actor = repository.createUser({ email: 'demo@example.invalid', displayName: 'Demo', createdAt });
  const ticketId = repository.createTicket({ id: request.ticketId, createdBy: actor,
    title: request.title, description: request.description, createdAt });
  const analysis = { ticketId, requestedBy: actor, request, envelope, createdAt: analyzedAt };
  return { database, repository, actor, ticketId, analysis };
}

test('initialization creates application and session tables, enforces foreign keys, and installs indexes', (t) => {
  const { database, repository } = setup(t);
  assert.equal(database.pragma('user_version', { simple: true }), 5);
  assert.equal(database.pragma('foreign_keys', { simple: true }), 1);
  assert.equal(database.prepare("SELECT count(*) AS count FROM sqlite_schema WHERE type='table'").get().count, 8);
  assert(database.pragma('index_list(tickets)').some(({ name }) => name === 'tickets_status_created_idx'));
  assert.throws(() => repository.createTicket({ createdBy: 'missing', title: 'Demo', description: 'Demo' }),
    { code: 'SQLITE_CONSTRAINT_FOREIGNKEY' });
  assert.throws(() => repository.createUser({ email: 'DEMO@example.invalid', displayName: 'Duplicate' }),
    { code: 'SQLITE_CONSTRAINT_UNIQUE' });
  assert.deepEqual(database.pragma('foreign_key_check'), []);
});

test('ticket values are bound and UTC timestamps and status changes persist', (t) => {
  const { repository, actor } = setup(t);
  const title = "Demo'); DROP TABLE tickets; --";
  const id = repository.createTicket({ createdBy: actor, title, description: 'Demo', symptoms: ['Warning'],
    metadata: { region: 'sample' }, application: 'Portal', environment: 'Demo', assignmentGroup: 'IT', createdAt });
  const row = repository.getTicket(id);
  assert.equal(row.title, title);
  assert.deepEqual(row.symptoms, ['Warning']);
  assert.deepEqual(row.metadata, { region: 'sample' });
  assert.equal(row.assignment_group, 'IT');
  assert.equal(row.created_at, createdAt);
  assert.throws(() => repository.createTicket({ createdBy: actor, title, description: 'Demo',
    createdAt: '2026-01-01T09:00:00.000+00:00' }), { code: 'SQLITE_CONSTRAINT_CHECK' });
  repository.updateTicketStatus({ ticketId: id, actorId: actor, status: 'in_progress', createdAt: analyzedAt });
  assert.equal(repository.getTicket(id).status, 'in_progress');
  assert.equal(repository.listAudit(id)[0].action, 'status_changed');
});

test('analysis snapshots preserve evidence, scores, historical ranking, and the first recommendation time', (t) => {
  const { database, repository, ticketId, analysis } = setup(t);
  const id = repository.saveAnalysis(analysis);
  const snapshot = repository.getAnalysis(id);
  assert.deepEqual(snapshot.request, request);
  assert.deepEqual(snapshot.response, envelope.result);
  assert.equal(snapshot.confidence, 0.91);
  assert.equal(snapshot.classification_confidence, 0.93);
  assert.equal(snapshot.recommended_at, analyzedAt);
  assert.deepEqual(repository.listHistoricalReferences(id).map((item) => [item.historical_ticket_id, item.rank]),
    [['HIST-1', 1], ['HIST-2', 2]]);
  assert.equal(repository.getTicket(ticketId).priority, 'P3');
  assert.equal(repository.getTicket(ticketId).category, 'Access');
  assert.throws(() => database.prepare('UPDATE ai_analyses SET confidence = ? WHERE id = ?').run(2, id),
    { code: 'SQLITE_CONSTRAINT_CHECK' });

  const laterId = repository.saveAnalysis({ ...analysis, createdAt: '2026-01-01T09:06:00.000Z' });
  assert.equal(snapshot.version, 1);
  assert.equal(repository.getAnalysis(laterId).version, 2);
  assert.equal(repository.getTicket(ticketId).recommended_at, analyzedAt);
  assert.equal(repository.getAnalysis(laterId).recommended_at, '2026-01-01T09:06:00.000Z');
});

test('analyst feedback belongs to the selected analysis version and writes audit history', (t) => {
  const { database, repository, actor, ticketId, analysis } = setup(t);
  const analysisId = repository.saveAnalysis(analysis);
  const feedback = { ticketId, analysisId, analystId: actor, targetType: 'recommendation',
    targetId: recommendation.id, decision: 'useful', createdAt: analyzedAt };
  assert.throws(() => repository.recordFeedback({ ...feedback, targetId: 'unrelated' }), /does not belong/);
  assert.throws(() => repository.recordFeedback({ ...feedback, ticketId: 'other' }), /does not belong/);
  const id = repository.recordFeedback(feedback);
  const laterId = repository.saveAnalysis({ ...analysis, createdAt: '2026-01-01T09:06:00.000Z' });
  const row = repository.listFeedback(analysisId)[0];
  assert.deepEqual([row.id, row.ticket_id, row.analysis_version], [id, ticketId, 1]);
  assert.equal(repository.getAnalysis(laterId).version, 2);
  assert.throws(() => database.prepare('UPDATE analyst_feedback SET analysis_version = 2 WHERE id = ?').run(id),
    { code: 'SQLITE_CONSTRAINT_FOREIGNKEY' });
  const event = repository.listAudit(ticketId).find(({ action }) => action === 'feedback_recorded');
  assert.equal(event.details.decision, 'useful');
  assert.equal(event.trace_id, repository.getTicket(ticketId).trace_id);
  assert.equal(event.analysis_version, 1);
});

test('manual and AI-assisted resolutions record UTC time and enforce valid ownership and ordering', (t) => {
  const { repository, actor, ticketId, analysis } = setup(t);
  const analysisId = repository.saveAnalysis(analysis);
  const manual = repository.createTicket({ createdBy: actor, title: 'Demo', description: 'Demo', createdAt });
  const resolution = { ticketId, resolvedBy: actor, summary: 'Demo resolved', resolvedAt };
  assert.throws(() => repository.recordResolution({ ...resolution, resolvedAt: createdAt }), /Timestamp precedes/);
  assert.throws(() => repository.recordResolution({ ...resolution, ticketId: manual, mode: 'ai_assisted', analysisId }),
    /requires a ready recommendation/);
  assert.throws(() => repository.recordResolution({ ...resolution, analysisId }), { code: 'SQLITE_CONSTRAINT_CHECK' });
  repository.recordResolution({ ...resolution, ticketId: manual });
  repository.recordResolution({ ...resolution, mode: 'ai_assisted', analysisId });
  assert.equal(repository.getResolution(manual).mode, 'manual');
  assert.equal(repository.getResolution(ticketId).analysis_id, analysisId);
  assert.deepEqual([repository.getTicket(ticketId).status, repository.getTicket(ticketId).resolved_at], ['resolved', resolvedAt]);
  assert.equal(repository.listAudit(ticketId)[0].action, 'ticket_resolved');
  assert.throws(() => repository.recordResolution(resolution), /already resolved/);
});

test('a review result records no recommendation time and cannot support an assisted resolution', (t) => {
  const { repository, actor, ticketId, analysis } = setup(t);
  const id = repository.saveAnalysis({ ...analysis, envelope: { source: 'mock', fixture: 'SYNTHETIC_TEST_FIXTURE', result: {
    status: 'needs_review', confidence: 0.2, classification: null, matches: [], recommendations: [],
    review: { action: 'clarify', reason: 'Missing context' },
  } } });
  assert.equal(repository.getAnalysis(id).fixture_label, 'SYNTHETIC_TEST_FIXTURE');
  assert.equal(repository.getAnalysis(id).recommended_at, null);
  assert.equal(repository.getTicket(ticketId).recommended_at, null);
  assert.throws(() => repository.recordResolution({ ticketId, resolvedBy: actor, mode: 'ai_assisted',
    analysisId: id, summary: 'Demo', resolvedAt }), /requires a ready recommendation/);
});

test('a failed audit write rolls back the analysis, references, and ticket changes', (t) => {
  const { database, repository, ticketId, analysis } = setup(t);
  database.exec(`CREATE TRIGGER fail_analysis_audit BEFORE INSERT ON audit_logs
    WHEN NEW.action = 'analysis_saved' BEGIN SELECT RAISE(ABORT, 'test audit failure'); END`);
  assert.throws(() => repository.saveAnalysis({ ...analysis, id: 'ANALYSIS-ROLLBACK' }), /test audit failure/);
  assert.equal(repository.getAnalysis('ANALYSIS-ROLLBACK'), undefined);
  assert.deepEqual(repository.listHistoricalReferences('ANALYSIS-ROLLBACK'), []);
  assert.equal(repository.getTicket(ticketId).recommended_at, null);
  assert.equal(repository.listAudit(ticketId).length, 1);
});

test('synthetic seeding is repeatable and includes both resolution modes', (t) => {
  const database = openDatabase(':memory:');
  t.after(() => database.close());
  assert.equal(seedSyntheticData(database), true);
  assert.equal(seedSyntheticData(database), false);
  assert.equal(database.prepare('SELECT count(*) AS count FROM tickets WHERE is_synthetic = 1').get().count, 3);
  assert.equal(database.prepare('SELECT is_active FROM users').get().is_active, 0);
  assert.deepEqual(database.prepare('SELECT mode FROM resolution_records ORDER BY mode').pluck().all(), ['ai_assisted', 'manual']);
  assert.deepEqual(database.pragma('foreign_key_check'), []);
});
