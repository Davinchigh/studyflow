// Schedule section: agenda, coming tests, reminder settings, and timetable upload.
import React, { useMemo, useRef, useState } from 'react';
import { Bell, BellOff, CalendarPlus, GraduationCap, MapPin, Trash2, Upload, X } from 'lucide-react';
import { apiFetch } from '../../api/client.js';
import { ask } from '../Confirm.jsx';
import { sessionOf } from '../../hooks/useReminders.js';

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const KIND_LABEL = { class: 'Class', test: 'Test', event: 'Event' };
const localDate = (value) => new Date(`${value}T12:00:00`);
const daysBetween = (from, to) => Math.round((localDate(to) - localDate(from)) / 86_400_000);
const fmtDay = (value) => localDate(value).toLocaleDateString('en', { weekday: 'short', day: 'numeric', month: 'short' });

/** Today, Tomorrow, or a short weekday date. */
function dayLabel(iso, todayIso) {
  const gap = daysBetween(todayIso, iso);
  if (gap === 0) return 'Today';
  if (gap === 1) return 'Tomorrow';
  return fmtDay(iso);
}

/** How soon a test is, as today, tomorrow, or in N days. */
function countdown(iso, todayIso) {
  const gap = daysBetween(todayIso, iso);
  return gap === 0 ? 'today' : gap === 1 ? 'tomorrow' : `in ${gap} days`;
}

const SHORT_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

/** Shrink a photo to at most 1600px on its long side and return { data (base64), mime }. Keeps uploads small and fast. */
async function shrinkPhoto(file) {
  if (!file.type.startsWith('image/')) return null;
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return { data: canvas.toDataURL('image/jpeg', 0.85).split(',')[1], mime: 'image/jpeg' };
  } catch {
    // Formats the browser can't draw (some HEIC photos): send the original if it's small enough.
    if (file.size > 2_800_000) return null;
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
    return { data, mime: file.type || 'image/jpeg' };
  }
}

/** Read a file as base64 without the data-URL prefix. */
const readBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(',')[1]);
  reader.onerror = reject;
  reader.readAsDataURL(file);
});

const ext = (file) => (file.name.split('.').pop() || '').toLowerCase();
const OFFICE = ['doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'odt', 'ods', 'pages', 'numbers'];
const TEXT_TYPES = { txt: 'text/plain', csv: 'text/csv', tsv: 'text/plain', md: 'text/plain', html: 'text/html', htm: 'text/html' };

/** Turn any supported timetable file into { data (base64), mime }, or a string explaining why not. */
async function prepareTimetable(file) {
  const kind = ext(file);
  if (file.type === 'application/pdf' || kind === 'pdf') {
    if (file.size > 3_200_000) return 'That PDF is over 3 MB. Upload only the page with your timetable, or take a screenshot of it.';
    return { data: await readBase64(file), mime: 'application/pdf' };
  }
  if (TEXT_TYPES[kind] || file.type.startsWith('text/')) {
    if (file.size > 500_000) return 'That file is too large. Copy just the timetable part into a smaller file.';
    return { data: await readBase64(file), mime: TEXT_TYPES[kind] || 'text/plain' };
  }
  if (OFFICE.includes(kind)) return 'Word, Excel and PowerPoint files can’t be read directly. Save it as a PDF (File, then Save as or Export, then PDF) and upload that.';
  if (file.type.startsWith('image/') || ['heic', 'heif', 'jpg', 'jpeg', 'png', 'webp'].includes(kind)) {
    return (await shrinkPhoto(file)) || 'That photo is too large to send. Take a screenshot of it and try again.';
  }
  return 'I can read photos, screenshots, PDFs, text or CSV files and .ics calendars. Save your timetable as one of those and try again.';
}

const EMPTY_FORM = (todayIso) => ({ kind: 'class', title: '', subject: '', weekday: (localDate(todayIso).getDay() + 6) % 7, date: todayIso, start_time: '09:00', end_time: '10:00', location: '' });

/** Schedule section: week agenda, coming tests, reminder settings, and timetable upload. */
export default function Schedule({ api, agenda, events, tasks, subjects, todayIso, subjectTone, reminders, onChanged, onError }) {
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState(() => EMPTY_FORM(todayIso));
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [note, setNote] = useState('');
  const photoRef = useRef(null);
  const [reading, setReading] = useState(false);
  const [review, setReview] = useState(null);

  const week = useMemo(() => {
    const days = [];
    for (let offset = 0; offset < 7; offset += 1) {
      const day = localDate(todayIso);
      day.setDate(day.getDate() + offset);
      const iso = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
      days.push({ iso, items: agenda.filter((item) => item.date === iso) });
    }
    return days.filter((day) => day.items.length || day.iso === todayIso);
  }, [agenda, todayIso]);

  const tests = useMemo(() => events
    .filter((event) => event.kind === 'test' && event.date >= todayIso)
    .sort((a, b) => a.date.localeCompare(b.date) || (a.start_time || '').localeCompare(b.start_time || ''))
    .slice(0, 3)
    .map((event) => {
      const sessions = tasks.filter((task) => sessionOf(task, event));
      return { ...event, sessions: sessions.length, sessionsDone: sessions.filter((task) => task.completed).length };
    }), [events, tasks, todayIso]);

  /** Save a new or edited class, test, or event. */
  async function submit(event) {
    event.preventDefault();
    if (form.title.trim().length < 2) { setNote('Give it a name with at least two characters.'); return; }
    setSaving(true);
    try {
      const body = { kind: form.kind, title: form.title.trim(), subject: form.subject.trim(), location: form.location.trim(),
        start_time: form.start_time || null, end_time: form.end_time || null,
        ...(form.kind === 'class' ? { weekday: Number(form.weekday) } : { date: form.date }) };
      const response = await apiFetch(`${api}/events${editingId ? `/${editingId}` : ''}`, { method: editingId ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (!response.ok) throw new Error('save failed');
      const created = await response.json();
      const planned = created.planned_sessions?.length || 0;
      const verb = editingId ? 'Saved' : 'Added';
      setNote(planned ? `${verb}. ${planned} study session${planned === 1 ? '' : 's'} planned before the test.` : `${verb} ${body.title}.`);
      setForm(EMPTY_FORM(todayIso));
      setAdding(false);
      setEditingId(null);
      await onChanged();
    } catch {
      setNote('Could not add that. Check the details and try again.');
    } finally {
      setSaving(false);
    }
  }

  /** Import an .ics calendar file. */
  async function importFile(event, picked) {
    const file = picked || event.target.files?.[0];
    if (!picked) event.target.value = '';
    if (!file) return;
    if (file.size > 2_000_000) { setNote('That file is too large. Export a single calendar, under 2 MB.'); return; }
    try {
      const response = await apiFetch(`${api}/events/import`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ content: await file.text() }) });
      const result = await response.json();
      if (!response.ok) { setNote(result.detail || 'Could not read that calendar file.'); return; }
      const parts = [`${result.class} class${result.class === 1 ? '' : 'es'}`, `${result.test} test${result.test === 1 ? '' : 's'}`, `${result.event} event${result.event === 1 ? '' : 's'}`];
      setNote(`Imported ${parts.join(', ')}.${result.study_sessions ? ` Planned ${result.study_sessions} study sessions before tests.` : ''}${result.skipped ? ` Skipped ${result.skipped} past or already added.` : ''}`);
      await onChanged();
    } catch {
      onError('Could not import that calendar. Please try again.');
    }
  }

  /** Read a timetable upload, or import it when the file is a calendar. */
  async function readPhoto(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (ext(file) === 'ics' || file.type === 'text/calendar') { await importFile(event, file); return; }
    setReading(true);
    setReview(null);
    setNote('');
    try {
      const photo = await prepareTimetable(file);
      if (typeof photo === 'string') { setNote(photo); return; }
      const response = await apiFetch(`${api}/timetable/photo`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ image: photo.data, mime: photo.mime }) });
      const result = await response.json();
      if (!response.ok) { setNote(result.detail || 'Could not read that file. Please try again.'); return; }
      if (!result.items.length) { setNote(result.note || 'I couldn’t find any classes in that file.'); return; }
      setReview({ note: result.note, items: result.items.map((item, index) => ({ ...item, key: index, keep: true })) });
      requestAnimationFrame(() => document.querySelector('.photo-review')?.scrollIntoView({ block: 'start', behavior: 'smooth' }));
    } catch {
      onError('Could not read that file. Check your connection and try again.');
    } finally {
      setReading(false);
    }
  }

  const editItem = (key, field) => (event) => setReview((current) => ({ ...current,
    items: current.items.map((item) => (item.key === key ? { ...item, [field]: event.target.type === 'checkbox' ? event.target.checked : event.target.value } : item)) }));

  /** Add the timetable rows the student kept after review. */
  async function addReviewed() {
    const chosen = review.items.filter((item) => item.keep && item.title.trim().length >= 2 && item.start_time);
    if (!chosen.length) { setReview(null); return; }
    setSaving(true);
    try {
      const items = chosen.map(({ kind, title, subject, weekday, date, start_time, end_time, location }) => ({
        kind, title: title.trim(), subject: (subject || title).trim().slice(0, 60), location: (location || '').trim(),
        start_time, end_time: end_time || null, ...(kind === 'class' ? { weekday: Number(weekday) } : { date }) }));
      const response = await apiFetch(`${api}/events/batch`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) });
      const result = await response.json();
      if (!response.ok) throw new Error('batch failed');
      const parts = [result.class && `${result.class} class${result.class === 1 ? '' : 'es'}`, result.test && `${result.test} test${result.test === 1 ? '' : 's'}`].filter(Boolean);
      setNote(`Added ${parts.join(' and ') || 'nothing new'}.${result.study_sessions ? ` Planned ${result.study_sessions} study sessions before tests.` : ''}${result.skipped ? ` Skipped ${result.skipped} already in your plan.` : ''}`);
      setReview(null);
      await onChanged();
    } catch {
      onError('Could not add those. Please try again.');
    } finally {
      setSaving(false);
    }
  }

  /** Remove a class, test, or event after the student confirms. */
  async function remove(item) {
    if (!(await ask(item.recurring ? `Remove “${item.title}” on ${WEEKDAYS[(localDate(item.date).getDay() + 6) % 7]}s from your timetable?` : `Remove “${item.title}”?`, { confirm: 'Remove', danger: true }))) return;
    try {
      const response = await apiFetch(`${api}/events/${item.id}`, { method: 'DELETE' });
      if (!response.ok) throw new Error('delete failed');
      await onChanged();
    } catch {
      onError('Could not remove that. Please try again.');
    }
  }

  const set = (key) => (event) => setForm({ ...form, [key]: event.target.value });

  /** Open the form with this agenda item's stored details. */
  function startEdit(item) {
    const event = events.find((entry) => entry.id === item.id);
    if (!event) return;
    setForm({ kind: event.kind, title: event.title, subject: event.subject || '', weekday: event.weekday ?? 0, date: event.date || todayIso,
      start_time: event.start_time || '', end_time: event.end_time || '', location: event.location || '' });
    setEditingId(event.id);
    setAdding(true);
    setNote('');
    requestAnimationFrame(() => document.querySelector('.event-form input')?.focus());
  }
  /** Close the add/edit form and clear its fields. */
  function closeForm() {
    setAdding(false);
    setEditingId(null);
    setForm(EMPTY_FORM(todayIso));
    setNote('');
  }

  return <section className="schedule" id="schedule" aria-labelledby="schedule-heading">
    <div className="section-head">
      <div><h2 id="schedule-heading">Schedule</h2><p>Classes, tests and academic dates. Tests get study sessions planned before them.</p></div>
      <div className="schedule-actions">
        <input ref={photoRef} type="file" accept="image/*,.heic,.heif,.pdf,application/pdf,.ics,text/calendar,.txt,.csv,.tsv,text/plain,text/csv,.doc,.docx,.xls,.xlsx,.ppt,.pptx" className="sr-only" tabIndex={-1} onChange={readPhoto} aria-hidden="true"/>
        <button className="button button-quiet" type="button" onClick={() => photoRef.current?.click()} disabled={reading}><Upload/> {reading ? 'Reading…' : 'Upload timetable'}</button>
        <button className="button button-ink" type="button" onClick={() => (adding ? closeForm() : (setAdding(true), setNote('')))} aria-expanded={adding}>{adding ? <><X/> Close</> : <><CalendarPlus/> Add</>}</button>
      </div>
    </div>
    {note && <p className="schedule-note" role="status">{note}</p>}
    {reading && <p className="schedule-note" role="status">Reading your timetable. This takes a few seconds.</p>}

    {review && <div className="panel photo-review">
      <div className="photo-review-head">
        <div><h3>Check what I read</h3><p>Fix anything that’s wrong and untick what you don’t want. Nothing is added until you confirm.</p></div>
      </div>
      {review.note && <p className="photo-review-note">{review.note}</p>}
      <ul className="photo-review-list">{review.items.map((item) => <li key={item.key} className={item.keep ? '' : 'is-off'}>
        <input type="checkbox" checked={item.keep} onChange={editItem(item.key, 'keep')} aria-label={`Keep ${item.title}`}/>
        <em className={`tag review-kind ${item.kind === 'test' ? 'tag-today' : 'tag-scheduled'}`}>{KIND_LABEL[item.kind]}</em>
        <label className="review-name"><span className="sr-only">Name</span><input value={item.title} maxLength="120" onChange={editItem(item.key, 'title')}/></label>
        {item.kind === 'class'
          ? <label><span className="sr-only">Day</span><select className="select" value={item.weekday} onChange={editItem(item.key, 'weekday')}>{SHORT_DAYS.map((day, index) => <option key={day} value={index}>{day}</option>)}</select></label>
          : <label><span className="sr-only">Date</span><input type="date" value={item.date} min={todayIso} onChange={editItem(item.key, 'date')}/></label>}
        <label><span className="sr-only">Starts</span><input type="time" value={item.start_time} onChange={editItem(item.key, 'start_time')}/></label>
        <label><span className="sr-only">Ends</span><input type="time" value={item.end_time || ''} onChange={editItem(item.key, 'end_time')}/></label>
        <label className="review-room"><span className="sr-only">Room</span><input value={item.location || ''} maxLength="120" placeholder="Room" onChange={editItem(item.key, 'location')}/></label>
      </li>)}</ul>
      <p className="photo-review-privacy">Read by Google Gemini. Your file isn’t stored by StudyFlow.</p>
      <div className="modal-actions">
        <button className="button button-quiet" type="button" onClick={() => setReview(null)} disabled={saving}>Cancel</button>
        <button className="button button-ink" type="button" onClick={addReviewed} disabled={saving || !review.items.some((item) => item.keep)}>{saving ? 'Adding…' : `Add ${review.items.filter((item) => item.keep).length} to my timetable`}</button>
      </div>
    </div>}

    {adding && <form className="panel event-form" onSubmit={submit}>
      {editingId && <p className="event-form-title">{form.kind === 'class' ? `Editing this class on ${WEEKDAYS[form.weekday]}s` : `Editing ${form.title}`}</p>}
      <div className="segmented" role="group" aria-label="What are you adding?">{['class', 'test', 'event'].map((kind) => <button key={kind} type="button" className={form.kind === kind ? 'is-on' : ''} aria-pressed={form.kind === kind} onClick={() => setForm({ ...form, kind })}>{KIND_LABEL[kind]}</button>)}</div>
      <div className="form-grid">
        <label>Name<input required minLength="2" maxLength="120" value={form.title} onChange={set('title')} placeholder={form.kind === 'class' ? 'Statistics lecture' : form.kind === 'test' ? 'Statistics test' : 'Mid-semester break'}/></label>
        {form.kind !== 'event' && <label>Subject<input list="schedule-subjects" maxLength="60" value={form.subject} onChange={set('subject')} placeholder="Statistics"/></label>}
        {form.kind === 'class'
          ? <label>Day<select className="select" value={form.weekday} onChange={set('weekday')}>{WEEKDAYS.map((day, index) => <option key={day} value={index}>{day}</option>)}</select></label>
          : <label>Date<input type="date" required value={form.date} min={todayIso} onChange={set('date')}/></label>}
        <label>Starts<input type="time" value={form.start_time} onChange={set('start_time')} required={form.kind === 'class'}/></label>
        <label>Ends<input type="time" value={form.end_time} onChange={set('end_time')}/></label>
        {form.kind !== 'event' && <label>Room<input maxLength="120" value={form.location} onChange={set('location')} placeholder="Room B2"/></label>}
      </div>
      <datalist id="schedule-subjects">{subjects.map((subject) => <option key={subject} value={subject}/>)}</datalist>
      <div className="modal-actions"><button className="button button-ink" disabled={saving}>{saving ? 'Saving…' : editingId ? 'Save changes' : form.kind === 'test' ? 'Add test and plan study' : `Add ${form.kind}`}</button></div>
    </form>}

    <div className="schedule-grid">
      <div className="panel agenda">
        <h3>Next 7 days</h3>
        {agenda.length === 0
          ? <div className="agenda-empty"><b>No classes or tests yet.</b><span>Press Upload timetable and choose a photo, screenshot or PDF of your timetable, or an .ics calendar file. You can also add classes one by one, or tell the assistant, like “I have Statistics on Mondays and Wednesdays, 9 to 11”.</span></div>
          : <ol className="agenda-days">{week.map((day) => <li key={day.iso} className={day.iso === todayIso ? 'is-today' : ''}>
            <h4>{dayLabel(day.iso, todayIso)}{day.iso === todayIso && <span>{fmtDay(day.iso)}</span>}</h4>
            {day.items.length === 0 ? <p className="agenda-free">No classes today.</p> : <ul>{day.items.map((item) => <li key={`${item.id}-${item.date}`} className={`agenda-item kind-${item.kind}`}>
              <span className="agenda-time">{item.start_time || 'All day'}{item.end_time && <small>{item.end_time}</small>}</span>
              <span className={`agenda-bar ${item.subject ? `route-${subjectTone(item.subject)}` : ''}`} aria-hidden="true"/>
              <button type="button" className="agenda-main" onClick={() => startEdit(item)} aria-label={`Edit ${item.title}`}><b>{item.title}</b><span>{item.kind !== 'class' && <em className={`tag tag-${item.kind === 'test' ? 'today' : 'scheduled'}`}>{KIND_LABEL[item.kind]}</em>}{item.location && <><MapPin aria-hidden="true"/>{item.location}</>}</span></button>
              <button type="button" className="icon-button" onClick={() => remove(item)} aria-label={`Remove ${item.title}`}><Trash2/></button>
            </li>)}</ul>}
          </li>)}</ol>}
      </div>

      <div className="schedule-side">
        <div className="panel">
          <h3>Coming tests</h3>
          {tests.length === 0 ? <p className="panel-empty">No tests scheduled. Add one and StudyFlow plans study sessions before it.</p>
            : <ul className="test-list">{tests.map((test) => <li key={test.id}>
              <span className="test-icon" aria-hidden="true"><GraduationCap/></span>
              <div><b>{test.title}</b><span>{fmtDay(test.date)}{test.start_time ? ` · ${test.start_time}` : ''} · <strong>{countdown(test.date, todayIso)}</strong></span>
                {test.sessions > 0 && <span className="test-progress"><span className="line-track" aria-hidden="true"><span style={{ width: `${Math.round(test.sessionsDone / test.sessions * 100)}%` }}/></span>{test.sessionsDone} of {test.sessions} study sessions done</span>}</div>
            </li>)}</ul>}
        </div>
        <div className="panel reminders">
          <h3>Reminders</h3>
          <label className="toggle-row"><span>Morning summary<small>Today’s classes, tests and what’s due</small></span><span className="toggle-pair"><input type="time" aria-label="Morning summary time" value={reminders.settings.morningAt} onChange={(event) => reminders.update({ morningAt: event.target.value })} disabled={!reminders.settings.morning}/><input type="checkbox" role="switch" aria-label="Morning summary" checked={reminders.settings.morning} onChange={(event) => reminders.update({ morning: event.target.checked })}/></span></label>
          <label className="toggle-row"><span>Classes and events<small>{reminders.settings.lead} minutes before they start</small></span><input type="checkbox" role="switch" checked={reminders.settings.classes} onChange={(event) => reminders.update({ classes: event.target.checked })}/></label>
          <label className="toggle-row"><span>Tests<small>The evening before and that morning</small></span><input type="checkbox" role="switch" checked={reminders.settings.tests} onChange={(event) => reminders.update({ tests: event.target.checked })}/></label>
          <label className="toggle-row"><span>Breaks<small>After each focus block, and a longer rest after 90 minutes</small></span><input type="checkbox" role="switch" checked={reminders.settings.rest} onChange={(event) => reminders.update({ rest: event.target.checked })}/></label>
          <label className="toggle-row"><span>Bedtime<small>A nudge to stop and sleep</small></span><span className="toggle-pair"><input type="time" aria-label="Bedtime" value={reminders.settings.bedtime} onChange={(event) => reminders.update({ bedtime: event.target.value })} disabled={!reminders.settings.sleep}/><input type="checkbox" role="switch" aria-label="Bedtime reminder" checked={reminders.settings.sleep} onChange={(event) => reminders.update({ sleep: event.target.checked })}/></span></label>
          <div className="notify-row">
            {reminders.permission === 'granted' ? <span className="notify-on"><Bell aria-hidden="true"/> Desktop notifications on</span>
              : reminders.permission === 'denied' ? <span className="notify-off"><BellOff aria-hidden="true"/> Notifications are blocked in your browser settings</span>
                : reminders.permission === 'unsupported' ? <span className="notify-off"><BellOff aria-hidden="true"/> This browser can't show notifications</span>
                  : <button className="button button-quiet button-sm" type="button" onClick={reminders.requestPermission}><Bell/> Turn on desktop notifications</button>}
            <small>Reminders appear while StudyFlow is open in a tab.</small>
          </div>
        </div>
      </div>
    </div>
  </section>;
}
