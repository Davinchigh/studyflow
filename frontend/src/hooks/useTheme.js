// Light and dark theme, stored on this device.
import { useEffect, useRef, useState } from 'react';

/** Theme name plus a setter. The first paint does not animate; later switches do. */
export function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem('studyflow-theme') || 'light');
  const themeApplied = useRef(false);
  useEffect(() => {
    const root = document.documentElement;
    // Ease only a user's switch; the first application on load should not animate.
    if (themeApplied.current) {
      root.classList.add('theme-switching');
      const timeout = setTimeout(() => root.classList.remove('theme-switching'), 300);
      root.dataset.theme = theme;
      localStorage.setItem('studyflow-theme', theme);
      return () => clearTimeout(timeout);
    }
    themeApplied.current = true;
    root.dataset.theme = theme;
    localStorage.setItem('studyflow-theme', theme);
  }, [theme]);
  return [theme, setTheme];
}
