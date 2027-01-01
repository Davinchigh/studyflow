// Optional sign-in: load the account, save a plan, and sign out.
import { useEffect, useState } from 'react';
import { API, apiFetch, switchWorkspace } from '../api/client.js';
import { authClient, currentUser, forgetToken } from '../api/auth.js';
import { CLAIM_PENDING } from '../components/AccountDialog.jsx';
import { ask } from '../components/Confirm.jsx';

const SAMPLE_KEY = 'studyflow-sample';

/**
 * Account state and the claim flow that saves this browser's plan.
 * signingIn is true while a sign-in is saving the plan, so the plan loader waits.
 */
export function useAccount({ resetReturn, sampleMode, setOnboarding, startBlank, refresh, setError, setOpenMenu, setLocked, signingIn }) {
  const [account, setAccount] = useState({ user: null, saved: false, checked: !authClient });
  const [accountOpen, setAccountOpen] = useState(() => (authClient && resetReturn ? (resetReturn.failed ? 'forgot' : 'reset') : false));
  const [accountNote, setAccountNote] = useState('');

  /** Read the signed-in user and whether this plan is saved to that account. */
  async function loadAccount() {
    const user = await currentUser();
    let saved = false;
    if (user) {
      try {
        const response = await apiFetch(`${API}/account`);
        if (response.ok) saved = (await response.json()).saved;
      } catch { /* shown as not saved */ }
    }
    setAccount({ user, saved, checked: true });
    return { user, saved };
  }

  // Save this browser's plan to the signed-in account, or open the plan the account already has.
  /** Save this browser's plan to the signed-in account, or open the plan the account already has. */
  async function claimPlan() {
    const response = await apiFetch(`${API}/account/claim`, { method: 'POST' });
    if (response.status === 409) { switchWorkspace(); return; }
    if (!response.ok) throw new Error('claim failed');
    const result = await response.json();
    if (result.switched) { switchWorkspace(result.workspace); return; }
    setLocked(false);
    setAccount((current) => ({ ...current, saved: true }));
    // A new account from the welcome screen starts on a fresh blank plan with the tour.
    // Someone who was trying the sample week, or whose browser already had a plan, chooses first:
    // nothing they added is cleared without asking.
    if (result.created) { if (sampleMode) setOnboarding('welcome'); else if (result.existing) setOnboarding('existing'); else await startBlank(); }
    else setAccountNote('Plan saved to your account. Sign in on any device to open it.');
    await refresh();
  }

  /** After a successful sign-in, save the plan and reload it. */
  async function afterSignIn() {
    signingIn.current = true;
    let signedIn = false;
    let saveFailed = false;
    try {
      const { user } = await loadAccount();
      if (!user) throw new Error('Signed in, but no session came back. Please try again.');
      signedIn = true;
      setAccountOpen(false);
      try { await claimPlan(); } catch { saveFailed = true; }
    } finally {
      signingIn.current = false;
    }
    if (signedIn) await refresh();
    if (saveFailed) setError('You’re signed in, but your plan could not be saved. Open Profile and choose “Save this plan to your account”.');
  }

  /** Sign out and start a fresh workspace in this browser. */
  async function signOutAccount() {
    setOpenMenu(null);
    if (!(await ask('Sign out? Your plan stays saved to your account. This browser will start a fresh plan.', { confirm: 'Sign out' }))) return;
    try { await authClient.signOut(); } catch { /* the fresh workspace below still locks this browser out */ }
    forgetToken();
    try { localStorage.removeItem(SAMPLE_KEY); } catch { /* the welcome screen shows either way */ }
    switchWorkspace();
  }

  useEffect(() => {
    if (!authClient) return;
    // Back from Google sign-in: finish saving the plan before reading it.
    const returning = Boolean(localStorage.getItem(CLAIM_PENDING));
    signingIn.current = returning;
    loadAccount().then(async ({ user, saved }) => {
      if (!returning) return;
      let saveFailed = false;
      if (user && !saved) {
        localStorage.removeItem(CLAIM_PENDING);
        try { await claimPlan(); } catch { saveFailed = true; }
      }
      signingIn.current = false;
      if (user) await refresh();
      if (saveFailed) setError('Signed in, but the plan could not be saved. Please try again from Profile.');
    });
  }, []);

  return {
    account, setAccount, accountOpen, setAccountOpen, accountNote, setAccountNote,
    loadAccount, claimPlan, afterSignIn, signOutAccount, SAMPLE_KEY,
  };
}
