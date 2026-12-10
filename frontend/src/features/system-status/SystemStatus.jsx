import { useEffect, useState } from 'react';

export default function SystemStatus() {
  const [status, setStatus] = useState('Checking the Express API and SQLite…');

  useEffect(() => {
    const controller = new AbortController();

    async function checkReadiness() {
      try {
        const response = await fetch('/api/health/ready', { signal: controller.signal });
        const result = await response.json();

        if (!response.ok || result.status !== 'ready') {
          setStatus('Express API or SQLite is unavailable.');
          return;
        }

        setStatus('Express API and SQLite are ready.');
      } catch {
        if (!controller.signal.aborted) {
          setStatus('Could not reach the Express API.');
        }
      }
    }

    checkReadiness();
    return () => controller.abort();
  }, []);

  return (
    <section aria-labelledby="status-heading" className="mt-8 rounded-xl border border-slate-800 bg-slate-900 p-5">
      <h2 id="status-heading" className="font-medium">Application status</h2>
      <p role="status" className="mt-2 text-sm text-slate-300">{status}</p>
    </section>
  );
}
