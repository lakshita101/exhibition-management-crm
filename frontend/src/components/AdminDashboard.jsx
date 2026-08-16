import { useEffect, useState } from 'react';
import {
  BarChart3,
  ClipboardCheck,
  FolderLock,
  ChevronDown,
  LayoutDashboard,
  LogOut,
  Menu,
  MessagesSquare,
  ReceiptText,
  Settings,
  ShieldCheck,
  UserRound,
  Users,
  X,
} from 'lucide-react';
import axios from 'axios';
import UserManagement from './UserManagement';
import ManagerProfile from './ManagerProfile';
import InvoiceManagement from './InvoiceManagement';
import TaskCalendar from './TaskCalendar';
import DocumentManagement from './DocumentManagement';
import NotificationCenter from './NotificationCenter';
import CommunicationManagement from './CommunicationManagement';
import ReportsAnalytics from './ReportsAnalytics';

const navigation = [
  { label: 'Overview', icon: LayoutDashboard, active: true },
  { label: 'Users', icon: Users },
  { label: 'Invoices', icon: ReceiptText },
  { label: 'Tasks & calendar', icon: ClipboardCheck },
  { label: 'Documents', icon: FolderLock },
  { label: 'Communications', icon: MessagesSquare },
  { label: 'Roles & permissions', icon: ShieldCheck },
  { label: 'Reports', icon: BarChart3 },
  { label: 'Settings', icon: Settings },
  { label: 'My profile', icon: UserRound },
];

export default function AdminDashboard({ user, onLogout, onUserUpdated }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [status, setStatus] = useState('Checking service…');
  const [view, setView] = useState('Overview');

  useEffect(() => {
    const token = localStorage.getItem('token') || sessionStorage.getItem('token');
    if (!token) return;

    axios
      .get('http://localhost:8000/api/admin/dashboard', {
        headers: { Authorization: `Bearer ${token}` },
      })
      .then(({ data }) => setStatus(data.data || 'Admin service is available'))
      .catch(() => setStatus('Admin service could not be reached'));
  }, []);

  const sidebar = (
    <aside style={styles.sidebar}>
      <div style={styles.brand}><ShieldCheck size={25} /> <span>Dashboard</span></div>
      <div style={styles.nav}>
        {navigation.map(({ label, icon: Icon }) => (
          <button key={label} onClick={() => { setView(label); setSidebarOpen(false); }} style={{ ...styles.navItem, ...(view === label ? styles.navActive : {}) }}>
            <Icon size={19} /> {label}
          </button>
        ))}
      </div>
      <button onClick={onLogout} style={styles.logout}><LogOut size={19} /> Sign out</button>
    </aside>
  );

  return (
    <div style={styles.page}>
      <div style={{ ...styles.mobileSidebar, transform: sidebarOpen ? 'translateX(0)' : 'translateX(-100%)' }}>
        <button onClick={() => setSidebarOpen(false)} style={styles.close}><X size={22} /></button>
        {sidebar}
      </div>
      <div style={styles.desktopSidebar}>{sidebar}</div>

      <main style={styles.main}>
        <header style={styles.header}>
          <button onClick={() => setSidebarOpen(true)} style={styles.menu}><Menu size={23} /></button>
          <div>
            <p style={styles.eyebrow}>ADMINISTRATION</p>
            <h1 style={styles.title}>Good morning, {user?.name?.split(' ')[0] || 'Admin'}</h1>
          </div>
          <div style={styles.profileArea}>
            <NotificationCenter />
            <button onClick={() => setView('My profile')} style={styles.profileButton} aria-label="Open profile"><div style={styles.avatar}>{user?.name?.charAt(0) || 'A'}</div><span style={styles.profileName}>{user?.name || 'Admin User'}</span><ChevronDown size={17} /></button>
          </div>
        </header>

        {view === 'Users' ? <UserManagement /> : view === 'Invoices' ? <InvoiceManagement user={user} /> : view === 'Tasks & calendar' ? <TaskCalendar user={user} /> : view === 'Documents' ? <DocumentManagement /> : view === 'Communications' ? <CommunicationManagement /> : view === 'Reports' ? <ReportsAnalytics user={user} /> : view === 'My profile' ? <ManagerProfile user={user} onUserUpdated={onUserUpdated} /> : <>
        <section style={styles.notice}><ShieldCheck size={20} /><span>{status}</span></section>
        <section style={styles.cards}>
          <Metric label="Total users" value="1,248" detail="+12% this month" tone="#2563eb" />
          <Metric label="Active sessions" value="86" detail="Currently signed in" tone="#059669" />
          <Metric label="Pending reviews" value="14" detail="Require your attention" tone="#d97706" />
          <Metric label="Security alerts" value="2" detail="Review recommended" tone="#dc2626" />
        </section>

        <section style={styles.contentGrid}>
          <div style={styles.panel}>
            <div style={styles.panelHeader}><div><h2 style={styles.panelTitle}>Recent activity</h2><p style={styles.muted}>Latest administration events</p></div><button style={styles.linkButton}>View all</button></div>
            <Activity title="Admin User signed in" detail="Management · Just now" />
            <Activity title="Finance report accessed" detail="Finance team · 18 minutes ago" />
            <Activity title="New user invitation sent" detail="User management · 1 hour ago" />
          </div>
          <div style={styles.panel}>
            <h2 style={styles.panelTitle}>Quick actions</h2>
            <p style={{ ...styles.muted, marginBottom: 18 }}>Common administrator tasks</p>
            <button style={styles.action}><Users size={19} /> Manage users</button>
            <button style={styles.action}><ShieldCheck size={19} /> Configure roles</button>
            <button style={styles.action}><Settings size={19} /> System settings</button>
          </div>
        </section>
        </>}
      </main>
    </div>
  );
}

function Metric({ label, value, detail, tone }) {
  return <article style={styles.metric}><span style={{ ...styles.metricMark, background: tone }} /><p style={styles.metricLabel}>{label}</p><strong style={styles.metricValue}>{value}</strong><p style={styles.metricDetail}>{detail}</p></article>;
}

function Activity({ title, detail }) {
  return <div style={styles.activity}><span style={styles.activityDot} /><div><strong style={styles.activityTitle}>{title}</strong><p style={styles.muted}>{detail}</p></div></div>;
}

const styles = {
  page: { minHeight: '100vh', display: 'flex', background: '#f8fafc', color: '#172033', fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif', textAlign: 'left' },
  desktopSidebar: { display: 'block' }, sidebar: { width: 250, minHeight: '100vh', display: 'flex', flexDirection: 'column', background: '#111c35', color: '#dce5f9', boxSizing: 'border-box', padding: '28px 16px 18px' }, brand: { display: 'flex', alignItems: 'center', gap: 10, color: 'white', fontSize: 18, fontWeight: 750, padding: '0 10px 38px' }, nav: { display: 'grid', gap: 5 }, navItem: { display: 'flex', alignItems: 'center', gap: 12, width: '100%', padding: '12px 13px', border: 0, borderRadius: 8, background: 'transparent', color: '#afbdd8', cursor: 'pointer', fontSize: 14, textAlign: 'left' }, navActive: { background: '#24375d', color: 'white', fontWeight: 650 }, logout: { display: 'flex', alignItems: 'center', gap: 11, marginTop: 'auto', padding: '12px 13px', border: 0, borderRadius: 8, background: 'transparent', color: '#afbdd8', cursor: 'pointer', fontSize: 14, textAlign: 'left' },
  main: { flex: 1, minWidth: 0, padding: '34px clamp(22px, 5vw, 64px)' }, header: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 20, marginBottom: 32 }, eyebrow: { margin: 0, color: '#64748b', fontSize: 11, fontWeight: 750, letterSpacing: '0.1em' }, title: { margin: '5px 0 0', fontSize: 'clamp(25px, 3vw, 34px)', letterSpacing: '-0.04em', color: '#13213a' }, profileArea: { display: 'flex', alignItems: 'center', gap: 10, padding: 0, border: 0, background: 'transparent', color: '#43516c', fontSize: 14, cursor: 'pointer' }, avatar: { width: 36, height: 36, display: 'grid', placeItems: 'center', borderRadius: '50%', background: '#dbeafe', color: '#1d4ed8', fontWeight: 750 }, profileButton: { display: 'flex', alignItems: 'center', gap: 10, padding: 0, border: 0, background: 'transparent', color: '#43516c', cursor: 'pointer' }, profileName: { fontWeight: 650 }, notification: { position: 'relative', display: 'grid', placeItems: 'center', border: 0, background: 'transparent', color: '#43516c', cursor: 'pointer' }, badge: { position: 'absolute', top: -6, right: -7, display: 'grid', placeItems: 'center', minWidth: 15, height: 15, borderRadius: 20, background: '#dc2626', color: 'white', fontSize: 9, fontWeight: 700 }, menu: { display: 'none', border: 0, background: 'transparent', color: '#172033', cursor: 'pointer' },
  notice: { display: 'flex', alignItems: 'center', gap: 10, marginBottom: 25, padding: '13px 16px', border: '1px solid #bbf7d0', borderRadius: 10, background: '#f0fdf4', color: '#166534', fontSize: 14 }, cards: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(185px, 1fr))', gap: 16, marginBottom: 22 }, metric: { position: 'relative', overflow: 'hidden', padding: 20, border: '1px solid #e5eaf1', borderRadius: 12, background: 'white', boxShadow: '0 1px 2px rgba(15,23,42,.03)' }, metricMark: { position: 'absolute', left: 0, top: 0, width: 4, height: '100%' }, metricLabel: { margin: 0, color: '#64748b', fontSize: 13, fontWeight: 600 }, metricValue: { display: 'block', margin: '8px 0 5px', color: '#172033', fontSize: 29, letterSpacing: '-.04em' }, metricDetail: { margin: 0, color: '#8290a8', fontSize: 12 },
  contentGrid: { display: 'grid', gridTemplateColumns: 'minmax(0, 1.7fr) minmax(250px, 1fr)', gap: 22 }, panel: { padding: 22, border: '1px solid #e5eaf1', borderRadius: 12, background: 'white', boxShadow: '0 1px 2px rgba(15,23,42,.03)' }, panelHeader: { display: 'flex', justifyContent: 'space-between', alignItems: 'start', gap: 12, marginBottom: 17 }, panelTitle: { margin: 0, color: '#172033', fontSize: 17, letterSpacing: '-.02em' }, muted: { margin: '4px 0 0', color: '#8290a8', fontSize: 13 }, linkButton: { border: 0, background: 'transparent', color: '#2563eb', cursor: 'pointer', fontWeight: 650, fontSize: 13 }, activity: { display: 'flex', alignItems: 'flex-start', gap: 12, padding: '15px 0', borderTop: '1px solid #edf0f4' }, activityDot: { width: 9, height: 9, marginTop: 5, borderRadius: '50%', background: '#60a5fa', boxShadow: '0 0 0 4px #eff6ff' }, activityTitle: { fontSize: 14, color: '#334155' }, action: { display: 'flex', alignItems: 'center', gap: 10, width: '100%', marginTop: 9, padding: '11px 12px', border: '1px solid #e2e8f0', borderRadius: 8, background: '#fff', color: '#334155', cursor: 'pointer', fontSize: 14, textAlign: 'left' },
  mobileSidebar: { display: 'none' }, close: { position: 'absolute', top: 12, right: 12, zIndex: 2, border: 0, background: 'transparent', color: 'white', cursor: 'pointer' },
};
