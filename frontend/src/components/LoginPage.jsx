import { useEffect, useState } from 'react';
import { Eye, EyeOff, Lock, Mail, AlertCircle, CheckCircle2 } from 'lucide-react';
import axios from 'axios';

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PASSWORD_REGEX = /^.{8,}$/;

export default function LoginPage({ onLogin, sessionMessage = '' }) {
  const [formData, setFormData] = useState({
    email: '',
    password: '',
    rememberMe: false,
  });
  const [showPassword, setShowPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);      // ← NEW
  const [showConfirmPassword, setShowConfirmPassword] = useState(false); // ← NEW
  const [error, setError] = useState(sessionMessage);
  const [emailError, setEmailError] = useState('');
  const [loading, setLoading] = useState(false);
  const [blockedUntil, setBlockedUntil] = useState(null);
  const [currentTime, setCurrentTime] = useState(() => Date.now());

  // ← NEW: forgot-password flow
  const [mode, setMode] = useState('login'); // 'login' | 'forgot'
  const [resetEmail, setResetEmail] = useState('');
  const [resetStep, setResetStep] = useState('email');
  const [verificationCode, setVerificationCode] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [resetEmailError, setResetEmailError] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [resetErrors, setResetErrors] = useState({ password: '', confirm: '' });
  const [resetMessage, setResetMessage] = useState('');
  const [resetLoading, setResetLoading] = useState(false);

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
      setEmailError(value && !EMAIL_REGEX.test(value) ? 'Enter correct email format' : '');
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (lockoutActive) return;
    if (!EMAIL_REGEX.test(formData.email)) {
      setEmailError('Enter correct email format');
      return;
    }
    setError('');
    setLoading(true);

    try {
      const response = await axios.post('http://localhost:8000/auth/login', {
        email: formData.email,
        password: formData.password,
        remember_me: formData.rememberMe,
      });

      const { access_token, refresh_token, user } = response.data;
      const role = user.role;

      if (formData.rememberMe) {
        localStorage.setItem('token', access_token);
        localStorage.setItem('refresh_token', refresh_token);
        localStorage.setItem('user_role', role);
        localStorage.setItem('user', JSON.stringify(user));
      } else {
        sessionStorage.setItem('token', access_token);
        sessionStorage.setItem('refresh_token', refresh_token);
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

  const submitReset = async (e) => {
    e.preventDefault();
    const emailInvalid = !EMAIL_REGEX.test(resetEmail);
    setResetEmailError(emailInvalid ? 'Enter correct email format' : '');
    if (emailInvalid) return;
    if (resetStep === 'email') {
      setResetLoading(true); setResetMessage('');
      try {
        const { data } = await axios.post('http://localhost:8000/auth/forgot-password', { email: resetEmail });
        setResetMessage(data.message); setResetStep('code');
      } catch (err) { setResetMessage(err.response?.data?.detail || 'Unable to send verification code.'); }
      finally { setResetLoading(false); }
      return;
    }
    if (resetStep === 'code') {
      if (!/^\d{6}$/.test(verificationCode)) { setResetMessage('Enter the 6-digit code from your email.'); return; }
      setResetLoading(true); setResetMessage('');
      try {
        const { data } = await axios.post('http://localhost:8000/auth/verify-reset-code', { email: resetEmail, code: verificationCode });
        setResetToken(data.reset_token); setResetMessage(data.message); setResetStep('password');
      } catch (err) { setResetMessage(err.response?.data?.detail || 'Unable to verify the code.'); }
      finally { setResetLoading(false); }
      return;
    }
    const passwordInvalid = !PASSWORD_REGEX.test(newPassword);
    const mismatch = newPassword !== confirmPassword;
    setResetErrors({
      password: passwordInvalid ? 'Password must be at least 8 characters. Additional rules are checked when you reset it.' : '',
      confirm: mismatch ? 'Passwords do not match' : '',
    });
    if (emailInvalid || passwordInvalid || mismatch) return;

    setResetLoading(true);
    setResetMessage('');
    try {
      const { data } = await axios.post('http://localhost:8000/auth/reset-password', {
        token: resetToken,
        new_password: newPassword,
      });
      setResetMessage(data.message);
      setTimeout(() => {
        setMode('login');
        setResetEmail(''); setVerificationCode(''); setResetToken(''); setResetStep('email'); setNewPassword(''); setConfirmPassword(''); setResetMessage('');
      }, 1800);
    } catch (err) {
      setResetMessage(err.response?.data?.detail || 'Unable to reset password.');
    } finally {
      setResetLoading(false);
    }
  };

  const backToLogin = () => {
    setMode('login');
    setResetEmail(''); setResetEmailError('');
    setVerificationCode(''); setResetToken(''); setResetStep('email');
    setNewPassword(''); setConfirmPassword('');
    setResetErrors({ password: '', confirm: '' }); setResetMessage('');
  };

  if (mode === 'forgot') {
    return (
      <div style={{ maxWidth: '380px', margin: '60px auto', padding: '24px', border: '1px solid #e2e8f0', borderRadius: '10px', boxShadow: '0 4px 6px -1px rgba(0, 0, 0, 0.1)', fontFamily: 'sans-serif' }}>
        <h2 style={{ textAlign: 'center', marginBottom: '20px' }}>Reset password</h2>

        {resetMessage && (
          <div style={{ backgroundColor: resetMessage.toLowerCase().includes('success') || resetMessage.toLowerCase().includes('updated') ? '#f0fdf4' : '#fef2f2', border: `1px solid ${resetMessage.toLowerCase().includes('success') || resetMessage.toLowerCase().includes('updated') ? '#bbf7d0' : '#fecaca'}`, color: resetMessage.toLowerCase().includes('success') || resetMessage.toLowerCase().includes('updated') ? '#166534' : '#dc2626', padding: '10px', borderRadius: '6px', marginBottom: '15px', display: 'flex', alignItems: 'center', gap: '8px', fontSize: '14px' }}>
            {resetMessage.toLowerCase().includes('success') || resetMessage.toLowerCase().includes('updated') ? <CheckCircle2 size={18} /> : <AlertCircle size={18} />}
            <span>{resetMessage}</span>
          </div>
        )}

        <form onSubmit={submitReset} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div>
            <label style={{ display: 'block', marginBottom: '6px', fontSize: '14px', fontWeight: '500' }}>Email</label>
            {resetEmailError && <p style={{ margin: '4px 0 0', color: '#dc2626', fontSize: '12px' }}>{resetEmailError}</p>}
            <div style={{ position: 'relative' }}>
              <Mail size={18} style={{ position: 'absolute', left: '10px', top: '10px', color: '#9ca3af' }} />
              <input
                type="email"
                value={resetEmail}
                onChange={(e) => { setResetEmail(e.target.value); setResetEmailError(''); }}
                style={{ width: '100%', padding: '8px 8px 8px 36px', borderRadius: '6px', border: '1px solid #d1d5db', boxSizing: 'border-box' }}
                placeholder="you@example.com"
                required
                disabled={resetStep !== 'email'}
              />
            </div>
          </div>

          {resetStep === 'code' && <div>
            <label style={{ display: 'block', marginBottom: '6px', fontSize: '14px', fontWeight: '500' }}>Verification code</label>
            <input inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={verificationCode} onChange={(e) => setVerificationCode(e.target.value.replace(/\D/g, '').slice(0, 6))} style={{ width: '100%', padding: '10px', letterSpacing: '0.35em', textAlign: 'center', borderRadius: '6px', border: '1px solid #d1d5db', boxSizing: 'border-box' }} placeholder="000000" required />
          </div>}

          {resetStep === 'password' && <><div>
            <label style={{ display: 'block', marginBottom: '6px', fontSize: '14px', fontWeight: '500' }}>New password</label>
            {resetErrors.password && <p style={{ margin: '4px 0 0', color: '#dc2626', fontSize: '12px' }}>{resetErrors.password}</p>}
            <div style={{ position: 'relative' }}>
  <input
    type={showNewPassword ? 'text' : 'password'}
    value={newPassword}
    onChange={(e) => setNewPassword(e.target.value)}
    style={{ width: '100%', padding: '8px 36px 8px 10px', borderRadius: '6px', border: '1px solid #d1d5db', boxSizing: 'border-box' }}
    placeholder="••••••••"
    required
  />
  <button
    type="button"
    onClick={() => setShowNewPassword(!showNewPassword)}
    style={{ position: 'absolute', right: '10px', top: '8px', background: 'none', border: 'none', cursor: 'pointer', color: '#9ca3af' }}
  >
    {showNewPassword ? <EyeOff size={18} /> : <Eye size={18} />}
  </button>
</div>
          </div>

          <div>
            <label style={{ display: 'block', marginBottom: '6px', fontSize: '14px', fontWeight: '500' }}>Confirm password</label>
            {resetErrors.confirm && <p style={{ margin: '4px 0 0', color: '#dc2626', fontSize: '12px' }}>{resetErrors.confirm}</p>}
            <div style={{ position: 'relative' }}>
  <input
    type={showConfirmPassword ? 'text' : 'password'}
    value={confirmPassword}
    onChange={(e) => setConfirmPassword(e.target.value)}
    style={{ width: '100%', padding: '8px 36px 8px 10px', borderRadius: '6px', border: '1px solid #d1d5db', boxSizing: 'border-box' }}
    placeholder="••••••••"
    required
  />
  <button
    type="button"
    onClick={() => setShowConfirmPassword(!showConfirmPassword)}
    style={{ position: 'absolute', right: '10px', top: '8px', background: 'none', border: 'none', cursor: 'pointer', color: '#9ca3af' }}
  >
    {showConfirmPassword ? <EyeOff size={18} /> : <Eye size={18} />}
  </button>
</div>
          </div></>}

          <button type="submit" disabled={resetLoading} style={{ width: '100%', padding: '10px', backgroundColor: '#2563eb', color: '#fff', border: 'none', borderRadius: '6px', fontSize: '15px', fontWeight: '600', cursor: 'pointer' }}>
            {resetLoading ? 'Please wait…' : resetStep === 'email' ? 'Send verification code' : resetStep === 'code' ? 'Verify code' : 'Create new password'}
          </button>
          <button type="button" onClick={backToLogin} style={{ background: 'none', border: 'none', color: '#2563eb', cursor: 'pointer', fontSize: '14px' }}>
            Back to login
          </button>
        </form>
      </div>
    );
  }

  // Existing login screen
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
          {emailError && <p style={{ margin: '4px 0 0', color: '#dc2626', fontSize: '12px' }}>{emailError}</p>}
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
          <a href="#" onClick={(e) => { e.preventDefault(); setMode('forgot'); }} style={{ color: '#2563eb', textDecoration: 'none' }}>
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
