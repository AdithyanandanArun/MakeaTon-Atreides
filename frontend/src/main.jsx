/* Mount the React app and shared styles; app/App owns routing composition. */
import '@fontsource-variable/inter';
import { createRoot } from 'react-dom/client';
import { App } from './app/App.jsx';
import './index.css';

const root = document.getElementById('root');
if (!root) throw new Error('React mount point is missing');
createRoot(root).render(<App />);
import './app/v2.css';
