import { useEffect, useState } from 'react';
import { Eye, EyeOff, Lock, Mail, AlertCircle } from 'lucide-react';
import axios from 'axios';

export default function LoginPage({ onLogin }) {
  const [formData, setFormData] = useState({
    email: '',
    password: '',
    rememberMe: false,
  });
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [blockedUntil, setBlockedUntil] = useState(null);
  const [currentTime, setCurrentTime] = useState(() => Date.now());

  const getSavedLockout = (email) => {
    const lockouts = JSON.parse(localStorage.getItem('login_lockouts') || '{}');
    const expiry = lockouts[email.trim().toLowerCase()];
    return expiry && expiry > Date.now() ? expiry : null;
  };

  const saveLockout = (email, expiry) => {
    const lockouts = JSON.parse(localStorage.getItem('login_lockouts') || '{}');
    lockouts[email.trim().toLowerCase()] = expiry;
    localStorage.setItem('login_lockouts', JSON.stringify(lockouts));
  };

  useEffect(() => {
    if (!blockedUntil) return undefined;
    const timer = window.setInterval(() => {
      const now = Date.now();
      setCurrentTime(now);
      if (now >= blockedUntil) {
        const lockouts = JSON.parse(localStorage.getItem('login_lockouts') || '{}');
        delete lockouts[formData.email.trim().toLowerCase()];
        localStorage.setItem('login_lockouts', JSON.stringify(lockouts));
        setBlockedUntil(null);
        setError('');
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [blockedUntil, formData.email]);

  const lockoutActive = Boolean(blockedUntil && currentTime < blockedUntil);
  const minutesRemaining = lockoutActive ? Math.ceil((blockedUntil - currentTime) / 60000) : 0;

  const handleChange = (e) => {
    const { name, value, type, checked } = e.target;
    setFormData((prev) => ({
      ...prev,
      [name]: type === 'checkbox' ? checked : value,
    }));
    if (name === 'email') {
      setBlockedUntil(getSavedLockout(value));
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (lockoutActive) return;
    setError('');
    setLoading(true);

    try {
      const response = await axios.post('http://localhost:8000/auth/login', {
        email: formData.email,
        password: formData.password,
        remember_me: formData.rememberMe,
      });

      const { access_token, user } = response.data;
      const role = user.role;

      if (formData.rememberMe) {
        localStorage.setItem('token', access_token);
        localStorage.setItem('user_role', role);
        localStorage.setItem('user', JSON.stringify(user));
      } else {
        sessionStorage.setItem('token', access_token);
        sessionStorage.setItem('user_role', role);
        sessionStorage.setItem('user', JSON.stringify(user));
      }

      onLogin(user);
    } catch (err) {
      if (err.response?.status === 423) {
        const detail = err.response.data.detail;
        const expiry = new Date(detail.locked_until).getTime();
        setBlockedUntil(expiry);
        setCurrentTime(Date.now());
        saveLockout(formData.email, expiry);
        setError(detail.message);
      } else if (err.response?.data?.detail) {
        setError(err.response.data.detail);
      } else {
        setError('Backend is offline. Run FastAPI server to connect!');
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: '380px', margin: '60px auto', padding: '24px', border: '1px solid #e2e8f0', borderRadius: '10px', boxShadow: '0 4px 6px -1px rgba(0, 0, 0, 0.1)', fontFamily: 'sans-serif' }}>
      <h2 style={{ textAlign: 'center', marginBottom: '20px' }}>Log In</h2>
      
      {error && (
        <div style={{ backgroundColor: '#fef2f2', border: '1px solid #fecaca', color: '#dc2626', padding: '10px', borderRadius: '6px', marginBottom: '15px', display: 'flex', alignItems: 'center', gap: '8px', fontSize: '14px' }}>
          <AlertCircle size={18} />
          <span>{error}{lockoutActive && ` (${minutesRemaining} minute${minutesRemaining === 1 ? '' : 's'} remaining)`}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
        <div>
          <label style={{ display: 'block', marginBottom: '6px', fontSize: '14px', fontWeight: '500' }}>Email</label>
          <div style={{ position: 'relative' }}>
            <Mail size={18} style={{ position: 'absolute', left: '10px', top: '10px', color: '#9ca3af' }} />
            <input
              type="email"
              name="email"
              required
              value={formData.email}
              onChange={handleChange}
              disabled={lockoutActive}
              style={{ width: '100%', padding: '8px 8px 8px 36px', borderRadius: '6px', border: '1px solid #d1d5db', boxSizing: 'border-box' }}
              placeholder="you@example.com"
            />
          </div>
        </div>

        <div>
          <label style={{ display: 'block', marginBottom: '6px', fontSize: '14px', fontWeight: '500' }}>Password</label>
          <div style={{ position: 'relative' }}>
            <Lock size={18} style={{ position: 'absolute', left: '10px', top: '10px', color: '#9ca3af' }} />
            <input
              type={showPassword ? 'text' : 'password'}
              name="password"
              required
              value={formData.password}
              onChange={handleChange}
              disabled={lockoutActive}
              style={{ width: '100%', padding: '8px 36px 8px 36px', borderRadius: '6px', border: '1px solid #d1d5db', boxSizing: 'border-box' }}
              placeholder="••••••••"
            />
            <button
              type="button"
              onClick={() => setShowPassword(!showPassword)}
              disabled={lockoutActive}
              style={{ position: 'absolute', right: '10px', top: '8px', background: 'none', border: 'none', cursor: 'pointer', color: '#9ca3af' }}
            >
              {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          </div>
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '14px' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              name="rememberMe"
              checked={formData.rememberMe}
              onChange={handleChange}
              disabled={lockoutActive}
            />
            Remember Me
          </label>
          <a href="#" onClick={(e) => { e.preventDefault(); alert('Forgot Password link clicked'); }} style={{ color: '#2563eb', textDecoration: 'none' }}>
            Forgot Password?
          </a>
        </div>

        <button
          type="submit"
          disabled={loading || lockoutActive}
          style={{ width: '100%', padding: '10px', backgroundColor: '#2563eb', color: '#fff', border: 'none', borderRadius: '6px', fontSize: '15px', fontWeight: '600', cursor: 'pointer' }}
        >
          {loading ? 'Logging in...' : lockoutActive ? `Account blocked · ${minutesRemaining}m` : 'Login'}
        </button>
      </form>
    </div>
  );
}

