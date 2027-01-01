// Which section is being read. Kept outside App so scrolling only re-renders the tab bar and the
// page heading, not the whole plan (that full re-render caused the stutter while scrolling).
import { useEffect, useState } from 'react';

let sectionNow = window.location.hash || '#overview';
const sectionListeners = new Set();

/** Record the section currently in view and notify the tab bar. */
export function setSection(value) {
  if (value === sectionNow) return;
  sectionNow = value;
  sectionListeners.forEach((listener) => listener(value));
}

/** The section hash currently in view, without re-rendering the rest of the page. */
export function useSection() {
  const [section, setLocal] = useState(sectionNow);
  useEffect(() => { sectionListeners.add(setLocal); setLocal(sectionNow); return () => { sectionListeners.delete(setLocal); }; }, []);
  return section;
}

/** Labels for the in-view section, used by the tab bar and the screen-reader heading. */
export const SECTION_NAMES = { '#schedule': 'Schedule', '#tasks': 'Board', '#week': 'Week', '#insights': 'Progress' };
