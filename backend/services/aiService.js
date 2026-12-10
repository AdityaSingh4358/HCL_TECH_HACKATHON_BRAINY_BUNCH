import { performance } from 'node:perf_hooks';
import { AiServiceError, createAiAdapter } from '../src/ai/adapter.js';
import { readAiConfig } from '../src/config/ai.js';

function redact(text) {
  return text
    .replace(/\b(?:authorization|cookie|set-cookie)\s*:[^\r\n]*/gi, '[redacted header]')
    .replace(/\b(?:https?|ftp):\/\/[^\s<>"']+/gi, '[redacted URL]')
    .replace(/\b(?:bearer|basic)\s+[a-z0-9._~+/=-]+/gi, '[redacted credentials]')
    .replace(/\b(?:password|passwd|pwd|token|secret|session[_ -]?id|(?:api|access|refresh|secret)[_ -]?(?:key|token)|client[_ -]?secret)\s*[:=]\s*(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;]+)/gi, '[redacted credentials]')
    .replace(/[a-z0-9.!#$%&'*+/=?^_\x60{|}~-]+@[a-z0-9.-]+\.[a-z]{2,}/gi, '[redacted email]')
    .replace(/\b(?:\d{1,3}\.){3}\d{1,3}\b/g, '[redacted IP]')
    .replace(/(?:\+\d{1,3}[ -]?)?(?:\(\d{3}\)|\b\d{3})[ -]\d{3}[ -]\d{4}\b/g, '[redacted phone]');
}

export function createAiService(environment = process.env, adapter = createAiAdapter(environment)) {
  const { aiTimeoutMs } = readAiConfig(environment);

  return {
    timeoutMs: aiTimeoutMs,
    async analyzeTicket(ticket) {
      const request = { ticketId: ticket.id, title: redact(ticket.title), description: redact(ticket.description) };
      const symptoms = ticket.symptoms.filter((symptom) => typeof symptom === 'string' && symptom.trim());
      if (symptoms.length) request.symptoms = symptoms.map(redact);
      if (ticket.affected_service?.trim()) request.affectedService = redact(ticket.affected_service);

      const metadata = {};
      if (ticket.application?.trim()) metadata.application = redact(ticket.application);
      if (ticket.environment?.trim()) metadata.environment = redact(ticket.environment);
      if (Object.keys(metadata).length) request.metadata = metadata;

      try {
        const startedAt = performance.now();
        const envelope = await adapter.analyze(request);
        return { request, envelope, latencyMs: envelope.source === 'fastapi' ? performance.now() - startedAt : null };
      } catch (error) {
        if (error instanceof AiServiceError) throw error;
        throw new AiServiceError('AI_UNAVAILABLE', 502, 'AI analysis could not be completed.');
      }
    },
  };
}
