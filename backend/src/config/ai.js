export function readAiConfig(environment = process.env) {
  const aiMode = environment.AI_MODE ?? 'real';
  if (aiMode !== 'real' && aiMode !== 'mock') {
    throw new Error('AI_MODE must be real or mock.');
  }
  if (aiMode === 'mock' && !['development', 'test'].includes(environment.NODE_ENV)) {
    throw new Error('AI_MODE=mock requires NODE_ENV=development or NODE_ENV=test.');
  }

  const aiServiceUrl = new URL(environment.AI_SERVICE_URL ?? 'http://127.0.0.1:8000');
  if (!['http:', 'https:'].includes(aiServiceUrl.protocol) || aiServiceUrl.username ||
      aiServiceUrl.password || aiServiceUrl.search || aiServiceUrl.hash) {
    throw new Error('AI_SERVICE_URL must be an HTTP(S) base URL without credentials, query, or fragment.');
  }

  const aiTimeoutMs = Number(environment.AI_TIMEOUT_MS ?? 30_000);
  if (!Number.isInteger(aiTimeoutMs) || aiTimeoutMs < 1 || aiTimeoutMs > 120_000) {
    throw new Error('AI_TIMEOUT_MS must be an integer between 1 and 120000.');
  }

  return { aiMode, aiServiceUrl: aiServiceUrl.href, aiTimeoutMs };
}
