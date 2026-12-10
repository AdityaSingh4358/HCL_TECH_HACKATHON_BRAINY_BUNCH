import { createRepository } from './repository.js';

const analystId = 'SYNTHETIC-USER-001';
const createdAt = '2026-01-01T09:00:00.000Z';
const request = {
  ticketId: 'SYNTHETIC-TICKET-ASSISTED',
  title: '[Synthetic] Demo portal account locked',
  description: 'A fictional reporter saw a lockout message after repeated failed sign-ins.',
  affectedService: 'Demo identity service',
  symptoms: ['Account locked message'],
  metadata: { application: 'Demo portal', assignmentGroup: 'Demo service desk', environment: 'Training' },
};
const result = {
  status: 'recommendation_ready',
  confidence: 0.9,
  classification: { category: 'Access', subcategory: 'Account lockout', priority: 'P3', confidence: 0.95,
    basis: 'The fictional report contains a lockout message and repeated sign-in failures.' },
  matches: [{ ticketId: 'SYNTHETIC-HISTORY-001', title: '[Synthetic] Prior account lockout', similarity: 0.89,
    reason: 'The demo reports describe the same error and affected application.' }],
  recommendations: [{ id: 'SYNTHETIC-RECOMMENDATION-001', title: 'Consult the demo access runbook',
    steps: ['Compare the reported symptom with the demo runbook.'],
    evidence: [{ sourceType: 'ticket', sourceId: 'SYNTHETIC-HISTORY-001',
      excerpt: 'The analyst checked the recorded account state in the demo.',
      rationale: 'This synthetic case documents the same verification step.' }] }],
  review: null,
};

export function seedSyntheticData(database) {
  const repository = createRepository(database);
  const alreadySeeded = database.prepare('SELECT id FROM users WHERE id = ?');

  return database.transaction(() => {
    if (alreadySeeded.get(analystId)) return false;

    repository.createUser({ id: analystId, email: 'synthetic-analyst@example.invalid',
      displayName: '[Synthetic] Demo analyst', isActive: false, createdAt });

    const assisted = repository.createTicket({ id: request.ticketId, createdBy: analystId,
      title: request.title, description: request.description, affectedService: request.affectedService,
      symptoms: request.symptoms, ...request.metadata, isSynthetic: true, createdAt });
    const analysisId = repository.saveAnalysis({ id: 'SYNTHETIC-ANALYSIS-001', ticketId: assisted,
      requestedBy: analystId, request, envelope: { source: 'mock', fixture: 'SYNTHETIC_TEST_FIXTURE', result },
      createdAt: '2026-01-01T09:05:00.000Z' });
    repository.recordFeedback({ id: 'SYNTHETIC-FEEDBACK-001', ticketId: assisted, analystId, analysisId,
      targetId: result.recommendations[0].id, targetType: 'recommendation', decision: 'useful',
      comment: '[Synthetic] Feedback example', createdAt: '2026-01-01T09:10:00.000Z' });
    repository.recordResolution({ id: 'SYNTHETIC-RESOLUTION-ASSISTED', ticketId: assisted, resolvedBy: analystId,
      mode: 'ai_assisted', analysisId, summary: '[Synthetic] Analyst followed the demo runbook.',
      resolvedAt: '2026-01-01T09:20:00.000Z' });

    const manual = repository.createTicket({ id: 'SYNTHETIC-TICKET-MANUAL', createdBy: analystId,
      title: '[Synthetic] Incorrect demo settings', description: 'A fictional workstation has an incorrect demo preference.',
      application: 'Demo controls', category: 'Configuration', priority: 'P4', isSynthetic: true, createdAt });
    repository.recordResolution({ id: 'SYNTHETIC-RESOLUTION-MANUAL', ticketId: manual, resolvedBy: analystId,
      summary: '[Synthetic] Analyst recorded the corrected training setting.', resolvedAt: '2026-01-01T10:00:00.000Z' });

    repository.createTicket({ id: 'SYNTHETIC-TICKET-OPEN', createdBy: analystId,
      title: '[Synthetic] Demo application error', description: 'A fictional application displays a generic error.',
      isSynthetic: true, createdAt });
    return true;
  }).immediate();
}
