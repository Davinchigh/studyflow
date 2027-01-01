// Date and duration labels used across the board, Now panel, and schedule.
// Dates are stored as YYYY-MM-DD and read at noon so a timezone shift cannot move the day.

/** Parse a stored date as local noon, so the calendar day stays stable. */
export const localDate = (value) => new Date(`${value}T12:00:00`);

/** Format a Date as YYYY-MM-DD in local time. */
export const dateKey = (value) => `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;

/** Today's date key, fixed for this page load so filters do not drift at midnight mid-session. */
export const isoToday = dateKey(new Date());

/** Short month and day, e.g. Mar 10. */
export const fmtDate = (value) => localDate(value).toLocaleDateString('en', { month: 'short', day: 'numeric' });

/** Weekday plus date, e.g. Tue 10 Mar. Empty when no date is given. */
export const fmtDay = (value) => value ? localDate(value).toLocaleDateString('en', { weekday: 'short', day: 'numeric', month: 'short' }) : '';

/** Minutes as 1h 5m, 2h, or 25m. */
export const fmtMinutes = (total) => {
  const value = Math.max(0, Math.round(total || 0));
  const h = Math.floor(value / 60);
  const m = value % 60;
  return h ? (m ? `${h}h ${m}m` : `${h}h`) : `${m}m`;
};
