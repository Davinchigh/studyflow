// First-run choice after a new account, and the short tour of the main screens.
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Sparkles, X } from 'lucide-react';

export const TOUR_DONE = 'studyflow-tour-done';

/** Shown once, right after a new account is made: start blank, or keep what is on screen. */
export function WelcomeChoice({ existing = false, busy, onBlank, onKeep }) {
  const first = useRef(null);
  useEffect(() => { first.current?.focus(); }, []);
  // A browser that already had a plan gets keeping as the main choice, so nothing is lost by pressing Enter.
  const blank = <button key="blank" ref={existing ? undefined : first} type="button" className={`button ${existing ? 'button-quiet' : 'button-signal'}`} onClick={onBlank} disabled={busy}>{busy ? 'One moment…' : 'Start with a blank plan'}</button>;
  const keep = <button key="keep" ref={existing ? first : undefined} type="button" className={`button ${existing ? 'button-signal' : 'button-quiet'}`} onClick={onKeep} disabled={busy}>{existing ? 'Keep my plan' : 'Keep what’s here'}</button>;
  return <div className="modal-backdrop">
    <div className="modal welcome-dialog" role="dialog" aria-modal="true" aria-labelledby="welcome-heading">
      <span className="welcome-mark" aria-hidden="true"><Sparkles/></span>
      <h2 id="welcome-heading">Your account is ready</h2>
      <p>{existing
        ? 'This browser already had a plan. Keep it in your new account, or clear it and start blank. Clearing can’t be undone.'
        : 'The plan on screen is a sample week that shows what StudyFlow can do. Start fresh and add your own deadlines, or keep what’s here if you’ve already added your own.'}</p>
      <div className="welcome-actions">{existing ? [keep, blank] : [blank, keep]}</div>
    </div>
  </div>;
}

// Each step points at one part of the page. `waitFor: 'task'` holds the step until a task is added.
const STEPS = [
  { title: 'StudyFlow in one minute', body: 'StudyFlow keeps your deadlines, classes and study time in one place. It always shows the one thing to work on next, so you don’t have to decide.' },
  { target: '#overview', title: 'Add your first task', body: 'Think of one real deadline you have: an assignment, reading or revision. Give it a subject and a due date.', action: 'Add a task', waitFor: 'task' },
  { target: '#overview', title: 'This is Now', body: 'Your most urgent task always sits here. Press Start focus to study in a short block. Finished blocks count towards Progress.' },
  { target: '.primary-nav a[href="#schedule"]', title: 'Classes and tests', body: 'Add your timetable in Schedule. You can upload a photo, screenshot or PDF of it. Before a test, StudyFlow plans study time for it.' },
  { target: '.assistant-launcher', title: 'Prefer typing?', body: 'Open the assistant and type it the way you’d say it, like “I have an economics essay due Friday” or “stats exam on Monday at 2”. It adds it to your plan.' },
  { title: 'You’re all set', body: 'Your plan saves to your account as you go, so it opens on any device you sign in on. You can take this tour again from your profile menu.' },
];

/** Track the highlighted element's box so the tour card can sit next to it. */
function useTargetRect(selector, step) {
  const [rect, setRect] = useState(null);
  useLayoutEffect(() => {
    if (!selector) { setRect(null); return undefined; }
    const element = document.querySelector(selector);
    if (!element) { setRect(null); return undefined; }
    element.scrollIntoView({ block: window.innerWidth > 640 ? 'center' : 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    const measure = () => {
      const box = element.getBoundingClientRect();
      setRect(box.width ? { top: box.top, left: box.left, width: box.width, height: box.height } : null);
    };
    measure();
    const settle = window.setTimeout(measure, 450);
    window.addEventListener('resize', measure);
    window.addEventListener('scroll', measure, true);
    return () => { window.clearTimeout(settle); window.removeEventListener('resize', measure); window.removeEventListener('scroll', measure, true); };
  }, [selector, step]);
  return rect;
}

/** A short guided tour. Hidden while the task form is open; finishing or skipping ends it for good. */
export function Tour({ taskCount, paused, onAddTask, onClose }) {
  const [step, setStep] = useState(0);
  const startCount = useRef(taskCount);
  const current = STEPS[step];
  const rect = useTargetRect(current.target, step);
  const cardRef = useRef(null);
  const last = step === STEPS.length - 1;

  // The "add a task" step moves on by itself once a task is saved.
  useEffect(() => {
    if (current.waitFor === 'task' && taskCount > startCount.current) setStep((value) => value + 1);
  }, [taskCount, current.waitFor]);

  useEffect(() => {
    if (!paused) cardRef.current?.querySelector('.tour-primary')?.focus({ preventScroll: true });
  }, [step, paused]);

  useEffect(() => {
    const onKey = (event) => { if (event.key === 'Escape' && !paused) finish(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  /** End the tour and remember that it has been seen. */
  function finish() {
    try { localStorage.setItem(TOUR_DONE, '1'); } catch { /* the tour may show again next time */ }
    onClose();
  }

  if (paused) return null;

  // Place the card under the highlighted part, or above it when there is no room below.
  const pad = 8;
  let style;
  if (rect && window.innerWidth > 640) {
    const below = rect.top + rect.height + pad + 14;
    const room = window.innerHeight - below;
    const left = Math.min(Math.max(16, rect.left), window.innerWidth - 376);
    style = room > 230 ? { top: below, left } : { bottom: window.innerHeight - rect.top + pad + 14, left };
  } else if (rect && rect.top > window.innerHeight / 2) {
    // Phones: the card is a bottom sheet; lift it above a highlight in the lower half so it never covers it.
    style = { bottom: window.innerHeight - rect.top + pad + 10 };
  }

  return <div className="tour" role="dialog" aria-modal="false" aria-labelledby="tour-heading" aria-describedby="tour-body">
    {rect
      ? <div className="tour-spot" style={{ top: rect.top - pad, left: rect.left - pad, width: rect.width + pad * 2, height: rect.height + pad * 2 }} aria-hidden="true"/>
      : <div className="tour-dim" aria-hidden="true"/>}
    <div ref={cardRef} className={`modal tour-card ${rect ? 'is-anchored' : 'is-centered'}`} style={style}>
      <div className="tour-top">
        <span className="tour-count">{step + 1} of {STEPS.length}</span>
        <button type="button" className="icon-button" aria-label="Close tour" onClick={finish}><X/></button>
      </div>
      <h2 id="tour-heading">{current.title}</h2>
      <p id="tour-body">{current.body}</p>
      <div className="tour-actions">
        {!last && <button type="button" className="account-switch" onClick={finish}>Skip tour</button>}
        {current.action
          ? <button type="button" className="button button-signal tour-primary" onClick={(event) => onAddTask(event)}>{current.action}</button>
          : <button type="button" className="button button-ink tour-primary" onClick={() => (last ? finish() : setStep(step + 1))}>{last ? 'Start planning' : 'Next'}</button>}
      </div>
      {current.waitFor === 'task' && <button type="button" className="tour-later" onClick={() => setStep(step + 1)}>I’ll add one later</button>}
    </div>
  </div>;
}
