// Optional sign-in through Neon Auth (Managed Better Auth). StudyFlow works without an account;
// signing in saves the current plan to the account so it opens on any device.
import { createAuthClient } from '@neon/neon-js/auth';

const AUTH_URL = import.meta.env.VITE_NEON_AUTH_URL;
export const authClient = AUTH_URL ? createAuthClient(AUTH_URL) : null;

let cached = { token: null, expires: 0 };

function expiryOf(token) {
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
    return (payload.exp || 0) * 1000;
  } catch {
    return 0;
  }
}

/** A short-lived JWT for the signed-in user, or null when signed out. Cached until shortly before expiry. */
export async function authToken() {
  if (!authClient) return null;
  if (cached.token && Date.now() < cached.expires - 30_000) return cached.token;
  try {
    // getSession is cached by the SDK and refreshed before expiry. For Managed Auth its session
    // token is the signed EdDSA JWT the API verifies.
    const { data } = await authClient.getSession();
    const token = data?.session?.token;
    if (!token || token.split('.').length !== 3) return null;
    cached = { token, expires: expiryOf(token) };
    return token;
  } catch {
    return null;
  }
}

export function forgetToken() {
  cached = { token: null, expires: 0 };
}

export async function currentUser() {
  if (!authClient) return null;
  try {
    const { data } = await authClient.getSession();
    return data?.user || null;
  } catch {
    return null;
  }
}
