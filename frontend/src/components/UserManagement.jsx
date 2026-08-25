import { useEffect, useState } from 'react';
import { KeyRound, Pencil, Plus, Power, Trash2, Users } from 'lucide-react';
import axios from 'axios';

const API_URL = 'http://localhost:8000/api/admin/users';
const emptyForm = { name: '', email: '', password: '', department: '', role: '' };   // ← CHANGED (role default was 'User', now empty)
const ROLES_BY_DEPARTMENT = {
  Management: ['Administrator', 'Managing Director'],
  Sales: ['Sales Manager', 'Sales Executive'],
  Finance: ['Finance Team'],
  Design: ['Design Team'],
};
const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;                                     // ← NEW
const PASSWORD_REGEX = /^.{8,}$/;

export default function UserManagement() {
  const [users, setUsers] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [editingId, setEditingId] = useState(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState({ email: '', password: '' });        // ← NEW
  const currentUserId = (() => {
    const savedUser = localStorage.getItem('user') || sessionStorage.getItem('user');
    return savedUser ? JSON.parse(savedUser).id : null;
  })();

  const request = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || sessionStorage.getItem('token')}` } });
  const loadUsers = async () => {
    try { setUsers((await axios.get(API_URL, request())).data); }
    catch (err) { setError(err.response?.data?.detail || 'Unable to load users.'); }
  };
  useEffect(() => {
    let cancelled = false;
    const token = localStorage.getItem('token') || sessionStorage.getItem('token');
    axios.get(API_URL, { headers: { Authorization: `Bearer ${token}` } })
      .then(({ data }) => { if (!cancelled) setUsers(data); })
      .catch((err) => { if (!cancelled) setError(err.response?.data?.detail || 'Unable to load users.'); });
    return () => { cancelled = true; };
  }, []);

  const showResult = (text) => { setMessage(text); setError(''); };

  const handleChange = (event) => {                                                  // ← CHANGED (added validation)
    const { name, value } = event.target;
    setForm((current) => ({
      ...current,
      [name]: value,
      ...(name === 'department' ? { role: '' } : {}),
    }));

    if (name === 'email') {                                                           // ← NEW
      setFieldErrors((current) => ({                                                  // ← NEW
        ...current,                                                                   // ← NEW
        email: value && !EMAIL_REGEX.test(value) ? 'Enter correct email format' : '', // ← NEW
      }));                                                                            // ← NEW
    }                                                                                 // ← NEW
    if (name === 'password') {                                                        // ← NEW
      setFieldErrors((current) => ({                                                  // ← NEW
        ...current,                                                                   // ← NEW
        password: value && !PASSWORD_REGEX.test(value)                                // ← NEW
          ? 'Password must be at least 8 characters. Additional rules are checked when you save.'
          : '',                                                                       // ← NEW
      }));                                                                            // ← NEW
    }                                                                                 // ← NEW
  };

  const startEdit = (user) => {
    setEditingId(user.id);
    setForm({ name: user.name, email: user.email, password: '', department: user.department || '', role: user.role });
    setMessage(''); setError(''); setFieldErrors({ email: '', password: '' });        // ← CHANGED (clear field errors too)
  };
  const cancelEdit = () => { setEditingId(null); setForm(emptyForm); setFieldErrors({ email: '', password: '' }); };  // ← CHANGED

  const submit = async (event) => {
    event.preventDefault();

    const emailInvalid = !EMAIL_REGEX.test(form.email);                              // ← NEW
    const passwordInvalid = !editingId && !PASSWORD_REGEX.test(form.password);        // ← NEW
    if (emailInvalid || passwordInvalid) {                                            // ← NEW
      setFieldErrors({                                                                // ← NEW
        email: emailInvalid ? 'Enter correct email format' : '',                      // ← NEW
        password: passwordInvalid ? 'Password must be at least 8 characters. Additional rules are checked when you save.' : '',
      });                                                                             // ← NEW
      return;                                                                         // ← NEW
    }                                                                                 // ← NEW

    try {
      if (editingId) {
        const { password, ...changes } = form;
        await axios.patch(`${API_URL}/${editingId}`, changes, request());
        if (password) await axios.post(`${API_URL}/${editingId}/reset-password`, { new_password: password }, request());
        showResult('User updated.');
      } else {
        await axios.post(API_URL, form, request());
        showResult('User created.');
      }
      cancelEdit(); await loadUsers();
    } catch (err) { setError(err.response?.data?.detail || 'Unable to save the user.'); }
  };
  const setActive = async (user) => {
    try { await axios.patch(`${API_URL}/${user.id}/status`, { is_active: !user.is_active }, request()); showResult(`Account ${user.is_active ? 'deactivated' : 'activated'}.`); await loadUsers(); }
    catch (err) { setError(err.response?.data?.detail || 'Unable to change account status.'); }
  };
  const resetPassword = async (user) => {
    const newPassword = window.prompt(`New password for ${user.email}:`);
    if (!newPassword) return;
    if (!PASSWORD_REGEX.test(newPassword)) {                                          // ← NEW
      setError('Password must be at least 8 characters. Additional rules are checked when you save.');
      return;                                                                         // ← NEW
    }                                                                                 // ← NEW
    try { await axios.post(`${API_URL}/${user.id}/reset-password`, { new_password: newPassword }, request()); showResult('Password reset successfully.'); }
    catch (err) { setError(err.response?.data?.detail || 'Unable to reset password.'); }
  };
  const remove = async (user) => {
    if (!window.confirm(`Delete ${user.email}? This cannot be undone.`)) return;
    try { await axios.delete(`${API_URL}/${user.id}`, request()); showResult('User deleted.'); await loadUsers(); }
    catch (err) { setError(err.response?.data?.detail || 'Unable to delete user.'); }
  };

  return <section style={styles.layout}>
    <div style={styles.panel}>
      <div style={styles.header}><div><h2 style={styles.title}>User management</h2></div><span style={styles.count}><Users size={16} /> {users.length} users</span></div>
      {message && <p style={styles.success}>{message}</p>}
      {error && <p style={styles.error}>{error}</p>}
      <div style={styles.tableWrap}><table style={styles.table}><thead><tr><th>Name</th><th>Department</th><th>Role</th><th>Status</th><th aria-label="Actions" /></tr></thead><tbody>{users.map((user) => { const isCurrentUser = user.id === currentUserId; return <tr key={user.id}><td><strong>{user.name}</strong><br /><span style={styles.email}>{user.email}</span></td><td>{user.department || '—'}</td><td><span style={styles.role}>{user.role}</span></td><td><span style={{ ...styles.status, ...(user.is_active ? styles.active : styles.inactive) }}>{user.is_active ? 'Active' : 'Inactive'}</span></td><td style={styles.actions}><button title="Edit user" onClick={() => startEdit(user)}><Pencil size={16} /></button><button title="Reset password" onClick={() => resetPassword(user)}><KeyRound size={16} /></button>{isCurrentUser ? <span style={styles.currentAccount}>Current admin</span> : <><button title={user.is_active ? 'Deactivate account' : 'Activate account'} onClick={() => setActive(user)} style={styles.statusButton}><Power size={15} /> {user.is_active ? 'Deactivate' : 'Activate'}</button><button title="Delete user" onClick={() => remove(user)}><Trash2 size={16} /></button></>}</td></tr>; })}</tbody></table></div>
    </div>
    <form onSubmit={submit} style={styles.form}>
      <div style={styles.formHeading}><h2 style={styles.title}>{editingId ? 'Edit user' : 'Create user'}</h2>{editingId && <button type="button" onClick={cancelEdit} style={styles.cancel}>Cancel</button>}</div>
      <Field label="Full name" name="name" value={form.name} onChange={handleChange} required />
      <Field label="Email address" name="email" type="email" value={form.email} onChange={handleChange} required />
      {fieldErrors.email && <p style={styles.fieldError}>{fieldErrors.email}</p>}     {/* ← NEW */}
      <Field label={editingId ? 'New password (optional)' : 'Temporary password'} name="password" type="password" value={form.password} onChange={handleChange} required={!editingId} />
      {fieldErrors.password && <p style={styles.fieldError}>{fieldErrors.password}</p>}  {/* ← NEW */}
      <label style={styles.label}>Department
        <select name="department" value={form.department} onChange={handleChange} style={styles.input}>
          <option value="">Select a department</option>
          <option value="Management">Management</option>
          <option value="Sales">Sales</option>
          <option value="Finance">Finance</option>
          <option value="Design">Design</option>
        </select>
      </label>
      <label style={styles.label}>Role
        <select name="role" value={form.role} onChange={handleChange} style={styles.input} disabled={!form.department}>
          <option value="">{form.department ? 'Select a role' : 'Select department first'}</option>
          {(ROLES_BY_DEPARTMENT[form.department] || []).map((r) => (
            <option key={r} value={r}>{r === 'Sales Executive' ? `↳ ${r}` : r}</option>
          ))}
        </select>
      </label>
      <button style={styles.submit} type="submit"><Plus size={17} /> {editingId ? 'Save changes' : 'Create user'}</button>
    </form>
  </section>;
}

function Field({ label, ...props }) { return <label style={styles.label}>{label}<input {...props} style={styles.input} /></label>; }

const styles = {
  layout: { display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 22, width: '100%' }, panel: { order: 2, minWidth: 0, padding: 22, border: '1px solid #e5eaf1', borderRadius: 12, background: 'white' }, header: { display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'start', marginBottom: 20 }, title: { margin: 0, fontSize: 18, color: '#172033' }, muted: { margin: '5px 0 0', color: '#64748b', fontSize: 13 }, count: { display: 'flex', gap: 6, alignItems: 'center', color: '#475569', fontSize: 13, whiteSpace: 'nowrap' }, success: { gridColumn: '1 / -1', padding: 10, borderRadius: 7, background: '#f0fdf4', color: '#166534', fontSize: 13 }, error: { gridColumn: '1 / -1', padding: 10, borderRadius: 7, background: '#fef2f2', color: '#b91c1c', fontSize: 13 }, tableWrap: { width: '100%', overflowX: 'auto' }, table: { width: '100%', minWidth: 850, borderCollapse: 'collapse', fontSize: 13, color: '#475569' }, email: { color: '#94a3b8', fontSize: 12 }, role: { padding: '4px 8px', borderRadius: 12, background: '#eff6ff', color: '#1d4ed8', fontSize: 12, fontWeight: 600 }, status: { padding: '4px 8px', borderRadius: 12, fontSize: 12, fontWeight: 650 }, active: { background: '#dcfce7', color: '#15803d' }, inactive: { background: '#f1f5f9', color: '#64748b' }, actions: { display: 'flex', alignItems: 'center', gap: 4 }, statusButton: { display: 'flex', alignItems: 'center', gap: 4, padding: '5px 8px', border: '1px solid #cbd5e1', borderRadius: 6, background: 'white', color: '#334155', cursor: 'pointer', fontSize: 11 }, currentAccount: { color: '#64748b', fontSize: 11, fontWeight: 600, whiteSpace: 'nowrap' }, form: { order: 1, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', alignItems: 'end', gap: '0 16px', width: '100%', padding: 22, border: '1px solid #e5eaf1', borderRadius: 12, background: 'white' }, formHeading: { gridColumn: '1 / -1', display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 18 }, cancel: { border: 0, background: 'transparent', color: '#2563eb', cursor: 'pointer' }, label: { display: 'grid', gap: 6, marginBottom: 14, color: '#475569', fontSize: 13, fontWeight: 600 }, input: { width: '100%', boxSizing: 'border-box', padding: '9px 10px', border: '1px solid #cbd5e1', borderRadius: 7, background: 'white', color: '#172033', font: 'inherit', fontSize: 14 }, submit: { display: 'flex', justifyContent: 'center', alignItems: 'center', gap: 7, minHeight: 40, marginBottom: 14, padding: '10px 18px', border: 0, borderRadius: 7, background: 'var(--crm-primary)', color: 'var(--crm-primary-text, white)', cursor: 'pointer', fontWeight: 700 },
  fieldError: { margin: '-8px 0 10px', color: '#b91c1c', fontSize: 12 },              // ← NEW
};
