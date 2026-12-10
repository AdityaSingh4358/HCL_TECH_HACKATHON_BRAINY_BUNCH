import { readAiConfig } from '../config/ai.js';
import { analysisRequestSchema, analysisResponseSchema } from './schemas.js';

const recommendationFixture = {
  status: 'recommendation_ready',
  confidence: 0.91,
  classification: {
    category: 'Access',
    subcategory: 'Account lockout',
    priority: 'P3',
    confidence: 0.94,
    basis: 'The synthetic ticket describes a lockout after repeated sign-in failures.',
  },
  matches: [{
    ticketId: 'FIXTURE-HIST-001',
    title: 'Synthetic account lockout case',
    similarity: 0.89,
    reason: 'The synthetic case has the same symptoms and affected service.',
  }],
  recommendations: [{
    id: 'FIXTURE-REC-001',
    title: 'Review the account lockout runbook',
    steps: ['Check the approved runbook for the next analyst review step.'],
    evidence: [{
      sourceType: 'ticket',
      sourceId: 'FIXTURE-HIST-001',
      excerpt: 'The analyst confirmed the lockout state before following the runbook.',
      rationale: 'The synthetic case shows the verification step for this symptom.',
    }],
  }],
  review: null,
};

const reviewFixture = {
  status: 'needs_review',
  confidence: 0.25,
  classification: null,
  matches: [],
  recommendations: [],
  review: {
    action: 'clarify',
    reason: 'For this synthetic fixture, ask for the affected service and the error message.',
  },
};

export class AiServiceError extends Error {
  constructor(code, status, message) {
    super(message);
    this.name = 'AiServiceError';
    this.code = code;
    this.status = status;
  }
}

export function createAiAdapter(environment = process.env, fetchImpl = globalThis.fetch) {
  const { aiMode, aiServiceUrl, aiTimeoutMs } = readAiConfig(environment);

  if (aiMode === 'mock') {
    return {
      async analyze(ticket) {
        const { ticketId } = analysisRequestSchema.parse(ticket);
        const fixture = ticketId === 'FIXTURE-NEEDS-REVIEW' ? reviewFixture : recommendationFixture;
        return {
          source: 'mock',
          fixture: 'SYNTHETIC_TEST_FIXTURE',
          result: analysisResponseSchema.parse(fixture),
        };
      },
    };
  }

  const endpoint = new URL('analyze', aiServiceUrl.endsWith('/') ? aiServiceUrl : `${aiServiceUrl}/`);

  return {
    async analyze(ticket) {
      const payload = analysisRequestSchema.parse(ticket);
      const signal = AbortSignal.timeout(aiTimeoutMs);
      try {
        const response = await fetchImpl(endpoint, {
          method: 'POST',
          headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          redirect: 'error',
          signal,
        });
        if (response.status !== 200) {
          response.body?.cancel().catch(() => {});
          throw new AiServiceError('AI_UPSTREAM_ERROR', 502, 'FastAPI rejected the analysis request.');
        }

        const result = analysisResponseSchema.safeParse(await response.json());
        if (!result.success) {
          throw new AiServiceError('AI_INVALID_RESPONSE', 502, 'FastAPI returned an invalid analysis result.');
        }
        return { source: 'fastapi', result: result.data };
      } catch (error) {
        if (signal.aborted) {
          throw new AiServiceError('AI_TIMEOUT', 504, 'FastAPI analysis timed out.');
        }
        if (error instanceof AiServiceError) throw error;
        if (error instanceof SyntaxError) {
          throw new AiServiceError('AI_INVALID_RESPONSE', 502, 'FastAPI returned malformed JSON.');
        }
        throw new AiServiceError('AI_UNAVAILABLE', 502, 'FastAPI analysis could not be reached.');
      }
    },
  };
}
