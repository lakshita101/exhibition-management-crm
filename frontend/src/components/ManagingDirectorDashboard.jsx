import { useState } from 'react';
import { BarChart3, LogOut, UserRound } from 'lucide-react';
import KpiDashboard from './KpiDashboard';
import ReportsAnalytics from './ReportsAnalytics';
import ManagerProfile from './ManagerProfile';
import WorkspaceHeaderActions from './WorkspaceHeaderActions';
import './Part4.css';

export default function ManagingDirectorDashboard({ user, onLogout, onUserUpdated }) {
  const [view, setView] = useState('KPIs');
  return <div className="crm-dashboard-shell" style={{ minHeight: '100vh', display: 'flex', background: '#f8fafc', fontFamily: 'Inter,system-ui,sans-serif' }}>
    <aside className="crm-role-sidebar" style={{ width: 250, background: '#111c35', color: 'white', padding: 24, display: 'flex', flexDirection: 'column' }}><h2>Globesctive CRM</h2>{[['KPIs', BarChart3], ['Reports', BarChart3], ['My profile', UserRound]].map(([label, Icon]) => <button key={label} onClick={() => setView(label)} style={{ display: 'flex', gap: 10, padding: 12, marginTop: 7, border: 0, borderRadius: 8, color: 'white', background: view === label ? '#24375d' : 'transparent', cursor: 'pointer' }}><Icon size={18}/>{label}</button>)}<div className="crm-sidebar-identity"><strong>{user.name}</strong><span>Managing Director</span></div><button onClick={onLogout} style={{ marginTop: 'auto', display: 'flex', gap: 10, padding: 12, border: 0, background: 'transparent', color: 'white' }}><LogOut size={18}/>Sign out</button></aside>
    <main className="crm-role-main" style={{ flex: 1, minWidth: 0, padding: '32px clamp(22px,5vw,64px)' }}><header className="crm-role-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 20, marginBottom: 28 }}><div><small style={{ color: '#2563eb', fontWeight: 800 }}>MANAGING DIRECTOR</small><h1 style={{ margin: '5px 0' }}>Business intelligence</h1></div><WorkspaceHeaderActions user={user} onProfile={() => setView('My profile')} onSettings={() => setView('My profile')} onLogout={onLogout} /></header>{view === 'KPIs' ? <KpiDashboard /> : view === 'Reports' ? <ReportsAnalytics user={user} /> : <ManagerProfile user={user} onUserUpdated={onUserUpdated} />}</main>
  </div>;
}
