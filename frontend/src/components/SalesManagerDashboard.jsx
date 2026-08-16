import { useState } from 'react';
import { BarChart3, Blocks, Building2, CalendarDays, ClipboardCheck, FileText, FolderLock, LogOut, MessagesSquare, ReceiptText, ShieldCheck, UserRound, Users } from 'lucide-react';
import BoothManagement from './BoothManagement';
import BusinessDashboard from './BusinessDashboard';
import ClientManagement from './ClientManagement';
import ExhibitionManagement from './ExhibitionManagement';
import ManagerProfile from './ManagerProfile';
import InvoiceManagement from './InvoiceManagement';
import QuotationManagement from './QuotationManagement';
import TaskCalendar from './TaskCalendar';
import DocumentManagement from './DocumentManagement';
import NotificationCenter from './NotificationCenter';
import CommunicationManagement from './CommunicationManagement';
import ReportsAnalytics from './ReportsAnalytics';
import KpiDashboard from './KpiDashboard';
import './SalesManagerDashboard.css';

export default function SalesManagerDashboard({ user, onLogout, onUserUpdated }) {
  const [view, setView] = useState('dashboard');
  const photoUrl = user.profile_photo ? `http://localhost:8000${user.profile_photo}` : null;
  return (
    <div style={styles.page}>
      <aside style={styles.sidebar}>
        <div style={styles.brand}><BarChart3 size={25} /> <span>Sales Hub</span></div>
        <button onClick={() => setView('dashboard')} style={{ ...styles.navItem, ...(view === 'dashboard' ? styles.navActive : {}) }}><Users size={19} /> Team performance</button>
        <button onClick={() => setView('kpis')} style={{ ...styles.navItem, ...(view === 'kpis' ? styles.navActive : {}) }}><BarChart3 size={19} /> Business KPIs</button>
        <button onClick={() => setView('clients')} style={{ ...styles.navItem, ...(view === 'clients' ? styles.navActive : {}) }}><Building2 size={19} /> Team clients</button>
        <button onClick={() => setView('exhibitions')} style={{ ...styles.navItem, ...(view === 'exhibitions' ? styles.navActive : {}) }}><CalendarDays size={19} /> Exhibitions</button>
        <button onClick={() => setView('booths')} style={{ ...styles.navItem, ...(view === 'booths' ? styles.navActive : {}) }}><Blocks size={19} /> Booths & stalls</button>
        <button onClick={() => setView('quotations')} style={{ ...styles.navItem, ...(view === 'quotations' ? styles.navActive : {}) }}><FileText size={19} /> Quotations</button>
        <button onClick={() => setView('invoices')} style={{ ...styles.navItem, ...(view === 'invoices' ? styles.navActive : {}) }}><ReceiptText size={19} /> Invoices</button>
        <button onClick={() => setView('tasks')} style={{ ...styles.navItem, ...(view === 'tasks' ? styles.navActive : {}) }}><ClipboardCheck size={19} /> Tasks & calendar</button>
        <button onClick={() => setView('documents')} style={{ ...styles.navItem, ...(view === 'documents' ? styles.navActive : {}) }}><FolderLock size={19} /> Documents</button>
        <button onClick={() => setView('communications')} style={{ ...styles.navItem, ...(view === 'communications' ? styles.navActive : {}) }}><MessagesSquare size={19} /> Communications</button>
        <button onClick={() => setView('reports')} style={{ ...styles.navItem, ...(view === 'reports' ? styles.navActive : {}) }}><BarChart3 size={19} /> Reports & analytics</button>
        <button onClick={() => setView('profile')} style={{ ...styles.navItem, ...(view === 'profile' ? styles.navActive : {}) }}><UserRound size={19} /> My profile</button>
        <div style={styles.access}><ShieldCheck size={17} /><span>Sales Manager access</span></div>
        <button onClick={onLogout} style={styles.logout}><LogOut size={18} /> Sign out</button>
      </aside>
      <main style={styles.main}>
        <header style={styles.header}>
          <div>
            <p style={styles.eyebrow}>{view === 'dashboard' ? 'SALES PERFORMANCE' : view === 'clients' ? 'CLIENT MANAGEMENT' : view === 'exhibitions' ? 'EXHIBITION MANAGEMENT' : view === 'booths' ? 'BOOTH MANAGEMENT' : view === 'quotations' ? 'QUOTATION MANAGEMENT' : view === 'invoices' ? 'INVOICE MANAGEMENT' : view === 'tasks' ? 'TASK MANAGEMENT' : view === 'documents' ? 'DOCUMENT MANAGEMENT' : view === 'communications' ? 'COMMUNICATION MANAGEMENT' : 'ACCOUNT SETTINGS'}</p>
            <h1 style={styles.title}>{view === 'dashboard' ? 'Team leads dashboard' : view === 'clients' ? 'Team client workspace' : view === 'exhibitions' ? 'Exhibition workspace' : view === 'booths' ? 'Booth inventory workspace' : view === 'quotations' ? 'Quotation approval workspace' : view === 'invoices' ? 'Financial records workspace' : view === 'tasks' ? 'Team tasks & calendar' : view === 'documents' ? 'Team document library' : view === 'communications' ? 'Team communications' : 'My profile'}</h1>
            <p style={styles.subtitle}>{view === 'dashboard' ? `Welcome back, ${user?.name?.split(' ')[0]}. Monitor opportunities and spot bottlenecks across your team.` : view === 'clients' ? 'Review customer records, documents, participation and communication across your team.' : view === 'exhibitions' ? 'Create and manage exhibitions, exhibitors, bookings and event documents.' : view === 'booths' ? 'Manage floor inventory, pricing, availability and booth allocations.' : view === 'quotations' ? 'Review, approve or reject quotations submitted by the sales team.' : view === 'invoices' ? 'Track invoices, GST, payments, balances and receipts.' : view === 'tasks' ? 'Assign and monitor tasks across the sales team.' : view === 'documents' ? 'Review, version and archive authorized team documents.' : view === 'communications' ? 'Send and audit customer email and WhatsApp messages.' : 'Manage your Sales Manager account and contact details.'}</p>
          </div>
          <div style={{display:'flex',alignItems:'center',gap:10}}><NotificationCenter/><button onClick={() => setView('profile')} style={styles.avatar} aria-label="Open profile">{photoUrl ? <img src={photoUrl} alt="" style={styles.avatarImage} /> : user?.name?.charAt(0) || 'S'}</button></div>
        </header>
        {view === 'dashboard' ? <BusinessDashboard /> : view === 'kpis' ? <KpiDashboard /> : view === 'clients' ? <ClientManagement /> : view === 'exhibitions' ? <ExhibitionManagement user={user} /> : view === 'booths' ? <BoothManagement user={user} /> : view === 'quotations' ? <QuotationManagement user={user} /> : view === 'invoices' ? <InvoiceManagement user={user} /> : view === 'tasks' ? <TaskCalendar user={user} /> : view === 'documents' ? <DocumentManagement /> : view === 'communications' ? <CommunicationManagement /> : view === 'reports' ? <ReportsAnalytics user={user} /> : <ManagerProfile user={user} onUserUpdated={onUserUpdated} />}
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
