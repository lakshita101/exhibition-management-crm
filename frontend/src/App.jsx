
import { useEffect, useState } from 'react';
import LoginPage from './components/LoginPage';
import AdminDashboard from './components/AdminDashboard';
import UserDashboard from './components/UserDashboard';
import SalesManagerDashboard from './components/SalesManagerDashboard';
import SalesExecutiveDashboard from './components/SalesExecutiveDashboard';
import FinanceDashboard from './components/FinanceDashboard';
import ManagingDirectorDashboard from './components/ManagingDirectorDashboard';
import DesignTeamDashboard from './components/DesignTeamDashboard';
import './components/StatusColors.css';
import './components/ContextualErrors.css';
import './components/Module22UI.css';
import { clearAuthStorage, revokeCurrentSession } from './authClient';
import { startRuntimeSettingsSync } from './brandingService';

export default function App() {
  const [user, setUser] = useState(() => {
    const saved = localStorage.getItem('user') || sessionStorage.getItem('user');
    return saved ? JSON.parse(saved) : null;
  });
  const [sessionMessage, setSessionMessage] = useState('');

  useEffect(() => {
    const stopSettingsSync=startRuntimeSettingsSync();
    const expired = (event) => {
      setSessionMessage(event.detail || 'Your session expired. Please sign in again.');
      setUser(null);
    };
    window.addEventListener('crm:session-expired', expired);
    return () => {stopSettingsSync();window.removeEventListener('crm:session-expired', expired);};
  }, []);

  const handleLogout = async () => {
    await revokeCurrentSession();
    clearAuthStorage();
    setSessionMessage('');
    setUser(null);
  };

  const handleUserUpdated = (updatedUser) => {
    const storage = localStorage.getItem('user') ? localStorage : sessionStorage;
    storage.setItem('user', JSON.stringify(updatedUser));
    setUser(updatedUser);
  };

  if (user) {
    let dashboard;
    if (['Admin', 'Administrator'].includes(user.role)) {
      dashboard = <AdminDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    else if (user.role === 'Sales Manager') {
      dashboard = <SalesManagerDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    else if (user.role === 'Managing Director') {
      dashboard = <ManagingDirectorDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    else if (user.role === 'Sales Executive') {
      dashboard = <SalesExecutiveDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    else if (user.role === 'Finance Team') {
      dashboard = <FinanceDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    else if (user.role === 'Design Team') {
      dashboard = <DesignTeamDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    else dashboard = <UserDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;

    return <div className="crm-application"><a className="crm-skip-link" href="#crm-workspace">Skip to main content</a><div id="crm-workspace" tabIndex="-1">{dashboard}</div><footer className="crm-app-footer"><span>Globesctive Exhibition CRM · Version 1.0.0</span><nav aria-label="Legal"><a href="#privacy">Privacy Policy</a><a href="#terms">Terms of Use</a></nav><span>© 2026 Globesctive Exhibition</span></footer></div>;
  }

  return (
    <LoginPage sessionMessage={sessionMessage} onLogin={(loggedInUser) => { setSessionMessage(''); setUser(loggedInUser); }} />
  );
}
