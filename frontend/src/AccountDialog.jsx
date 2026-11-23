import React, { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { authClient, forgetToken } from './auth.js';

// Set before leaving for Google, so the plan is saved to the account when the browser comes back.
export const CLAIM_PENDING = 'studyflow-claim-pending';

function GoogleMark() {
  return <svg viewBox="0 0 24 24" aria-hidden="true" className="google-mark">
    <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5a5.6 5.6 0 0 1-2.4 3.7v3h3.9c2.3-2.1 3.5-5.2 3.5-8.8z"/>
    <path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.1 0-5.8-2.1-6.7-5H1.3v3.1A12 12 0 0 0 12 24z"/>
    <path fill="#FBBC05" d="M5.3 14.3a7.2 7.2 0 0 1 0-4.6V6.6h-4a12 12 0 0 0 0 10.8l4-3.1z"/>
    <path fill="#EA4335" d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4A12 12 0 0 0 1.3 6.6l4 3.1c.9-2.9 3.6-4.9 6.7-4.9z"/>
  </svg>;
}

function friendly(error) {
  const message = (error?.message || '').toLowerCase();
  if (message.includes('invalid email or password') || message.includes('invalid password')) return 'That email and password don’t match. Try again, or create an account.';
  if (message.includes('already exists') || message.includes('already registered')) return 'An account with that email already exists. Sign in instead.';
  if (message.includes('password') && message.includes('short')) return 'Use a password with at least 8 characters.';
  if (message.includes('fetch') || message.includes('network')) return 'Couldn’t reach the sign-in service. Check your connection and try again.';
  return error?.message || 'Something went wrong. Please try again.';
}

export default function AccountDialog({ onClose, onSignedIn, initialMode = 'create' }) {
  const [mode, setMode] = useState(initialMode);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const dialogRef = useRef(null);

  useEffect(() => {
    dialogRef.current?.querySelector('input')?.focus();
    const onKey = (event) => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const result = mode === 'create'
        ? await authClient.signUp.email({ name: name.trim() || email.split('@')[0], email: email.trim(), password })
        : await authClient.signIn.email({ email: email.trim(), password });
      if (result?.error) throw result.error;
      forgetToken();
      await onSignedIn();
    } catch (failure) {
      setError(friendly(failure));
      setBusy(false);
    }
  }

  async function google() {
    setBusy(true);
    setError('');
    try {
      localStorage.setItem(CLAIM_PENDING, '1');
      const result = await authClient.signIn.social({ provider: 'google', callbackURL: `${window.location.origin}${window.location.pathname}` });
      if (result?.error) throw result.error;
    } catch (failure) {
      localStorage.removeItem(CLAIM_PENDING);
      setError(friendly(failure));
      setBusy(false);
    }
  }

  const creating = mode === 'create';
  return <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
    <form className="modal account-dialog" ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="account-heading" onSubmit={submit}>
      <div className="modal-head"><h2 id="account-heading">{creating ? 'Save your plan' : 'Sign in'}</h2><button type="button" className="icon-button" aria-label="Close" onClick={onClose}><X/></button></div>
      <p className="account-lede">{creating ? 'Create an account to keep this plan and open it on any device. Everything you’ve added stays.' : 'Sign in to open your saved plan on this device.'}</p>
      <button type="button" className="button button-quiet account-google" onClick={google} disabled={busy}><GoogleMark/> Continue with Google</button>
      <div className="account-or" aria-hidden="true"><span>or with email</span></div>
      {creating && <label>Name<input autoComplete="name" maxLength="60" value={name} onChange={(event) => setName(event.target.value)} placeholder="Ama Mensah"/></label>}
      <label>Email<input type="email" required autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)}/></label>
      <label>Password<input type="password" required minLength="8" autoComplete={creating ? 'new-password' : 'current-password'} value={password} onChange={(event) => setPassword(event.target.value)}/>{creating && <small className="account-hint">At least 8 characters.</small>}</label>
      {error && <div className="banner banner-error account-error" role="alert">{error}</div>}
      <div className="modal-actions account-actions">
        <button type="button" className="account-switch" onClick={() => { setMode(creating ? 'signin' : 'create'); setError(''); }}>{creating ? 'Already have an account? Sign in' : 'New here? Create an account'}</button>
        <button className="button button-ink" disabled={busy}>{busy ? 'One moment…' : creating ? 'Create account' : 'Sign in'}</button>
      </div>
      <p className="account-fine">We store your name and email to keep your plan. Please don’t add sensitive personal information.</p>
    </form>
  </div>;
}
