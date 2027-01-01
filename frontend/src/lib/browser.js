// Browser checks and small DOM helpers the shell needs before React paints.

/** True when this browser can draw the 3D sky and timer ring. */
export const hasWebGL = (() => {
  try {
    const canvas = document.createElement('canvas');
    return Boolean(window.WebGLRenderingContext && (canvas.getContext('webgl2') || canvas.getContext('webgl')));
  } catch { return false; }
})();

// SVG-filter refraction behind backdrop-filter only renders in Chromium; elsewhere glass stays frosted.
/** True when this browser can bend the live backdrop behind glass panels. */
export const canRefract = Boolean(navigator.userAgentData?.brands?.some((entry) => /Chromium/i.test(entry.brand)));

/** Keep Tab focus inside a dialog. */
export function cycleDialogFocus(event, dialogRef) {
  const controls = [...(dialogRef.current?.querySelectorAll('button:not(:disabled), input:not(:disabled)') || [])];
  if (!controls.length) return;
  const first = controls[0];
  const last = controls[controls.length - 1];
  if (!dialogRef.current?.contains(document.activeElement)) {
    event.preventDefault();
    first.focus();
    return;
  }
  const boundary = event.shiftKey ? first : last;
  if (document.activeElement === boundary) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  }
}

// Back from a password-reset email: read the token (or error) once and clear it from the address bar.
/** Read a password-reset return from the URL, then strip those query keys. */
export function takeResetReturn() {
  const params = new URLSearchParams(window.location.search);
  if (params.get('reset') !== '1') return null;
  const found = { token: params.get('token') || '', failed: Boolean(params.get('error')) || !params.get('token') };
  ['reset', 'token', 'error'].forEach((key) => params.delete(key));
  const query = params.toString();
  window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
  return found;
}
