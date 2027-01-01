// Unit tests for picking the current or next timed agenda item.
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { nextAgendaItem } from './plan.js';

describe('plan', () => {
  it('prefers the class that is in progress', () => {
    const now = new Date(2026, 2, 10, 9, 30, 0);
    const agenda = [
      { title: 'Lecture', date: '2026-03-10', start_time: '09:00', end_time: '11:00' },
      { title: 'Lab', date: '2026-03-10', start_time: '13:00', end_time: '15:00' },
    ];
    const { currentClass, nextClass } = nextAgendaItem(agenda, now);
    assert.equal(currentClass.title, 'Lecture');
    assert.equal(nextClass.title, 'Lecture');
  });

  it('falls through to the next timed item when nothing is in progress', () => {
    const now = new Date(2026, 2, 10, 12, 0, 0);
    const agenda = [
      { title: 'Lecture', date: '2026-03-10', start_time: '09:00', end_time: '11:00' },
      { title: 'Lab', date: '2026-03-10', start_time: '13:00', end_time: '15:00' },
    ];
    const { currentClass, nextClass } = nextAgendaItem(agenda, now);
    assert.equal(currentClass, undefined);
    assert.equal(nextClass.title, 'Lab');
  });
});
