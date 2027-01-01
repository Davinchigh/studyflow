// Task form checks, board filters, and the colour a subject keeps everywhere it appears.
import { isoToday, localDate } from './dates.js';

/** Trim a task form and reject names shorter than two characters. */
export function normalizeTask(form) {
  const title = form.title.trim();
  const subject = form.subject.trim();
  if (title.length < 2 || subject.length < 2) return null;
  return { ...form, title, subject, estimated_minutes: Number(form.estimated_minutes) };
}

/**
 * A subject keeps one route colour everywhere it appears.
 * Colour comes from the name itself, so adding a subject never repaints the others.
 */
export const subjectTone = (name = '') => [...name.toLowerCase()].reduce((hash, char) => (hash * 31 + char.charCodeAt(0)) >>> 0, 7) % 4;

/** Tasks that match the current search and filter. */
export function filterTasks(tasks, filter, query) {
  return tasks.filter((task) => {
    const matches = `${task.title} ${task.subject}`.toLowerCase().includes(query.toLowerCase());
    const due = new Date(`${task.due_date}T12:00:00`);
    const endOfWeek = new Date(); endOfWeek.setHours(12, 0, 0, 0); endOfWeek.setDate(endOfWeek.getDate() + 6);
    const soon = new Date(); soon.setHours(12, 0, 0, 0); soon.setDate(soon.getDate() + 3);
    return matches && (filter === 'All' || (filter === 'Due today' && !task.completed && task.due_date === isoToday) || (filter === 'This week' && !task.completed && task.due_date >= isoToday && due <= endOfWeek) || (filter === 'Due soon' && !task.completed && task.due_date >= isoToday && due <= soon) || (filter.startsWith('date:') && !task.completed && task.due_date === filter.slice(5)) || (filter === 'Overdue' && !task.completed && task.due_date < isoToday) || (filter === 'Done' && task.completed) || task.subject === filter);
  });
}

/** How many days a task is past its due date, at least 1. */
export const daysLate = (task) => Math.max(1, Math.round((localDate(isoToday) - localDate(task.due_date)) / 86_400_000));
