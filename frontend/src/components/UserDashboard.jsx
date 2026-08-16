import { BarChart3, Camera, LogOut, Save, ShieldCheck, UserRound } from 'lucide-react';
import { useState } from 'react';
import axios from 'axios';
import InvoiceManagement from './InvoiceManagement';
import NotificationCenter from './NotificationCenter';
import ReportsAnalytics from './ReportsAnalytics';
import KpiDashboard from './KpiDashboard';

const departments = ['', 'Admin', 'Sales', 'Finance', 'Design'];

export default function UserDashboard({ user, onLogout, onUserUpdated }) {
  const [showProfile, setShowProfile] = useState(false);
  const [showReports, setShowReports] = useState(false);
  const [showKpis, setShowKpis] = useState(false);
  const [profile, setProfile] = useState({ name: user.name, email: user.email, department: user.department || '' });
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [photoToCrop, setPhotoToCrop] = useState(null);
  const [cropZoom, setCropZoom] = useState(1);

  const request = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || sessionStorage.getItem('token')}` } });
  const photoUrl = user.profile_photo ? `http://localhost:8000${user.profile_photo}` : null;

  const saveProfile = async (event) => {
    event.preventDefault();
    setSaving(true); setMessage(''); setError('');
    try {
      const { data } = await axios.patch('http://localhost:8000/auth/me', profile, request());
      onUserUpdated(data);
      setProfile({ name: data.name, email: data.email, department: data.department || '' });
      setMessage('Profile updated successfully.');
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to update your profile.');
    } finally { setSaving(false); }
  };

  const selectPhoto = (event) => {
    const [photo] = event.target.files;
    if (!photo) return;
    if (!photo.type.startsWith('image/')) {
      setError('Choose an image file.');
      return;
    }
    setPhotoToCrop({ file: photo, preview: URL.createObjectURL(photo) });
    setCropZoom(1);
    setError('');
    event.target.value = '';
  };

  const uploadPhoto = async () => {
    if (!photoToCrop) return;
    setUploading(true); setMessage(''); setError('');
    try {
      const image = new Image();
      const imageUrl = URL.createObjectURL(photoToCrop.file);
      await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = reject; image.src = imageUrl; });
      const canvas = document.createElement('canvas');
      canvas.width = 512; canvas.height = 512;
      const sourceSize = Math.min(image.naturalWidth, image.naturalHeight) / cropZoom;
      const sourceX = (image.naturalWidth - sourceSize) / 2;
      const sourceY = (image.naturalHeight - sourceSize) / 2;
      canvas.getContext('2d').drawImage(image, sourceX, sourceY, sourceSize, sourceSize, 0, 0, 512, 512);
      const croppedBlob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.9));
      URL.revokeObjectURL(imageUrl);
      if (!croppedBlob) throw new Error('Unable to crop the selected image.');
      const formData = new FormData();
      formData.append('photo', new File([croppedBlob], 'profile-photo.jpg', { type: 'image/jpeg' }));
      const { data } = await axios.post('http://localhost:8000/auth/me/profile-photo', formData, request());
      onUserUpdated(data);
      URL.revokeObjectURL(photoToCrop.preview);
      setPhotoToCrop(null);
      setMessage('Profile photo uploaded successfully.');
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to upload the profile photo.');
    } finally { setUploading(false); }
  };

  const removePhoto = async () => {
    setUploading(true); setMessage(''); setError('');
    try {
      const { data } = await axios.delete('http://localhost:8000/auth/me/profile-photo', request());
      onUserUpdated(data);
      setMessage('Profile photo removed.');
    } catch (requestError) {
      setError(requestError.response?.data?.detail || 'Unable to remove the profile photo.');
    } finally { setUploading(false); }
  };

  return (
    <main style={styles.page}>
      <header style={styles.header}>
        <div style={styles.brand}><ShieldCheck size={24} /> Dashboard</div>
        <div style={styles.headerActions}>
          <NotificationCenter />
          <button onClick={() => { setShowKpis((value) => !value); setShowReports(false); setShowProfile(false); }} style={styles.profileButton}><BarChart3 size={18} /> KPIs</button>
          <button onClick={() => { setShowReports((value) => !value); setShowKpis(false); setShowProfile(false); }} style={styles.profileButton}><BarChart3 size={18} /> Reports</button>
          <button onClick={() => setShowProfile((current) => !current)} style={styles.profileButton}><UserRound size={18} /> Profile</button>
          <button onClick={onLogout} style={styles.logout}><LogOut size={18} /> Sign out</button>
        </div>
      </header>
      <section style={styles.content}>
        <p style={styles.eyebrow}>YOUR DASHBOARD</p>
        <h1 style={styles.title}>Welcome, {user.name}</h1>
        <p style={styles.subtitle}>You are signed in and your account is active.</p>

        {showKpis && <KpiDashboard />}
        {showReports && <ReportsAnalytics user={user} />}

        {user.role === 'Finance Team' && <InvoiceManagement />}

        {showProfile && <section style={styles.profilePanel}>
          <div style={styles.photoColumn}>
            <div style={styles.avatar}>{photoToCrop ? <img src={photoToCrop.preview} alt="Profile crop preview" style={{ ...styles.avatarImage, transform: `scale(${cropZoom})` }} /> : photoUrl ? <img src={photoUrl} alt={`${user.name}'s profile`} style={styles.avatarImage} /> : <UserRound size={34} />}</div>
            <label style={styles.uploadButton}><Camera size={16} /> Choose photo<input type="file" accept="image/*" onChange={selectPhoto} disabled={uploading} style={styles.fileInput} /></label>
            {photoToCrop && <div style={styles.cropTools}><label style={styles.zoomLabel}>Crop zoom<input type="range" min="1" max="3" step="0.1" value={cropZoom} onChange={(event) => setCropZoom(Number(event.target.value))} /></label><button type="button" onClick={uploadPhoto} disabled={uploading} style={styles.cropButton}>{uploading ? 'Uploading…' : 'Crop & upload'}</button></div>}
            {photoUrl && !photoToCrop && <button type="button" onClick={removePhoto} disabled={uploading} style={styles.removeButton}>Remove photo</button>}
            <p style={styles.helpText}>Choose any image · 5 MB maximum</p>
          </div>
          <form onSubmit={saveProfile} style={styles.form}>
            <h2 style={styles.cardTitle}>Edit profile</h2>
            {message && <p style={styles.success}>{message}</p>}
            {error && <p style={styles.error}>{error}</p>}
            <label style={styles.label}>Full name<input name="name" value={profile.name} onChange={(event) => setProfile({ ...profile, name: event.target.value })} required style={styles.input} /></label>
            <label style={styles.label}>Email ID<input name="email" type="email" value={profile.email} onChange={(event) => setProfile({ ...profile, email: event.target.value })} required style={styles.input} /></label>
            <label style={styles.label}>Department<select name="department" value={profile.department} onChange={(event) => setProfile({ ...profile, department: event.target.value })} style={styles.input}>{departments.map((department) => <option key={department} value={department}>{department || 'Select a department'}</option>)}</select></label>
            <button type="submit" disabled={saving} style={styles.saveButton}><Save size={16} /> {saving ? 'Saving…' : 'Save profile'}</button>
          </form>
        </section>}

        <article style={{ ...styles.card, cursor: 'pointer' }} onClick={() => setShowProfile(true)} role="button" tabIndex={0} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') setShowProfile(true); }}>
          <div style={styles.icon}>{photoUrl ? <img src={photoUrl} alt="Profile" style={styles.smallAvatarImage} /> : <UserRound size={24} />}</div>
          <div style={styles.accountContent}>
            <h2 style={styles.cardTitle}>Account details</h2>
            <dl style={styles.details}>
              <div style={styles.detailItem}><dt style={styles.detailLabel}>Email ID</dt><dd style={styles.detailValue}>{user.email}</dd></div>
              <div style={styles.detailItem}><dt style={styles.detailLabel}>Department</dt><dd style={styles.detailValue}>{user.department || 'Not assigned'}</dd></div>
              <div style={styles.detailItem}><dt style={styles.detailLabel}>Role</dt><dd style={styles.detailValue}><span style={styles.role}>{user.role}</span></dd></div>
            </dl>
          </div>
        </article>
      </section>
    </main>
  );
}

const styles = {
  page: { minHeight: '100vh', background: '#f8fafc', color: '#172033', fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif' }, header: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '20px clamp(22px, 6vw, 80px)', background: '#111c35', color: 'white' }, brand: { display: 'flex', alignItems: 'center', gap: 9, fontSize: 18, fontWeight: 750 }, headerActions: { display: 'flex', alignItems: 'center', gap: 9 }, profileButton: { display: 'flex', alignItems: 'center', gap: 8, border: '1px solid #425476', borderRadius: 7, padding: '9px 12px', background: '#24375d', color: 'white', cursor: 'pointer', fontSize: 14 }, logout: { display: 'flex', alignItems: 'center', gap: 8, border: '1px solid #425476', borderRadius: 7, padding: '9px 12px', background: 'transparent', color: 'white', cursor: 'pointer', fontSize: 14 }, content: { maxWidth: 860, margin: '0 auto', padding: '64px 28px' }, eyebrow: { margin: 0, color: '#64748b', fontSize: 12, fontWeight: 750, letterSpacing: '.1em' }, title: { margin: '7px 0', color: '#172033', fontSize: 'clamp(30px, 5vw, 46px)', letterSpacing: '-.045em' }, subtitle: { margin: 0, color: '#64748b', fontSize: 16 }, profilePanel: { display: 'grid', gridTemplateColumns: '190px minmax(0, 1fr)', gap: 28, marginTop: 30, padding: 26, border: '1px solid #bfdbfe', borderRadius: 13, background: 'white' }, photoColumn: { display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center' }, avatar: { display: 'grid', placeItems: 'center', width: 96, height: 96, overflow: 'hidden', borderRadius: '50%', background: '#dbeafe', color: '#2563eb' }, avatarImage: { width: '100%', height: '100%', objectFit: 'cover' }, uploadButton: { display: 'flex', alignItems: 'center', gap: 6, marginTop: 14, padding: '8px 10px', borderRadius: 7, background: '#eff6ff', color: '#1d4ed8', cursor: 'pointer', fontSize: 13, fontWeight: 650 }, cropTools: { display: 'grid', gap: 8, width: '100%', marginTop: 10 }, zoomLabel: { display: 'grid', gap: 4, color: '#64748b', fontSize: 12 }, cropButton: { border: 0, borderRadius: 7, padding: '8px 10px', background: '#2563eb', color: 'white', cursor: 'pointer', fontSize: 12, fontWeight: 700 }, removeButton: { marginTop: 9, border: 0, background: 'transparent', color: '#dc2626', cursor: 'pointer', fontSize: 12, fontWeight: 650 }, fileInput: { display: 'none' }, helpText: { margin: '8px 0 0', color: '#94a3b8', fontSize: 11 }, form: { minWidth: 0 }, card: { display: 'grid', gridTemplateColumns: '64px minmax(0, 1fr)', alignItems: 'center', gap: 20, marginTop: 34, padding: '24px 28px', border: '1px solid #e2e8f0', borderRadius: 13, background: 'white', boxShadow: '0 4px 20px rgba(15,23,42,.05)' }, icon: { display: 'grid', placeItems: 'center', width: 64, height: 64, overflow: 'hidden', borderRadius: '50%', background: '#dbeafe', color: '#2563eb' }, smallAvatarImage: { width: '100%', height: '100%', objectFit: 'cover' }, accountContent: { minWidth: 0 }, cardTitle: { margin: '0 0 18px', color: '#172033', fontSize: 18 }, details: { display: 'grid', gridTemplateColumns: 'repeat(3, minmax(130px, 1fr))', gap: 24, margin: 0 }, detailItem: { minWidth: 0 }, detailLabel: { color: '#64748b', fontSize: 12, fontWeight: 700, letterSpacing: '.04em', textTransform: 'uppercase' }, detailValue: { margin: '6px 0 0', color: '#1e293b', fontSize: 15, fontWeight: 600, overflowWrap: 'anywhere' }, role: { padding: '4px 9px', borderRadius: 12, background: '#eff6ff', color: '#1d4ed8', fontSize: 13, fontWeight: 650 }, label: { display: 'grid', gap: 6, marginBottom: 13, color: '#475569', fontSize: 13, fontWeight: 650 }, input: { width: '100%', boxSizing: 'border-box', padding: '9px 10px', border: '1px solid #cbd5e1', borderRadius: 7, background: 'white', color: '#172033', font: 'inherit', fontSize: 14 }, saveButton: { display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 7, padding: '10px 14px', border: 0, borderRadius: 7, background: '#2563eb', color: 'white', cursor: 'pointer', fontWeight: 700 }, success: { margin: '0 0 12px', padding: 9, borderRadius: 7, background: '#f0fdf4', color: '#166534', fontSize: 13 }, error: { margin: '0 0 12px', padding: 9, borderRadius: 7, background: '#fef2f2', color: '#b91c1c', fontSize: 13 },
};
