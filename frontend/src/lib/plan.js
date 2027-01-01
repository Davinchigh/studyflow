// Empty insight totals and the next class or test from the agenda.

/** Placeholder insights used until the first successful plan load. */
export const EMPTY_INSIGHTS = {
  completion_rate: 0,
  completed_tasks: 0,
  total_tasks: 0,
  due_soon: 0,
  overdue: 0,
  estimated_minutes_left: 0,
  subjects: [],
  week: [],
  study_time_week: [],
  focus_minutes_week: 0,
  focus_sessions_week: 0,
  focus_minutes_total: 0,
};

/** The class or test happening now, or the next timed item after `now`. */
export function nextAgendaItem(agenda, now) {
  const dateKey = (value) => `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
  const nowKey = `${dateKey(now)} ${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
  const timedAgenda = agenda.filter((item) => item.start_time);
  const currentClass = timedAgenda.find((item) => `${item.date} ${item.start_time}` <= nowKey && item.end_time && `${item.date} ${item.end_time}` > nowKey);
  const nextClass = currentClass || timedAgenda.find((item) => `${item.date} ${item.start_time}` > nowKey);
  return { currentClass, nextClass };
}
