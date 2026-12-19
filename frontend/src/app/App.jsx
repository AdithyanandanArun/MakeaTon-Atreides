import { Component } from 'react';
import { Connection } from './Connection.jsx';
import { BrowserRouter, useLocation } from 'react-router-dom';
import { AuthProvider } from '../context/AuthContext.jsx';
import { AppRoutes } from './routes.jsx';

class ErrorBoundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) return <section role="alert"><h1>Something went wrong</h1><p>Please try again. Unsaved changes may be lost.</p><button onClick={() => this.setState({ failed: false })}>Try again</button></section>;
    return this.props.children;
  }
}
function Page() {
  const location = useLocation();
  return <ErrorBoundary key={location.pathname + location.search}><AppRoutes /></ErrorBoundary>;
}
export function App() {
  return <ErrorBoundary><BrowserRouter><Connection /><AuthProvider><Page /></AuthProvider></BrowserRouter></ErrorBoundary>;
}
