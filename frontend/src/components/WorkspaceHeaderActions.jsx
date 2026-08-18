import { LogOut, Search, Settings, UserRound } from 'lucide-react';
import { useState } from 'react';
import NotificationCenter from './NotificationCenter';
import './Module22UI.css';

export default function WorkspaceHeaderActions({ user, onProfile, onSettings, onLogout }) {
  const [query, setQuery] = useState('');
  const [searchMessage, setSearchMessage] = useState('');
  const photoUrl = user?.profile_photo ? `http://localhost:8000${user.profile_photo}` : null;

  const searchPage = (event) => {
    event.preventDefault();
    const value = query.trim();
    if (!value) return;
    const found = typeof window.find === 'function' ? window.find(value, false, false, true) : false;
    setSearchMessage(found ? `Showing “${value}”` : `No visible result for “${value}”`);
  };

  return (
    <div className="crm-header-actions">
      <form className="crm-page-search" role="search" onSubmit={searchPage}>
        <Search size={16} aria-hidden="true" />
        <label className="sr-only" htmlFor="crm-page-search">Search the current page</label>
        <input
          id="crm-page-search"
          value={query}
          onChange={(event) => { setQuery(event.target.value); setSearchMessage(''); }}
          placeholder="Search this page"
        />
        <span className="sr-only" aria-live="polite">{searchMessage}</span>
      </form>
      <NotificationCenter />
      <button type="button" className="crm-header-icon" onClick={onSettings || onProfile} aria-label="Open settings" title="Settings">
        <Settings size={19} />
      </button>
      <button type="button" className="crm-profile-control" onClick={onProfile} aria-label="Open my profile">
        <span className="crm-header-avatar">
          {photoUrl ? <img src={photoUrl} alt="" /> : <UserRound size={19} />}
        </span>
        <span className="crm-header-user"><strong>{user?.name || 'User'}</strong><small>{user?.role || 'Account'}</small></span>
      </button>
      <button type="button" className="crm-header-icon crm-logout-control" onClick={onLogout} aria-label="Sign out" title="Sign out">
        <LogOut size={19} />
      </button>
    </div>
  );
}
