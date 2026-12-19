import PunchPanel from "../reports/PunchPanel";
import { announceSessionChange } from '../../api/session';
import { useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Avatar, Icon, shortcuts } from '../../app/Navigation.jsx';
import { useAuth } from '../../context/AuthContext.jsx';
import { apiRequest } from '../../api/client.js';

export function AccountPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [editing, setEditing] = useState(false);
  const toggle = useRef(null);

  async function endSession(method, path, body) {
    setPending(true);
    setError('');
    try {
      await apiRequest(path, { method, body });
      announceSessionChange();
      navigate('/sign-in', { replace: true });
    } catch (failure) {
      if (failure.status === 401) navigate('/sign-in', { replace: true });
      else setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  function submitPassword(event) {
    event.preventDefault();
    endSession('PUT', '/api/v1/auth/password', Object.fromEntries(new FormData(event.currentTarget)));
  }

  function togglePassword() {
    setError('');
    setEditing(!editing);
    if (editing) toggle.current.focus();
  }

  return <section className="account-page">
    <h1>My account</h1>
    {["admin", "manager", "technical_staff", "instructor"].includes(user.role) && <PunchPanel staffId={user.userId} />}
    <p className="subtitle">Manage your profile, {user.role === 'student' ? 'training' : 'workspace'} and account security.</p>
    <div className="profile panel">
      <Avatar name={user.fullName} />
      <div>
        <div className="profile-name">
          <h2>{user.fullName}</h2>
          <span className="role-label">{user.role === 'admin' ? 'Owner' : user.role.replaceAll('_', ' ')}</span>
        </div>
        <p><Icon name="mail" size={16} />{user.email}</p>
        <p><Icon name="licence" size={16} />Operations ID #{user.userId}</p>
      </div>
    </div>
    <div className="account-options">
      <section className="panel">
        <h2>{user.role === 'student' ? 'My training' : 'Workspace shortcuts'}</h2>
        {shortcuts(user.role).map(([icon, to, label, description]) =>
          <Link key={to} to={to} className="action-row">
            <span className={'action-icon ' + icon}><Icon name={icon} /></span>
            <span><strong>{label}</strong><small>{description}</small></span>
            <Icon name="next" size={17} />
          </Link>)}
      </section>
      <section className="panel">
        <h2>Account security</h2>
        <button ref={toggle} type="button" className="action-row" aria-expanded={editing}
          aria-controls="password-form" onClick={togglePassword} disabled={pending}>
          <span className="action-icon"><Icon name="lock" /></span>
          <span><strong>Change password</strong><small>Update your sign-in password</small></span>
          <Icon name="next" size={17} />
        </button>
        <div id="password-form">
          {editing && <form className="auth-form" onSubmit={submitPassword}>
            <input type="text" className="sr-only" aria-label="Account email" autoComplete="username" value={user.email} readOnly tabIndex={-1} />
            <label>Current password<input name="current_password" type="password" autoFocus autoComplete="current-password" maxLength={128} required /></label>
            <label>New password<input name="new_password" type="password" autoComplete="new-password" minLength={15} maxLength={128} required aria-describedby="password-help" /></label>
            <small id="password-help">Use at least 15 characters. Saving signs you out.</small>
            <div className="flex flex-wrap gap-2">
              <button disabled={pending}>Save password and sign out</button>
              <button type="button" className="secondary" onClick={togglePassword} disabled={pending}>Cancel</button>
            </div>
          </form>}
        </div>
        {error && <p role="alert">{error}</p>}
        <button type="button" className="action-row logout" onClick={() => endSession('POST', '/api/v1/auth/logout')} disabled={pending}>
          <span className="action-icon"><Icon name="logout" /></span>
          <span><strong>Sign out</strong><small>End your session on this device</small></span>
          <Icon name="next" size={17} />
        </button>
      </section>
    </div>
  </section>;
}
