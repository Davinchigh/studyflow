// Unit tests for date and duration labels.
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { dateKey, fmtMinutes, localDate } from './dates.js';

describe('dates', () => {
  it('reads a stored date at local noon so the calendar day stays put', () => {
    const day = localDate('2026-03-10');
    assert.equal(day.getFullYear(), 2026);
    assert.equal(day.getMonth(), 2);
    assert.equal(day.getDate(), 10);
    assert.equal(day.getHours(), 12);
  });

  it('formats a Date as YYYY-MM-DD', () => {
    assert.equal(dateKey(new Date(2026, 2, 10, 8, 0, 0)), '2026-03-10');
  });

  it('writes minutes as hours and minutes', () => {
    assert.equal(fmtMinutes(0), '0m');
    assert.equal(fmtMinutes(25), '25m');
    assert.equal(fmtMinutes(60), '1h');
    assert.equal(fmtMinutes(85), '1h 25m');
  });
});
