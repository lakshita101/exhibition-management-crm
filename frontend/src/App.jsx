
import { useState } from 'react';
import LoginPage from './components/LoginPage';
import AdminDashboard from './components/AdminDashboard';
import UserDashboard from './components/UserDashboard';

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

 if (user) {
return user.role === 'Administrator'                       
? <AdminDashboard user={user} onLogout={handleLogout} />
: <UserDashboard user={user} onLogout={handleLogout} />;
  }

  return (
    <LoginPage onLogin={setUser} />
  );
}
