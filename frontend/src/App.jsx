import SystemStatus from './features/system-status/SystemStatus.jsx';

export default function App() {
  return (
    <main className="mx-auto max-w-2xl px-6 py-16 sm:py-24">
      <h1 className="text-4xl font-semibold tracking-tight">ResolveIQ</h1>
      <p className="mt-3 text-lg text-slate-400">
        Intelligent IT Ticket Analysis and Resolution Assistant
      </p>
      <SystemStatus />
    </main>
  );
}
