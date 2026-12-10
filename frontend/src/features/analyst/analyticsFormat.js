export const formatCount = new Intl.NumberFormat().format;
const formatValue = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format;

export function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  if (seconds >= 86400) return `${formatValue(seconds / 86400)} d`;
  if (seconds >= 3600) return `${formatValue(seconds / 3600)} hr`;
  if (seconds >= 60) return `${formatValue(seconds / 60)} min`;
  return `${formatValue(seconds)} sec`;
}

export const formatLatency = (value) => Number.isFinite(value) ? `${formatValue(value)} ms` : '—';
export const formatReduction = (value) => Number.isFinite(value) ? `${formatValue(value)}%` : '—';

export function nextUtcDay(value) {
  const date = new Date(`${value}T00:00:00.000Z`);
  if (!Number.isFinite(date.getTime())) return value;
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().split('T')[0];
}
