import { useState } from 'react';
import { Activity, BarChart3, ClipboardCheck, FolderLock, LogOut, MessagesSquare, ReceiptText, UserRound } from 'lucide-react';
import CommunicationManagement from './CommunicationManagement';
import DocumentManagement from './DocumentManagement';
import InvoiceManagement from './InvoiceManagement';
import KpiDashboard from './KpiDashboard';
import ManagerProfile from './ManagerProfile';
import NotificationCenter from './NotificationCenter';
import ReportsAnalytics from './ReportsAnalytics';
import TaskCalendar from './TaskCalendar';

const copy = {
  kpis: ['BUSINESS INTELLIGENCE', 'Financial KPIs', 'Monitor role-authorized real-time financial performance.'],
  invoices: ['FINANCE MANAGEMENT', 'Invoice workspace', 'Track invoice workflow, payments, balances and receipts.'],
  tasks: ['TASK MANAGEMENT', 'Tasks & calendar', 'Organize reminders and daily finance work.'],
  documents: ['DOCUMENT MANAGEMENT', 'Financial document library', 'Manage invoices, contracts and payment receipts securely.'],
  communications: ['COMMUNICATION MANAGEMENT', 'Finance communications', 'Send invoices and payment reminders with delivery tracking.'],
  reports: ['FINANCE ANALYTICS', 'Reports & analytics', 'Analyze invoices, collections, GST, tax and forecasts.'],
  profile: ['MY ACCOUNT', 'My profile', 'View and update your account information.'],
};

export default function FinanceDashboard({ user, onLogout, onUserUpdated }) {
  const [view, setView] = useState('invoices');
  const photoUrl = user.profile_photo ? `http://localhost:8000${user.profile_photo}` : null;
  const content = view === 'kpis' ? <KpiDashboard /> : view === 'invoices' ? <InvoiceManagement user={user} /> : view === 'tasks' ? <TaskCalendar user={user} /> : view === 'documents' ? <DocumentManagement /> : view === 'communications' ? <CommunicationManagement /> : view === 'reports' ? <ReportsAnalytics user={user} /> : <ManagerProfile user={user} onUserUpdated={onUserUpdated} />;
  const nav = (id, icon, label) => <button onClick={() => setView(id)} style={{ ...styles.nav, ...(view === id ? styles.active : {}) }}>{icon}{label}</button>;

  return <div style={styles.page}>
    <aside style={styles.sidebar}>
      <div style={styles.brand}><BarChart3 size={24} /> Finance Hub</div>
      {nav('kpis', <Activity size={18} />, 'KPI dashboard')}
      {nav('invoices', <ReceiptText size={18} />, 'Invoices')}
      {nav('tasks', <ClipboardCheck size={18} />, 'Tasks & calendar')}
      {nav('documents', <FolderLock size={18} />, 'Documents')}
      {nav('communications', <MessagesSquare size={18} />, 'Communications')}
      {nav('reports', <BarChart3 size={18} />, 'Reports & analytics')}
      {nav('profile', <UserRound size={18} />, 'My profile')}
      <div style={styles.identity}><strong>{user.name}</strong><span>Finance Team</span></div>
      <button onClick={onLogout} style={styles.logout}><LogOut size={18} /> Sign out</button>
    </aside>
    <main style={styles.main}>
      <header style={styles.header}><div><p style={styles.eyebrow}>{copy[view][0]}</p><h1 style={styles.title}>{copy[view][1]}</h1><p style={styles.subtitle}>{copy[view][2]}</p></div><div style={{ display: 'flex', alignItems: 'center', gap: 10 }}><NotificationCenter /><button onClick={() => setView('profile')} style={styles.avatar} aria-label="Open profile">{photoUrl ? <img src={photoUrl} alt="" style={styles.avatarImage} /> : user.name?.charAt(0) || 'F'}</button></div></header>
      {content}
    </main>
  </div>;
}

const styles = { page:{minHeight:'100vh',display:'flex',background:'#f4f7fb',color:'#172033',fontFamily:'Inter,ui-sans-serif,system-ui,sans-serif'},sidebar:{position:'sticky',top:0,width:238,height:'100vh',boxSizing:'border-box',display:'flex',flexDirection:'column',padding:'28px 18px 20px',background:'#10213f',color:'white'},brand:{display:'flex',alignItems:'center',gap:10,padding:'0 10px 38px',fontSize:19,fontWeight:800},nav:{display:'flex',alignItems:'center',gap:10,width:'100%',marginBottom:5,padding:'12px 13px',border:0,borderRadius:9,background:'transparent',color:'#b9c8df',cursor:'pointer',fontSize:14,fontWeight:650,textAlign:'left'},active:{background:'#20385f',color:'white'},identity:{display:'grid',gap:2,marginTop:18,padding:'11px 13px',border:'1px solid #354d72',borderRadius:9},logout:{display:'flex',alignItems:'center',gap:10,marginTop:'auto',padding:'11px 12px',border:0,background:'transparent',color:'#b9c8df',cursor:'pointer',fontSize:14},main:{flex:1,minWidth:0,maxWidth:1320,margin:'0 auto',padding:'44px clamp(24px,5vw,68px) 64px'},header:{display:'flex',alignItems:'center',justifyContent:'space-between',gap:20},eyebrow:{color:'#2563eb',fontSize:11,fontWeight:800,letterSpacing:'.12em'},title:{margin:'7px 0 8px',color:'#13213a',fontSize:'clamp(29px,4vw,42px)',fontWeight:750,letterSpacing:'-.045em'},subtitle:{color:'#64748b',fontSize:15},avatar:{display:'grid',placeItems:'center',width:44,height:44,padding:0,overflow:'hidden',border:0,borderRadius:'50%',background:'#dbeafe',color:'#1d4ed8',cursor:'pointer',fontWeight:800},avatarImage:{width:'100%',height:'100%',objectFit:'cover'} };
