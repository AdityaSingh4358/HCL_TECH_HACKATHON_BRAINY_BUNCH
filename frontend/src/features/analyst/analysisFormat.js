const percent = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 });
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

export const formatConfidence = (score) => Number.isFinite(score) ? percent.format(score) : '—';
export const formatTicketTimestamp = (value) => Number.isFinite(Date.parse(value)) ? dateTime.format(new Date(value)) : '—';

export const feedbackLabels = { useful: 'Useful', incorrect: 'Incorrect', unresolved: 'Unresolved' };
export const reviewActions = { human_review: 'Human review', clarify: 'Clarification requested', escalate: 'Escalation requested' };

export function hasSupportedRecommendations(result) {
  return result?.status === 'recommendation_ready' && Boolean(result.recommendations?.length) &&
    result.recommendations.every((item) => item.evidence?.length > 0);
}
