import { Connection } from './Connection.jsx';
import { BrowserRouter } from 'react-router-dom';
import { AuthProvider } from '../context/AuthContext.jsx';
import { AppRoutes } from './routes.jsx';

export function App() {
  return <BrowserRouter><Connection /><AuthProvider><AppRoutes /></AuthProvider></BrowserRouter>;
}
