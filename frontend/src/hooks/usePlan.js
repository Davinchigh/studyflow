// Load and refresh the current plan: tasks, insights, agenda, and events.
import { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { API, apiFetch } from '../api/client.js';
import { EMPTY_INSIGHTS } from '../lib/plan.js';

/**
 * Plan data for the signed-in or sample workspace.
 * Asking for plan data starts a plan on the server, so the welcome screen passes showPlan=false.
 */
export function usePlan({ showPlan, signingIn }) {
  const [tasks, setTasks] = useState([]);
  const [insights, setInsights] = useState(EMPTY_INSIGHTS);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [apiOnline, setApiOnline] = useState(null);
  const [error, setError] = useState('');
  const [locked, setLocked] = useState(false);
  const [agenda, setAgenda] = useState([]);
  const [events, setEvents] = useState([]);
  const refreshInFlight = useRef(null);
  const refreshQueued = useRef(false);
  const showPlanRef = useRef(false);
  const planSignature = useRef(null);
  showPlanRef.current = showPlan;

  /** Fetch tasks, insights, agenda, and events, then apply them to state. */
  async function loadPlan() {
    try {
      const [taskRes, insightRes, agendaRes, eventRes] = await Promise.all([apiFetch(`${API}/tasks`), apiFetch(`${API}/insights`), apiFetch(`${API}/agenda?days=14`), apiFetch(`${API}/events`)]);
      if (taskRes.status === 403) { setLocked(true); setApiOnline(true); setError(''); return; }
      if (taskRes.status === 429 || taskRes.status === 503) {
        // Busy or full: the server is reachable, so show its own explanation instead of "start the backend".
        const body = await taskRes.json().catch(() => ({}));
        setApiOnline(false);
        setError(body.detail || 'StudyFlow is busy right now. Please try again later.');
        return;
      }
      if (!taskRes.ok || !insightRes.ok) throw new Error('Planner request failed');
      setLocked(false);
      const nextTasks = await taskRes.json();
      const nextInsights = await insightRes.json();
      const nextAgenda = agendaRes.ok ? await agendaRes.json() : [];
      const nextEvents = eventRes.ok ? await eventRes.json() : [];
      const apply = () => { setTasks(nextTasks); setInsights(nextInsights); setAgenda(nextAgenda); setEvents(nextEvents); };
      // Rows glide to their new place when the plan changes; a poll that changes nothing just applies.
      const signature = nextTasks.map((task) => `${task.id}:${task.completed}:${task.due_date}`).join('|');
      const changed = planSignature.current !== null && planSignature.current !== signature;
      planSignature.current = signature;
      if (changed && document.visibilityState === 'visible' && document.startViewTransition && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        // The update itself always lands; only the animation can be skipped (e.g. the tab gets hidden).
        const transition = document.startViewTransition(() => flushSync(apply));
        transition.ready.catch(() => {});
        transition.finished.catch(() => {});
      } else apply();
      setApiOnline(true);
      setError('');
    } catch {
      setApiOnline(false);
      setError('StudyFlow could not reach its API. Start the backend, then retry.');
    } finally {
      setLoading(false);
    }
  }

  // One reload at a time. Asking while one is running queues one more, because the running one may
  // have read the plan before the change that prompted this call (a saved focus session, a new task).
  /** Reload the plan, queueing one extra pass if a reload is already running. */
  function refresh() {
    if (refreshInFlight.current) {
      refreshQueued.current = true;
      return refreshInFlight.current;
    }
    refreshInFlight.current = (async () => {
      setRefreshing(true);
      try {
        do {
          refreshQueued.current = false;
          await loadPlan();
        } while (refreshQueued.current && !signingIn.current);
      } finally {
        refreshInFlight.current = null;
        setRefreshing(false);
      }
    })();
    return refreshInFlight.current;
  }

  useEffect(() => { if (showPlan && !signingIn.current) refresh(); }, [showPlan]);

  useEffect(() => {
    const syncWhenVisible = () => {
      // A routine sync has nothing new to ask for while a reload is already running.
      if (document.visibilityState === 'visible' && showPlanRef.current && !signingIn.current && !refreshInFlight.current) refresh();
    };
    const interval = window.setInterval(syncWhenVisible, 30_000);
    window.addEventListener('focus', syncWhenVisible);
    document.addEventListener('visibilitychange', syncWhenVisible);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener('focus', syncWhenVisible);
      document.removeEventListener('visibilitychange', syncWhenVisible);
    };
  }, []);

  return {
    tasks, insights, loading, refreshing, apiOnline, error, setError, locked, setLocked,
    agenda, events, refresh, refreshInFlight,
  };
}
