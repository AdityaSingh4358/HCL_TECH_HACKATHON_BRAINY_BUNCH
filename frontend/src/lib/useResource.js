import { useEffect, useState } from 'react';

export function useResource(load) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setResult({ load, attempt, data }); },
      (error) => { if (!controller.signal.aborted) setResult({ load, attempt, error }); },
    );
    return () => controller.abort();
  }, [load, attempt]);

  const retry = () => setAttempt((previous) => previous + 1);
  if (result?.load !== load || result.attempt !== attempt) return { status: 'loading', retry };
  if (result.error) return { status: 'error', error: result.error, retry };
  return { status: 'ready', data: result.data, retry };
}
