export class ApiError extends Error {
  constructor(message, status = 0, code = 'NETWORK_ERROR', details = []) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = Array.isArray(details) ? details : [];
  }
}

export async function requestApi(path, { token, method = 'GET', body, signal, idempotencyKey } = {}) {
  const headers = { Accept: 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey;

  let response;
  try {
    response = await fetch(`/api${path}`, { method, headers, signal, redirect: 'error',
      body: body === undefined ? undefined : JSON.stringify(body) });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError('Could not connect to ResolveIQ. Check your connection and try again.');
  }

  if (response.status === 204) return null;
  let payload;
  if (response.headers.get('content-type')?.includes('application/json')) {
    try { payload = await response.json(); } catch (error) {
      if (signal?.aborted) throw error;
    }
  }
  if (!response.ok) {
    throw new ApiError(payload?.error?.message ?? 'ResolveIQ could not complete the request.',
      response.status, payload?.error?.code ?? 'REQUEST_FAILED', payload?.error?.details);
  }
  if (payload === undefined) throw new ApiError('ResolveIQ returned an unexpected response.', response.status, 'INVALID_RESPONSE');
  return payload;
}
