/* Compose the browser router. Shared layout and public routes live in routes.jsx. */
import { BrowserRouter } from 'react-router-dom';
import { AppRoutes } from './routes.jsx';

export function App() {
  return <BrowserRouter><AppRoutes /></BrowserRouter>;
}
