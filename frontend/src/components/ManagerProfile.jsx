import { Camera, Mail, Save, Trash2, UserRound } from 'lucide-react';
import { useState } from 'react';
import axios from 'axios';
import './SalesManagerDashboard.css';

const departments = ['', 'Sales', 'Admin', 'Finance', 'Design'];
const API_ROOT = 'http://localhost:8000';

export default function ManagerProfile({ user, onUserUpdated }) {
  const [form, setForm] = useState({ name: user.name, email: user.email, department: user.department || '' });
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const photoUrl = user.profile_photo ? `${API_ROOT}${user.profile_photo}` : null;
  const request = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || sessionStorage.getItem('token')}` } });

  const save = async (event) => {
    event.preventDefault(); setSaving(true); setMessage(''); setError('');
    try {
      const { data } = await axios.patch(`${API_ROOT}/auth/me`, form, request());
      onUserUpdated(data); setForm({ name: data.name, email: data.email, department: data.department || '' });
      setMessage('Profile updated successfully.');
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to update your profile.');
    } finally { setSaving(false); }
  };

  const upload = async (event) => {
    const [file] = event.target.files;
    event.target.value = '';
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) { setError('Use a JPG, PNG, or WebP image.'); return; }
    if (file.size > 5 * 1024 * 1024) { setError('Profile photo must be 5 MB or smaller.'); return; }
    setUploading(true); setMessage(''); setError('');
    try {
      const body = new FormData(); body.append('photo', file);
      const { data } = await axios.post(`${API_ROOT}/auth/me/profile-photo`, body, request());
      onUserUpdated(data); setMessage('Profile photo updated.');
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to upload the profile photo.');
    } finally { setUploading(false); }
  };

  const remove = async () => {
    setUploading(true); setMessage(''); setError('');
    try {
      const { data } = await axios.delete(`${API_ROOT}/auth/me/profile-photo`, request());
      onUserUpdated(data); setMessage('Profile photo removed.');
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to remove the profile photo.');
    } finally { setUploading(false); }
  };

  return <section className="manager-profile">
    <div className="profile-title"><p>MY ACCOUNT</p><h2>Profile settings</h2><span>View and update your personal information.</span></div>
    <div className="profile-layout">
      <aside className="profile-photo-card">
        <div className="large-profile-photo">{photoUrl ? <img src={photoUrl} alt={`${user.name}'s profile`} /> : <UserRound size={42} />}</div>
        <strong>{user.name}</strong><span>{user.role}</span>
        <label className="photo-action"><Camera size={15} />{uploading ? 'Uploading…' : 'Change photo'}<input type="file" accept="image/jpeg,image/png,image/webp" onChange={upload} disabled={uploading} /></label>
        {photoUrl && <button className="remove-photo" onClick={remove} disabled={uploading}><Trash2 size={14} /> Remove photo</button>}
        <small>JPG, PNG or WebP · 5 MB maximum</small>
      </aside>
      <form className="profile-form" onSubmit={save}>
        <h3>Personal information</h3>
        {message && <div className="profile-message success">{message}</div>}
        {error && <div className="profile-message error">{error}</div>}
        <label>Full name<div className="profile-input"><UserRound size={17} /><input value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} required /></div></label>
        <label>Email address<div className="profile-input"><Mail size={17} /><input type="email" value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} required /></div></label>
        <label>Department<select value={form.department} onChange={(event) => setForm({ ...form, department: event.target.value })}>{departments.map((item) => <option key={item} value={item}>{item || 'Select a department'}</option>)}</select></label>
        <label>Role<input value={user.role} disabled /></label>
        <button className="save-profile" type="submit" disabled={saving}><Save size={16} />{saving ? 'Saving…' : 'Save changes'}</button>
      </form>
    </div>
  </section>;
}
