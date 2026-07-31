import { LogOut, ShieldCheck, UserRound } from 'lucide-react';
import { useState } from 'react';

export default function UserDashboard({ user, onLogout }) {
  const [showProfile, setShowProfile] = useState(false);

  return (
    <main style={styles.page}>
      <header style={styles.header}>
        <div style={styles.brand}><ShieldCheck size={24} /> Dashboard</div>
        <div style={styles.headerActions}>
          <button onClick={() => setShowProfile((current) => !current)} style={styles.profileButton}><UserRound size={18} /> Profile</button>
          <button onClick={onLogout} style={styles.logout}><LogOut size={18} /> Sign out</button>
        </div>
      </header>
      <section style={styles.content}>
        <p style={styles.eyebrow}>YOUR DASHBOARD</p>
        <h1 style={styles.title}>Welcome, {user.name}</h1>
        <p style={styles.subtitle}>You are signed in and your account is active.</p>
        {showProfile && <section style={styles.profileBanner}>
          <UserRound size={19} /> Viewing profile for <strong>{user.name}</strong>
        </section>}
        <article style={styles.card}>
          <div style={styles.icon}><UserRound size={24} /></div>
          <div>
            <h2 style={styles.cardTitle}>Account details</h2>
            <dl style={styles.details}>
              <div><dt>Email ID</dt><dd>{user.email}</dd></div>
              <div><dt>Department</dt><dd>{user.department || 'Not assigned'}</dd></div>
              <div><dt>Role</dt><dd><span style={styles.role}>{user.role}</span></dd></div>
            </dl>
          </div>
        </article>
      </section>
    </main>
  );
}

const styles = {
  page: { minHeight: '100vh', background: '#f8fafc', color: '#172033', fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif' },
  header: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '20px clamp(22px, 6vw, 80px)', background: '#111c35', color: 'white' },
  brand: { display: 'flex', alignItems: 'center', gap: 9, fontSize: 18, fontWeight: 750 },
  headerActions: { display: 'flex', alignItems: 'center', gap: 9 },
  profileButton: { display: 'flex', alignItems: 'center', gap: 8, border: '1px solid #425476', borderRadius: 7, padding: '9px 12px', background: '#24375d', color: 'white', cursor: 'pointer', fontSize: 14 },
  logout: { display: 'flex', alignItems: 'center', gap: 8, border: '1px solid #425476', borderRadius: 7, padding: '9px 12px', background: 'transparent', color: 'white', cursor: 'pointer', fontSize: 14 },
  content: { maxWidth: 800, margin: '0 auto', padding: 'clamp(45px, 9vw, 100px) 24px' },
  eyebrow: { margin: 0, color: '#64748b', fontSize: 12, fontWeight: 750, letterSpacing: '.1em' },
  title: { margin: '7px 0', fontSize: 'clamp(30px, 5vw, 46px)', letterSpacing: '-.045em' },
  subtitle: { margin: 0, color: '#64748b', fontSize: 16 },
  profileBanner: { display: 'flex', alignItems: 'center', gap: 8, marginTop: 28, padding: '12px 15px', border: '1px solid #bfdbfe', borderRadius: 9, background: '#eff6ff', color: '#1e40af', fontSize: 14 },
  card: { display: 'flex', gap: 18, marginTop: 36, padding: 26, border: '1px solid #e2e8f0', borderRadius: 13, background: 'white', boxShadow: '0 4px 20px rgba(15,23,42,.05)' },
  icon: { display: 'grid', placeItems: 'center', flex: '0 0 48px', height: 48, borderRadius: 11, background: '#dbeafe', color: '#2563eb' },
  cardTitle: { margin: '2px 0 17px', fontSize: 18 },
  details: { display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 25, margin: 0 },
  role: { padding: '4px 9px', borderRadius: 12, background: '#eff6ff', color: '#1d4ed8', fontSize: 13, fontWeight: 650 },
};
