import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Outlet, Route, Routes } from 'react-router';
import { Brand, Button, Loading, Notice } from './components/ui.jsx';
import WorkspaceLayout, { ticketHome } from './components/WorkspaceLayout.jsx';
import AnalystDashboard from './features/analyst/AnalystDashboard.jsx';
import { AuthProvider, useAuth } from './features/auth/AuthProvider.jsx';
import LoginPage from './features/auth/LoginPage.jsx';
import SystemStatus from './features/system-status/SystemStatus.jsx';
import { TicketDetailPage, TicketListPage } from './features/tickets/TicketPages.jsx';
import NewTicketPage from './features/tickets/NewTicketPage.jsx';

const AnalyticsDashboard = lazy(() => import('./features/analyst/AnalyticsDashboard.jsx'));

function HomeRedirect() {
  const { user } = useAuth();
  return <Navigate to={user ? ticketHome(user.role) : '/login'} replace />;
}

function RoleGate({ role }) {
  const { user } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  return user.role === role ? <Outlet /> : <Navigate to={ticketHome(user.role)} replace />;
}

function AppRoutes() {
  const { status, user, error, retrySession, abandonSession } = useAuth();
  if (status === 'checking' || status === 'error') {
    return (
      <main className="session-screen"><div className="surface surface-body">
        <Brand />
        {status === 'checking' ? <Loading>Checking your session…</Loading> : <>
          <Notice title="Could not verify your session">{error.message}</Notice>
          <div className="session-actions"><Button onClick={retrySession}>Try again</Button>
            <Button variant="secondary" onClick={abandonSession}>Back to sign in</Button></div>
        </>}
      </div></main>
    );
  }

  return (
    <Routes>
      <Route path="/login" element={user ? <HomeRedirect /> : <LoginPage />} />
      {['employee', 'analyst'].map((role) => (
        <Route key={role} element={<RoleGate role={role} />}>
          <Route path={role} element={<WorkspaceLayout />}>
            <Route index element={<Navigate to="tickets" replace />} />
            <Route path="tickets" element={role === 'analyst' ? <AnalystDashboard /> : <TicketListPage />} />
            {role === 'employee' && <Route path="tickets/new" element={<NewTicketPage />} />}
            {role === 'analyst' && <Route path="analytics" element={<Suspense fallback={<Loading>Loading analytics…</Loading>}>
              <AnalyticsDashboard />
            </Suspense>} />}
            <Route path="tickets/:ticketId" element={<TicketDetailPage />} />
            <Route path="status" element={<SystemStatus />} />
          </Route>
        </Route>
      ))}
      <Route path="*" element={<HomeRedirect />} />
    </Routes>
  );
}

export default function App() {
  return <BrowserRouter><AuthProvider><AppRoutes /></AuthProvider></BrowserRouter>;
}
