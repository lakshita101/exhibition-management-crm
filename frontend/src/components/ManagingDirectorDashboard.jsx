import { useState } from 'react';
import { BarChart3, ClipboardCheck, LayoutDashboard, LogOut, UserRound } from 'lucide-react';
import BusinessDashboard from './BusinessDashboard';
import DirectorApprovals from './DirectorApprovals';
import KpiDashboard from './KpiDashboard';
import ManagerProfile from './ManagerProfile';
import ReportsAnalytics from './ReportsAnalytics';
import WorkspaceHeaderActions from './WorkspaceHeaderActions';
import './Part4.css';

const views = [
  ['dashboard', 'Executive Dashboard', LayoutDashboard],
  ['kpis', 'Business KPIs', BarChart3],
  ['reports', 'Financial Reports', BarChart3],
  ['approvals', 'Approvals', ClipboardCheck],
  ['profile', 'My profile', UserRound],
];

export default function ManagingDirectorDashboard({ user, onLogout, onUserUpdated }) {
  const [view, setView] = useState('dashboard');
  const title = views.find(item => item[0] === view)?.[1] || 'Executive Dashboard';
  const content = view === 'dashboard' ? <BusinessDashboard />
    : view === 'kpis' ? <KpiDashboard />
      : view === 'reports' ? <ReportsAnalytics user={user} />
        : view === 'approvals' ? <DirectorApprovals />
          : <ManagerProfile user={user} onUserUpdated={onUserUpdated} />;
  return <div className="crm-dashboard-shell" style={styles.page}>
    <aside className="crm-role-sidebar" style={styles.sidebar}>
      <div style={styles.brand}><BarChart3 size={24}/><span>Globesctive CRM</span></div>
      {views.map(([key, label, Icon]) => <button key={key} onClick={() => setView(key)} style={{ ...styles.nav, ...(view === key ? styles.active : {}) }}><Icon size={18}/>{label}</button>)}
      <div className="crm-sidebar-identity"><strong>{user.name}</strong><span>Managing Director</span></div>
      <button onClick={onLogout} style={styles.logout}><LogOut size={18}/>Sign out</button>
    </aside>
    <main className="crm-role-main" style={styles.main}>
      <header className="crm-role-header" style={styles.header}><div><p style={styles.eyebrow}>MANAGEMENT</p><h1 style={styles.title}>{title}</h1></div><WorkspaceHeaderActions user={user} onProfile={() => setView('profile')} onSettings={() => setView('profile')} onLogout={onLogout}/></header>
      {content}
    </main>
  </div>;
}

const styles = {
  page:{minHeight:'100vh',display:'flex',background:'#f4f7fb',color:'#172033',fontFamily:'Inter,ui-sans-serif,system-ui,sans-serif'},
  sidebar:{position:'sticky',top:0,width:250,height:'100vh',display:'flex',flexDirection:'column',boxSizing:'border-box',padding:'28px 18px 20px',background:'#10213f'},
  brand:{display:'flex',alignItems:'center',gap:10,padding:'0 10px 28px',color:'#fff',fontSize:19,fontWeight:800},
  nav:{display:'flex',alignItems:'center',gap:11,width:'100%',marginBottom:5,padding:'11px 13px',border:0,borderRadius:9,background:'transparent',color:'#b9c8df',cursor:'pointer',fontSize:14,fontWeight:650,textAlign:'left'},
  active:{background:'#20385f',color:'#fff'},
  logout:{display:'flex',alignItems:'center',gap:10,marginTop:'auto',padding:'11px 12px',border:0,background:'transparent',color:'#b9c8df',cursor:'pointer',fontSize:14},
  main:{flex:1,minWidth:0,maxWidth:1320,margin:'0 auto',padding:'44px clamp(24px,5vw,68px) 64px'},
  header:{display:'flex',alignItems:'center',justifyContent:'space-between',gap:20},
  eyebrow:{margin:0,color:'#2563eb',fontSize:11,fontWeight:800,letterSpacing:'.12em'},
  title:{margin:'7px 0 8px',color:'#13213a',fontSize:'clamp(29px,4vw,42px)',fontWeight:750,letterSpacing:'-.045em'},
};
