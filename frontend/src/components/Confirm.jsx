// In-app yes/no dialog. Native confirm pop-ups are blocked in some in-app browsers.
import React, { useEffect, useRef, useState } from 'react';

// An in-app replacement for window.confirm(). Native confirm pop-ups are blocked or auto-cancelled in some
// in-app browsers (links opened from WhatsApp, Instagram and the like), which made Sign out and deletes do nothing.
let show = null;

/** Ask a yes/no question. Resolves true when the student confirms. */
export function ask(message, { confirm = 'Continue', danger = false } = {}) {
  if (!show) return Promise.resolve(window.confirm(message));
  return new Promise((resolve) => show({ message, confirm, danger, resolve }));
}

/** The dialog that ask() opens. Mount once near the root. */
export function ConfirmHost() {
  const [request, setRequest] = useState(null);
  const confirmRef = useRef(null);

  useEffect(() => {
    show = setRequest;
    return () => { show = null; };
  }, []);

  useEffect(() => {
    if (!request) return undefined;
    const previous = document.activeElement;
    confirmRef.current?.focus();
    const onKey = (event) => { if (event.key === 'Escape') answer(false); };
    window.addEventListener('keydown', onKey);
    return () => { window.removeEventListener('keydown', onKey); previous?.focus?.(); };
  }, [request]);

  /** Close the dialog and resolve the waiting ask() call. */
  function answer(value) {
    request?.resolve(value);
    setRequest(null);
  }

  if (!request) return null;
  return <div className="modal-backdrop confirm-backdrop" onMouseDown={(event) => event.target === event.currentTarget && answer(false)}>
    <div className="modal confirm-dialog" role="alertdialog" aria-modal="true" aria-describedby="confirm-message">
      <p id="confirm-message">{request.message}</p>
      <div className="modal-actions">
        <button type="button" className="button button-quiet" onClick={() => answer(false)}>Cancel</button>
        <button type="button" ref={confirmRef} className={`button ${request.danger ? 'button-danger' : 'button-ink'}`} onClick={() => answer(true)}>{request.confirm}</button>
      </div>
    </div>
  </div>;
}
