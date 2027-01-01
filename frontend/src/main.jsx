// Mount the StudyFlow app. Screens, hooks, and the API client live in their own files.
import React from 'react';
import { createRoot } from 'react-dom/client';
import '@fontsource-variable/archivo/wdth.css';
import './styles.css';
import App from './App.jsx';

createRoot(document.getElementById('root')).render(<App/>);
