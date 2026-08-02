import { useState } from 'react';
import { BarChart3, LogOut, ShieldCheck, UserRound, Users } from 'lucide-react';
import BusinessDashboard from './BusinessDashboard';
import ManagerProfile from './ManagerProfile';
import './SalesManagerDashboard.css';

export default function SalesManagerDashboard({ user, onLogout, onUserUpdated }) {
  const [view, setView] = useState('dashboard');
  const photoUrl = user.profile_photo ? `http://localhost:8000${user.profile_photo}` : null;
  return (
    <div style={styles.page}>
      <aside style={styles.sidebar}>
        <div style={styles.brand}><BarChart3 size={25} /> <span>Sales Hub</span></div>
        <button onClick={() => setView('dashboard')} style={{ ...styles.navItem, ...(view === 'dashboard' ? styles.navActive : {}) }}><Users size={19} /> Team performance</button>
        <button onClick={() => setView('profile')} style={{ ...styles.navItem, ...(view === 'profile' ? styles.navActive : {}) }}><UserRound size={19} /> My profile</button>
        <div style={styles.access}><ShieldCheck size={17} /><span>Sales Manager access</span></div>
        <button onClick={onLogout} style={styles.logout}><LogOut size={18} /> Sign out</button>
      </aside>
      <main style={styles.main}>
        <header style={styles.header}>
          <div>
            <p style={styles.eyebrow}>{view === 'dashboard' ? 'SALES PERFORMANCE' : 'ACCOUNT SETTINGS'}</p>
            <h1 style={styles.title}>{view === 'dashboard' ? 'Team leads dashboard' : 'My profile'}</h1>
            <p style={styles.subtitle}>{view === 'dashboard' ? `Welcome back, ${user?.name?.split(' ')[0]}. Monitor opportunities and spot bottlenecks across your team.` : 'Manage your Sales Manager account and contact details.'}</p>
          </div>
          <button onClick={() => setView('profile')} style={styles.avatar} aria-label="Open profile">{photoUrl ? <img src={photoUrl} alt="" style={styles.avatarImage} /> : user?.name?.charAt(0) || 'S'}</button>
        </header>
        {view === 'dashboard' ? <BusinessDashboard /> : <ManagerProfile user={user} onUserUpdated={onUserUpdated} />}
      </main>
    </div>
  );
}

const styles = {
  page: { minHeight: '100vh', display: 'flex', background: '#f4f7fb', color: '#172033', fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif' },
  sidebar: { position: 'sticky', top: 0, width: 238, height: '100vh', boxSizing: 'border-box', display: 'flex', flexDirection: 'column', padding: '28px 18px 20px', background: '#10213f', color: 'white' },
  brand: { display: 'flex', alignItems: 'center', gap: 10, padding: '0 10px 38px', fontSize: 19, fontWeight: 800 },
  navItem: { display: 'flex', alignItems: 'center', gap: 11, width: '100%', marginBottom: 5, padding: '12px 13px', border: 0, borderRadius: 9, background: 'transparent', color: '#b9c8df', cursor: 'pointer', fontSize: 14, fontWeight: 650, textAlign: 'left' },
  navActive: { background: '#20385f', color: 'white' },
  access: { display: 'flex', alignItems: 'center', gap: 8, marginTop: 18, padding: '10px 12px', border: '1px solid #354d72', borderRadius: 9, color: '#b9c8df', fontSize: 12 },
  logout: { display: 'flex', alignItems: 'center', gap: 10, marginTop: 'auto', padding: '11px 12px', border: 0, background: 'transparent', color: '#b9c8df', cursor: 'pointer', fontSize: 14 },
  main: { flex: 1, minWidth: 0, maxWidth: 1220, margin: '0 auto', padding: '44px clamp(24px, 5vw, 68px) 64px' },
  header: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 20 },
  eyebrow: { color: '#2563eb', fontSize: 11, fontWeight: 800, letterSpacing: '.12em' },
  title: { margin: '7px 0 8px', color: '#13213a', fontSize: 'clamp(29px, 4vw, 42px)', fontWeight: 750, letterSpacing: '-.045em' },
  subtitle: { maxWidth: 670, color: '#64748b', fontSize: 15 },
  avatar: { flex: '0 0 auto', display: 'grid', placeItems: 'center', width: 44, height: 44, padding: 0, overflow: 'hidden', border: 0, borderRadius: '50%', background: '#dbeafe', color: '#1d4ed8', cursor: 'pointer', fontWeight: 800 },
  avatarImage: { width: '100%', height: '100%', objectFit: 'cover' },
};
