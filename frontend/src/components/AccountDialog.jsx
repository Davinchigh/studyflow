// Sign-in, sign-up, email codes, and password reset. StudyFlow still works without an account.
import React, { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { authClient, forgetToken } from '../api/auth.js';

// Set before leaving for Google, so the plan is saved to the account when the browser comes back.
export const CLAIM_PENDING = 'studyflow-claim-pending';

/** Google's mark, used on the Continue with Google button. */
function GoogleMark() {
  return <svg viewBox="0 0 24 24" aria-hidden="true" className="google-mark">
    <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5a5.6 5.6 0 0 1-2.4 3.7v3h3.9c2.3-2.1 3.5-5.2 3.5-8.8z"/>
    <path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.1 0-5.8-2.1-6.7-5H1.3v3.1A12 12 0 0 0 12 24z"/>
    <path fill="#FBBC05" d="M5.3 14.3a7.2 7.2 0 0 1 0-4.6V6.6h-4a12 12 0 0 0 0 10.8l4-3.1z"/>
    <path fill="#EA4335" d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4A12 12 0 0 0 1.3 6.6l4 3.1c.9-2.9 3.6-4.9 6.7-4.9z"/>
  </svg>;
}

/** Turn a Neon Auth error into a short sentence the student can act on. */
function friendly(error) {
  const message = (error?.message || '').toLowerCase();
  if (message.includes('invalid email or password') || message.includes('invalid password')) return 'That email and password don’t match. Try again, or create an account.';
  if (message.includes('already exists') || message.includes('already registered')) return 'An account with that email already exists. Sign in instead.';
  if (message.includes('password') && message.includes('short')) return 'Use a password with at least 8 characters.';
  if (message.includes('invalid otp') || message.includes('invalid code')) return 'That code doesn’t match. Check the latest email and try again.';
  if (message.includes('otp expired') || message.includes('expired')) return 'That code has expired. Send a new one.';
  if (message.includes('too many')) return 'Too many tries. Wait a minute, then send a new code.';
  if (message.includes('fetch') || message.includes('network')) return 'Couldn’t reach the sign-in service. Check your connection and try again.';
  return error?.message || 'Something went wrong. Please try again.';
}

// Where a password-reset link brings people back. Neon adds &token=... (or &error=INVALID_TOKEN).
export function resetReturnUrl() {
  return `${window.location.origin}${window.location.pathname}?reset=1`;
}

/** Sign-in dialog covering create, sign-in, email codes, and password reset. */
export default function AccountDialog({ onClose, onSignedIn, initialMode = 'create', resetToken = '', notice = '', fresh = false }) {
  const [mode, setMode] = useState(initialMode);
  const [message, setMessage] = useState(notice);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const dialogRef = useRef(null);

  useEffect(() => {
    dialogRef.current?.querySelector('input')?.focus();
    const onKey = (event) => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  /** Switch the dialog to another step and clear the last error. */
  function go(next) {
    setMode(next);
    setError('');
    setMessage('');
    setCode('');
    if (next !== 'verify') setPassword('');
  }

  // Email sign-up needs the 6-digit code Neon emails out before the account can sign in.
  /** Ask Neon to email a 6-digit verification code. */
  async function sendCode() {
    const result = await authClient.emailOtp.sendVerificationOtp({ email: email.trim(), type: 'email-verification' });
    if (result?.error) throw result.error;
  }

  /** True when sign-in failed because the email is not confirmed yet. */
  function notVerified(failure) {
    const text = `${failure?.code || ''} ${failure?.message || ''}`.toLowerCase();
    return text.includes('email_not_verified') || text.includes('not verified');
  }

  /** Send another verification code. */
  async function resend() {
    setBusy(true);
    setError('');
    try {
      await sendCode();
      setMessage(`New code sent to ${email.trim()}.`);
    } catch (failure) {
      setError(friendly(failure));
    }
    setBusy(false);
  }

  /** Handle the current step: create, sign in, verify, or reset. */
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    if (mode === 'forgot') {
      try {
        const result = await authClient.requestPasswordReset({ email: email.trim(), redirectTo: resetReturnUrl() });
        if (result?.error) throw result.error;
        setMode('sent');
      } catch (failure) {
        setError(friendly(failure));
      }
      setBusy(false);
      return;
    }
    if (mode === 'verify') {
      try {
        const result = await authClient.emailOtp.verifyEmail({ email: email.trim(), otp: code.trim() });
        if (result?.error) throw result.error;
        if (!result?.data?.session) {
          const signedIn = await authClient.signIn.email({ email: email.trim(), password });
          if (signedIn?.error) throw signedIn.error;
        }
        forgetToken();
        await onSignedIn();
      } catch (failure) {
        setError(friendly(failure));
        setBusy(false);
      }
      return;
    }
    if (mode === 'reset') {
      try {
        const result = await authClient.resetPassword({ newPassword: password, token: resetToken });
        if (result?.error) throw result.error;
        go('signin');
        setMessage('Password changed. Sign in with your new password.');
      } catch (failure) {
        const text = (failure?.message || '').toLowerCase();
        setError(text.includes('token') ? 'This reset link has expired or was already used. Ask for a new one.' : friendly(failure));
      }
      setBusy(false);
      return;
    }
    try {
      const result = mode === 'create'
        ? await authClient.signUp.email({ name: name.trim() || email.split('@')[0], email: email.trim(), password })
        : await authClient.signIn.email({ email: email.trim(), password });
      if (result?.error) throw result.error;
      if (mode === 'create' && result?.data?.user && !result.data.user.emailVerified) {
        setMode('verify');
        setMessage('');
        setBusy(false);
        return;
      }
      forgetToken();
      await onSignedIn();
    } catch (failure) {
      if (mode === 'signin' && notVerified(failure)) {
        try { await sendCode(); } catch { /* they can press Send a new code */ }
        setMode('verify');
        setMessage('Your email isn’t confirmed yet, so we’ve sent you a new code.');
      } else {
        setError(friendly(failure));
      }
      setBusy(false);
    }
  }

  /** Leave for Google sign-in, remembering to save the plan on return. */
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
  const heading = { create: fresh ? 'Create your account' : 'Save your plan', signin: 'Sign in', forgot: 'Reset your password', sent: 'Check your email', reset: 'Choose a new password', verify: 'Confirm your email' }[mode];
  const lede = {
    create: fresh ? 'Free, and your plan opens on any device you sign in on.' : 'Create an account to keep this plan and open it on any device. Everything you’ve added stays.',
    signin: 'Sign in to open your saved plan on this device.',
    forgot: 'Enter the email you signed up with and we’ll send you a link to set a new password.',
    sent: `If ${email.trim() || 'that email'} has a StudyFlow account, a reset link is on its way. It works for 1 hour. Check your spam folder if it doesn’t arrive in a few minutes.`,
    reset: 'Pick a new password for your StudyFlow account.',
    verify: `We sent a 6-digit code to ${email.trim()}. Enter it to finish. The code works for 15 minutes, and it may take a minute to arrive (check spam too).`,
  }[mode];
  const passwordMode = mode === 'create' || mode === 'signin' || mode === 'reset';
  return <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
    <form className="modal account-dialog" ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="account-heading" onSubmit={submit}>
      <div className="modal-head"><h2 id="account-heading">{heading}</h2><button type="button" className="icon-button" aria-label="Close" onClick={onClose}><X/></button></div>
      <p className="account-lede">{lede}</p>
      {message && <div className="banner banner-ok account-error" role="status">{message}</div>}
      {(mode === 'create' || mode === 'signin') && <>
        <button type="button" className="button button-quiet account-google" onClick={google} disabled={busy}><GoogleMark/> Continue with Google</button>
        <div className="account-or" aria-hidden="true"><span>or with email</span></div>
      </>}
      {creating && <label>Name<input autoComplete="name" maxLength="60" value={name} onChange={(event) => setName(event.target.value)} placeholder="Ama Mensah"/></label>}
      {mode === 'verify' && <label>Code<input className="account-code" inputMode="numeric" autoComplete="one-time-code" required pattern="[0-9 ]{6,8}" maxLength="8" value={code} onChange={(event) => setCode(event.target.value.replace(/[^0-9 ]/g, ''))} placeholder="123456"/></label>}
      {mode !== 'reset' && mode !== 'sent' && mode !== 'verify' && <label>Email<input type="email" required autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)}/></label>}
      {passwordMode && <label>
        <span className="account-label-row">{mode === 'reset' ? 'New password' : 'Password'}{mode === 'signin' && <button type="button" className="account-forgot" onClick={() => go('forgot')}>Forgot password?</button>}</span>
        <input type="password" required minLength="8" autoComplete={mode === 'signin' ? 'current-password' : 'new-password'} value={password} onChange={(event) => setPassword(event.target.value)}/>
        {mode !== 'signin' && <small className="account-hint">At least 8 characters.</small>}
      </label>}
      {error && <div className="banner banner-error account-error" role="alert">{error}</div>}
      <div className="modal-actions account-actions">
        {(mode === 'create' || mode === 'signin') && <button type="button" className="account-switch" onClick={() => go(creating ? 'signin' : 'create')}>{creating ? 'Already have an account? Sign in' : 'New here? Create an account'}</button>}
        {mode === 'verify' && <button type="button" className="account-switch" onClick={resend} disabled={busy}>Send a new code</button>}
        {(mode === 'forgot' || mode === 'sent' || mode === 'reset') && <button type="button" className="account-switch" onClick={() => go('signin')}>Back to sign in</button>}
        {mode === 'sent'
          ? <button type="button" className="button button-ink" onClick={() => go('forgot')}>Send again</button>
          : <button className="button button-ink" disabled={busy}>{busy ? 'One moment…' : { create: 'Create account', signin: 'Sign in', forgot: 'Send reset link', reset: 'Save new password', verify: 'Confirm' }[mode]}</button>}
      </div>
      {creating && <p className="account-fine">We store your name and email to keep your plan. Please don’t add sensitive personal information. <a href="/privacy.html" target="_blank" rel="noreferrer">Privacy</a></p>}
    </form>
  </div>;
}
