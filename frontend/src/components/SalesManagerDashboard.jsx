import { useState } from 'react';
import { BarChart3, Blocks, Building2, CalendarDays, Calculator, ClipboardCheck, FileText, FolderLock, MessagesSquare, ReceiptText, UserRound, Users } from 'lucide-react';
import BudgetEstimator from './BudgetEstimator';
import BoothManagement from './BoothManagement';
import BusinessDashboard from './BusinessDashboard';
import ClientManagement from './ClientManagement';
import ExhibitionManagement from './ExhibitionManagement';
import ManagerProfile from './ManagerProfile';
import InvoiceManagement from './InvoiceManagement';
import QuotationManagement from './QuotationManagement';
import TaskCalendar from './TaskCalendar';
import DocumentManagement from './DocumentManagement';
import SalesFiles from './SalesFiles';
import WorkspaceHeaderActions from './WorkspaceHeaderActions';
import CommunicationManagement from './CommunicationManagement';
import ReportsAnalytics from './ReportsAnalytics';
import KpiDashboard from './KpiDashboard';
import DesignCoordination from './DesignCoordination';
import './SalesManagerDashboard.css';
import BrandMark from './BrandMark';

export default function SalesManagerDashboard({ user, onLogout, onUserUpdated }) {
  const [view, setView] = useState('dashboard');
  return (
    <div className="crm-dashboard-shell" style={styles.page}>
      <aside className="crm-role-sidebar" style={styles.sidebar}>
        <div style={styles.brand}><BrandMark size={25}/></div>
        <button onClick={() => setView('dashboard')} style={{ ...styles.navItem, ...(view === 'dashboard' ? styles.navActive : {}) }}><Users size={19} /> Team performance</button>
        <button onClick={() => setView('kpis')} style={{ ...styles.navItem, ...(view === 'kpis' ? styles.navActive : {}) }}><BarChart3 size={19} /> Business KPIs</button>
        <button onClick={() => setView('clients')} style={{ ...styles.navItem, ...(view === 'clients' ? styles.navActive : {}) }}><Building2 size={19} /> Team clients</button>
        <button onClick={() => setView('exhibitions')} style={{ ...styles.navItem, ...(view === 'exhibitions' ? styles.navActive : {}) }}><CalendarDays size={19} /> Exhibitions</button>
        <button onClick={() => setView('booths')} style={{ ...styles.navItem, ...(view === 'booths' ? styles.navActive : {}) }}><Blocks size={19} /> Booths & stalls</button>
        <button onClick={() => setView('designs')} style={{ ...styles.navItem, ...(view === 'designs' ? styles.navActive : {}) }}><ClipboardCheck size={19} /> Design requests</button>
        <button onClick={() => setView('quotations')} style={{ ...styles.navItem, ...(view === 'quotations' ? styles.navActive : {}) }}><FileText size={19} /> Quotations</button>
        <button onClick={() => setView('budget')} style={{ ...styles.navItem, ...(view === 'budget' ? styles.navActive : {}) }}><Calculator size={19} /> Budget estimator</button>
        <button onClick={() => setView('invoices')} style={{ ...styles.navItem, ...(view === 'invoices' ? styles.navActive : {}) }}><ReceiptText size={19} /> Invoices</button>
        <button onClick={() => setView('tasks')} style={{ ...styles.navItem, ...(view === 'tasks' ? styles.navActive : {}) }}><ClipboardCheck size={19} /> Tasks & calendar</button>
        <button onClick={() => setView('sales-files')} style={{ ...styles.navItem, ...(view === 'sales-files' ? styles.navActive : {}) }}><FolderLock size={19} /> Sales files</button>
        <button onClick={() => setView('documents')} style={{ ...styles.navItem, ...(view === 'documents' ? styles.navActive : {}) }}><FolderLock size={19} /> Documents</button>
        <button onClick={() => setView('communications')} style={{ ...styles.navItem, ...(view === 'communications' ? styles.navActive : {}) }}><MessagesSquare size={19} /> Communications</button>
        <button onClick={() => setView('reports')} style={{ ...styles.navItem, ...(view === 'reports' ? styles.navActive : {}) }}><BarChart3 size={19} /> Reports & analytics</button>
        <button onClick={() => setView('profile')} style={{ ...styles.navItem, ...(view === 'profile' ? styles.navActive : {}) }}><UserRound size={19} /> My profile</button>
        <div className="crm-sidebar-identity" style={styles.identity}><strong>{user.name}</strong><span>Sales Manager</span></div>
      </aside>
      <main className="crm-role-main" style={styles.main}>
        <header className="crm-role-header" style={styles.header}>
          <div>
            <p style={styles.eyebrow}>{view === 'budget' ? 'SALES PRICING' : view === 'dashboard' ? 'SALES PERFORMANCE' : view === 'kpis' || view === 'reports' ? 'BUSINESS INTELLIGENCE' : view === 'clients' ? 'CLIENT MANAGEMENT' : view === 'exhibitions' ? 'EXHIBITION MANAGEMENT' : view === 'booths' ? 'BOOTH MANAGEMENT' : view === 'designs' ? 'DESIGN MANAGEMENT' : view === 'quotations' ? 'QUOTATION MANAGEMENT' : view === 'invoices' ? 'INVOICE MANAGEMENT' : view === 'tasks' ? 'TASK MANAGEMENT' : view === 'sales-files' ? 'LEAD DOCUMENT MANAGEMENT' : view === 'documents' ? 'DOCUMENT MANAGEMENT' : view === 'communications' ? 'COMMUNICATION MANAGEMENT' : 'ACCOUNT SETTINGS'}</p>
            <h1 style={styles.title}>{view === 'budget' ? 'Budget estimator' : view === 'dashboard' ? 'Team leads dashboard' : view === 'kpis' ? 'Business KPIs' : view === 'clients' ? 'Team client workspace' : view === 'exhibitions' ? 'Exhibition workspace' : view === 'booths' ? 'Booth inventory workspace' : view === 'designs' ? 'Design requests' : view === 'quotations' ? 'Quotation approval workspace' : view === 'invoices' ? 'Financial records workspace' : view === 'tasks' ? 'Team tasks & calendar' : view === 'sales-files' ? 'Sales file library' : view === 'documents' ? 'Team document library' : view === 'communications' ? 'Team communications' : view === 'reports' ? 'Reports & analytics' : 'My profile'}</h1>
          </div>
          <WorkspaceHeaderActions user={user} onProfile={() => setView('profile')} onSettings={() => setView('profile')} onLogout={onLogout} />
        </header>
        {view === 'dashboard' ? <BusinessDashboard /> : view === 'kpis' ? <KpiDashboard /> : view === 'clients' ? <ClientManagement /> : view === 'exhibitions' ? <ExhibitionManagement user={user} /> : view === 'booths' ? <BoothManagement user={user} /> : view === 'designs' ? <DesignCoordination user={user} /> : view === 'quotations' ? <QuotationManagement user={user} /> : view === 'budget' ? <BudgetEstimator /> : view === 'invoices' ? <InvoiceManagement user={user} /> : view === 'tasks' ? <TaskCalendar user={user} /> : view === 'sales-files' ? <SalesFiles /> : view === 'documents' ? <DocumentManagement /> : view === 'communications' ? <CommunicationManagement /> : view === 'reports' ? <ReportsAnalytics user={user} /> : <ManagerProfile user={user} onUserUpdated={onUserUpdated} />}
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
  identity: { display: 'grid', gap: 2, marginTop: 18, padding: '11px 13px', border: '1px solid #354d72', borderRadius: 9, color: '#dce5f9', fontSize: 12 },
  logout: { display: 'flex', alignItems: 'center', gap: 10, marginTop: 'auto', padding: '11px 12px', border: 0, background: 'transparent', color: '#b9c8df', cursor: 'pointer', fontSize: 14 },
  main: { flex: 1, minWidth: 0, maxWidth: 1220, margin: '0 auto', padding: '44px clamp(24px, 5vw, 68px) 64px' },
  header: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 20 },
  eyebrow: { color: '#2563eb', fontSize: 11, fontWeight: 800, letterSpacing: '.12em' },
  title: { margin: '7px 0 8px', color: '#13213a', fontSize: 'clamp(29px, 4vw, 42px)', fontWeight: 750, letterSpacing: '-.045em' },
  avatar: { flex: '0 0 auto', display: 'grid', placeItems: 'center', width: 44, height: 44, padding: 0, overflow: 'hidden', border: 0, borderRadius: '50%', background: '#dbeafe', color: '#1d4ed8', cursor: 'pointer', fontWeight: 800 },
  avatarImage: { width: '100%', height: '100%', objectFit: 'cover' },
};
