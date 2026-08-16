
import { useState } from 'react';
import LoginPage from './components/LoginPage';
import AdminDashboard from './components/AdminDashboard';
import UserDashboard from './components/UserDashboard';
import SalesManagerDashboard from './components/SalesManagerDashboard';
import SalesExecutiveDashboard from './components/SalesExecutiveDashboard';
import FinanceDashboard from './components/FinanceDashboard';
import ManagingDirectorDashboard from './components/ManagingDirectorDashboard';
import './components/StatusColors.css';
import './components/ContextualErrors.css';

export default function App() {
  const [user, setUser] = useState(() => {
    const saved = localStorage.getItem('user') || sessionStorage.getItem('user');
    return saved ? JSON.parse(saved) : null;
  });

  const handleLogout = () => {
    localStorage.clear();
    sessionStorage.clear();
    setUser(null);
  };

  const handleUserUpdated = (updatedUser) => {
    const storage = localStorage.getItem('user') ? localStorage : sessionStorage;
    storage.setItem('user', JSON.stringify(updatedUser));
    setUser(updatedUser);
  };

  if (user) {
    if (['Admin', 'Administrator'].includes(user.role)) {
      return <AdminDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    if (user.role === 'Sales Manager') {
      return <SalesManagerDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    if (user.role === 'Managing Director') {
      return <ManagingDirectorDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    if (user.role === 'Sales Executive') {
      return <SalesExecutiveDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    if (user.role === 'Finance Team') {
      return <FinanceDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
    }
    return <UserDashboard user={user} onLogout={handleLogout} onUserUpdated={handleUserUpdated} />;
  }

  return (
    <LoginPage onLogin={setUser} />
  );
}
