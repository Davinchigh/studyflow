// Focus timer: start, pause, reset, and save a completed block as a session.
import { useEffect, useRef, useState } from 'react';
import { API, apiFetch } from '../api/client.js';
import { ask } from '../components/Confirm.jsx';

/** Timer state and the session save that runs when a block finishes. */
export function useFocusTimer({ refresh, remindersRef }) {
  const [timer, setTimer] = useState({ running: false, seconds: 0, total: 0, complete: false });
  const timerEnd = useRef(null);
  const activeTaskRef = useRef(null);
  const sessionKeyRef = useRef(null);
  const sessionCompletionSent = useRef(false);
  const [sessionStatus, setSessionStatus] = useState('');
  const [sessionError, setSessionError] = useState(false);
  const pendingSessionRef = useRef(null);
  const [blockMinutes, setBlockMinutes] = useState(() => [15, 25, 45].find((value) => value === Number(localStorage.getItem('studyflow-block'))) || 25);

  useEffect(() => {
    if (!timer.running) return undefined;
    const tick = () => {
      const seconds = Math.max(0, Math.ceil((timerEnd.current - Date.now()) / 1000));
      setTimer((current) => ({ ...current, seconds, running: seconds > 0, complete: seconds === 0 }));
      if (seconds === 0 && !sessionCompletionSent.current) {
        sessionCompletionSent.current = true;
        remindersRef.current.noteFocusComplete(Math.max(1, Math.round(timer.total / 60)));
        setSessionStatus('Saving your completed focus session…');
        const task = activeTaskRef.current;
        const payload = {
          session_key: sessionKeyRef.current,
          task_title: task?.title || 'Independent study',
          subject: task?.subject || 'General',
          duration_minutes: Math.max(1, Math.round(timer.total / 60)),
        };
        pendingSessionRef.current = payload;
        apiFetch(`${API}/sessions`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        }).then((response) => {
          if (!response.ok) throw new Error('Could not save focus session');
          pendingSessionRef.current = null;
          setSessionError(false);
          setSessionStatus('Focus session saved to your progress.');
          return refresh();
        }).catch(() => {
          setSessionError(true);
          setSessionStatus('Session finished, but could not be saved.');
        });
      }
    };
    const interval = window.setInterval(tick, 1000);
    return () => window.clearInterval(interval);
  }, [timer.running]);

  /** Start or resume the current block. A fresh start records which task is being studied. */
  function startTimer(focusTask) {
    const seconds = timer.seconds || blockMinutes * 60;
    if (timer.seconds === 0) {
      sessionKeyRef.current = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
      sessionCompletionSent.current = false;
      activeTaskRef.current = focusTask;
      setSessionError(false);
      setSessionStatus('');
    }
    timerEnd.current = Date.now() + seconds * 1000;
    setTimer({ running: true, seconds, total: timer.seconds ? timer.total : seconds, complete: false });
  }

  /** Pause the block and keep the remaining seconds. */
  function pauseTimer() {
    const seconds = Math.max(0, Math.ceil((timerEnd.current - Date.now()) / 1000));
    setTimer((current) => ({ ...current, running: false, seconds, complete: false }));
  }

  /** Clear the timer after the student confirms that an unfinished block will not be saved. */
  async function resetTimer() {
    if ((timer.running || timer.seconds > 0 || pendingSessionRef.current) && !(await ask('Reset this focus block? An unfinished or unsaved session will not be recorded.', { confirm: 'Reset', danger: true }))) return;
    sessionKeyRef.current = null;
    sessionCompletionSent.current = false;
    activeTaskRef.current = null;
    pendingSessionRef.current = null;
    setSessionError(false);
    setSessionStatus('');
    setTimer({ running: false, seconds: 0, total: 0, complete: false });
  }

  /** Retry saving a completed block that failed to record. */
  async function retrySessionSave() {
    const payload = pendingSessionRef.current;
    if (!payload) return;
    setSessionError(false);
    setSessionStatus('Retrying session save…');
    try {
      const response = await apiFetch(`${API}/sessions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) throw new Error('Could not save focus session');
      pendingSessionRef.current = null;
      setSessionStatus('Focus session saved to your progress.');
      await refresh();
    } catch {
      setSessionError(true);
      setSessionStatus('Session still could not be saved.');
    }
  }

  /** Remember the chosen block length on this device. */
  function chooseBlock(minutes) {
    setBlockMinutes(minutes);
    localStorage.setItem('studyflow-block', String(minutes));
  }

  const timerActive = timer.running || timer.seconds > 0 || timer.complete || Boolean(pendingSessionRef.current);
  const blockSeconds = blockMinutes * 60;
  const displayTime = timer.complete ? 0 : timer.running || timer.seconds > 0 ? timer.seconds : blockSeconds;
  const displayTimeText = `${String(Math.floor(displayTime / 60)).padStart(2, '0')}:${String(displayTime % 60).padStart(2, '0')}`;
  const timerTotal = timer.total || blockSeconds;
  const timerProgress = timer.complete ? 100 : Math.round((timerTotal - displayTime) / timerTotal * 100);

  return {
    timer, timerActive, blockMinutes, displayTimeText, timerProgress, activeTaskRef, pendingSessionRef,
    sessionStatus, sessionError, startTimer, pauseTimer, resetTimer, retrySessionSave, chooseBlock,
  };
}
