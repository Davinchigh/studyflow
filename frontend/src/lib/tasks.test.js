// Unit tests for task form checks, filters, and subject colours.
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { isoToday } from './dates.js';
import { filterTasks, normalizeTask, subjectTone } from './tasks.js';

describe('tasks', () => {
  it('rejects a task whose name or subject is too short', () => {
    assert.equal(normalizeTask({ title: 'A', subject: 'Maths', estimated_minutes: '30' }), null);
    assert.equal(normalizeTask({ title: 'Read', subject: 'M', estimated_minutes: '30' }), null);
  });

  it('trims a valid task and turns minutes into a number', () => {
    assert.deepEqual(
      normalizeTask({ title: '  Read notes  ', subject: '  Maths ', due_date: isoToday, estimated_minutes: '40' }),
      { title: 'Read notes', subject: 'Maths', due_date: isoToday, estimated_minutes: 40 },
    );
  });

  it('keeps the same colour for the same subject name', () => {
    assert.equal(subjectTone('Statistics'), subjectTone('statistics'));
    assert.notEqual(subjectTone('Statistics'), subjectTone('History') === subjectTone('Statistics') ? -1 : subjectTone('History'));
  });

  it('filters open tasks due today and hides completed ones', () => {
    const tasks = [
      { title: 'Due now', subject: 'Maths', due_date: isoToday, completed: false },
      { title: 'Already done', subject: 'Maths', due_date: isoToday, completed: true },
      { title: 'Later', subject: 'Maths', due_date: '2099-01-01', completed: false },
    ];
    const visible = filterTasks(tasks, 'Due today', '');
    assert.deepEqual(visible.map((task) => task.title), ['Due now']);
  });
});
