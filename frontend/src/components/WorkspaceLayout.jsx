import { useRef, useState } from 'react';
import { Activity, ChartNoAxesColumnIncreasing, ChevronRight, LogOut, Menu, Plus, Ticket, X } from 'lucide-react';
import { Link, NavLink, Outlet, useMatch } from 'react-router';
import { useAuth } from '../features/auth/AuthProvider.jsx';
import { Brand, Button, Notice } from './ui.jsx';

const roleLabels = { employee: 'Employee', analyst: 'Analyst' };

export function ticketHome(role) {
  return `/${role}/tickets`;
}

function SidebarContent({ user, ticketLabel, close }) {
  const home = ticketHome(user.role);
  return (
    <>
      <Link className="sidebar-brand" to={home} onClick={close}><Brand light /></Link>
      <nav className="sidebar-navigation" aria-label="Workspace">
        <p>Workspace</p>
        <NavLink to={home} end={user.role === 'employee'} onClick={close}><Ticket size={19} aria-hidden="true" />{ticketLabel}</NavLink>
        {user.role === 'employee' && <NavLink to={`${home}/new`} onClick={close}><Plus size={19} aria-hidden="true" />New ticket</NavLink>}
        {user.role === 'analyst' && <NavLink to="/analyst/analytics" onClick={close}>
          <ChartNoAxesColumnIncreasing size={19} aria-hidden="true" />Analytics</NavLink>}
        <NavLink to={`/${user.role}/status`} onClick={close}><Activity size={19} aria-hidden="true" />Service status</NavLink>
      </nav>
      <div className="sidebar-footer"><span>{roleLabels[user.role]} workspace</span>
        {user.assignmentGroup && <small>{user.assignmentGroup}</small>}</div>
    </>
  );
}

export default function WorkspaceLayout() {
  const { user, signOut } = useAuth();
  const drawer = useRef(null);
  const [signingOut, setSigningOut] = useState(false);
  const [logoutError, setLogoutError] = useState('');
  const isStatus = useMatch('/:role/status');
  const isAnalytics = useMatch('/analyst/analytics');
  const isDetail = useMatch('/:role/tickets/:ticketId');
  const isNew = useMatch('/employee/tickets/new');
  const ticketLabel = user.role === 'analyst' ? 'Ticket queue' : 'My tickets';
  const initials = user.displayName.trim().split(/\s+/).slice(0, 2).map((word) => word[0]).join('').toUpperCase();
  const closeDrawer = () => drawer.current?.close();

  async function handleSignOut() {
    setSigningOut(true);
    setLogoutError('');
    try {
      await signOut();
    } catch (failure) {
      setLogoutError(failure.message);
    } finally {
      setSigningOut(false);
    }
  }

  return (
    <div className="workspace-layout">
      <a className="skip-link" href="#workspace-main">Skip to content</a>
      <aside className="sidebar desktop-sidebar"><SidebarContent user={user} ticketLabel={ticketLabel} /></aside>
      <dialog ref={drawer} className="sidebar mobile-sidebar" aria-label="Workspace navigation"
        onClick={(event) => { if (event.target === event.currentTarget) closeDrawer(); }}>
        <div className="mobile-sidebar-content">
          <button type="button" aria-label="Close navigation" className="icon-button drawer-close" onClick={closeDrawer}><X size={21} /></button>
          <SidebarContent user={user} ticketLabel={ticketLabel} close={closeDrawer} />
        </div>
      </dialog>
      <div className="workspace-body">
        <header className="topbar">
          <div className="topbar-location">
            <button type="button" aria-label="Open navigation" className="icon-button menu-toggle" onClick={() => drawer.current?.showModal()}>
              <Menu size={23} />
            </button>
            <nav className="breadcrumb" aria-label="Breadcrumb">
              <span className="breadcrumb-root">Workspace</span><ChevronRight className="breadcrumb-root" size={15} aria-hidden="true" />
              {isDetail ? <Link to={ticketHome(user.role)}>{ticketLabel}</Link>
                : <span>{isStatus ? 'Service status' : isAnalytics ? 'Analytics' : ticketLabel}</span>}
              {isDetail && <><ChevronRight size={15} aria-hidden="true" /><span>{isNew ? 'New ticket' : 'Ticket details'}</span></>}
            </nav>
          </div>
          <div className="topbar-user">
            <div className="avatar" aria-hidden="true">{initials}</div>
            <div className="user-label"><strong>{user.displayName}</strong><small>{roleLabels[user.role]}</small></div>
            <Button variant="subtle" className="logout-button" disabled={signingOut} onClick={handleSignOut} aria-label="Sign out">
              <LogOut size={17} aria-hidden="true" /><span>{signingOut ? 'Signing out…' : 'Sign out'}</span>
            </Button>
          </div>
        </header>
        <main id="workspace-main" className="workspace-main">
          {logoutError && <Notice title="Could not sign out">{logoutError}</Notice>}
          <Outlet />
        </main>
      </div>
    </div>
  );
}
