import { z } from 'zod';

const text = z.string().regex(/\S/u, 'Expected non-blank text.');
const score = z.number().min(0).max(1);

export const analysisRequestSchema = z.strictObject({
  ticketId: text,
  title: text,
  description: text,
  symptoms: z.array(text).optional(),
  affectedService: text.optional(),
  metadata: z.strictObject({
    application: text.optional(),
    assignmentGroup: text.optional(),
    environment: text.optional(),
  }).optional(),
});

const classification = z.strictObject({
  category: text,
  subcategory: text.optional(),
  priority: text.optional(),
  intent: text.optional(),
  confidence: score,
  basis: text,
});

const match = z.strictObject({
  ticketId: text,
  title: text,
  similarity: score,
  reason: text,
});

const rankedMatches = z.array(match).refine(
  (matches) => matches.every((match, index) => index === 0 || matches[index - 1].similarity >= match.similarity),
  'Matches must be ranked by descending similarity.',
);

const evidence = z.strictObject({
  sourceType: z.enum(['ticket', 'knowledge']),
  sourceId: text,
  excerpt: text,
  rationale: text,
});

const recommendation = z.strictObject({
  id: text,
  title: text,
  steps: z.array(text).min(1),
  evidence: z.array(evidence).min(1),
});

const review = z.strictObject({
  action: z.enum(['human_review', 'clarify', 'escalate']),
  reason: text,
});

export const analysisResponseSchema = z.discriminatedUnion('status', [
  z.strictObject({
    status: z.literal('recommendation_ready'),
    confidence: score,
    classification,
    matches: rankedMatches,
    recommendations: z.array(recommendation).min(1),
    review: z.null(),
  }),
  z.strictObject({
    status: z.literal('needs_review'),
    confidence: score,
    classification: classification.nullable(),
    matches: rankedMatches,
    recommendations: z.tuple([]),
    review,
  }),
]);
