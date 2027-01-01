// Task writes used by the board and the catch-up list.
import { API, apiFetch } from './client.js';

/** Create or update a task. Throws when the API refuses the save. */
export async function saveTask(task, taskId) {
  const response = await apiFetch(`${API}/tasks${taskId ? `/${taskId}` : ''}`, {
    method: taskId ? 'PUT' : 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(task),
  });
  if (!response.ok) throw new Error('Could not save task');
}
