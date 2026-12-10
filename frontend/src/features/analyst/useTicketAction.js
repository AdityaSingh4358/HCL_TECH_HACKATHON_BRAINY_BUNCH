import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../auth/AuthProvider.jsx';

export function useTicketAction() {
  const { request } = useAuth();
  const operation = useRef(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => () => operation.current?.abort(), []);

  async function run(path, options, onSuccess) {
    if (operation.current) return;
    const controller = new AbortController();
    operation.current = controller;
    setError('');
    setPending(true);
    try {
      const response = await request(path, { ...options, signal: controller.signal });
      if (!controller.signal.aborted) onSuccess(response);
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      operation.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return { run, pending, error };
}
