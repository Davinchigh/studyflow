// Optional sign-in through Neon Auth (Managed Better Auth). StudyFlow works without an account;
// signing in saves the current plan to the account so it opens on any device.
// The rest of the app asks this file for a token or a user and does not talk to Neon directly.
import { createAuthClient } from '@neon/neon-js/auth';

const AUTH_URL = import.meta.env.VITE_NEON_AUTH_URL;
export const authClient = AUTH_URL ? createAuthClient(AUTH_URL) : null;

let cached = { token: null, expires: 0 };

/** Read the expiry time from a JWT payload, or 0 when the token cannot be parsed. */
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

/** Drop the cached JWT, for example after sign-out or an expired token. */
export function forgetToken() {
  cached = { token: null, expires: 0 };
}

/** The signed-in Neon Auth user, or null when signed out or sign-in is off. */
export async function currentUser() {
  if (!authClient) return null;
  try {
    const { data } = await authClient.getSession();
    return data?.user || null;
  } catch {
    return null;
  }
}
