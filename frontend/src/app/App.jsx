import { Component } from 'react';
import { apiRequest } from '../api/client.js';
import { Connection } from './Connection.jsx';
import { BrowserRouter, useLocation } from 'react-router-dom';
import { AuthProvider } from '../context/AuthContext.jsx';
import { AppRoutes } from './routes.jsx';

class ErrorBoundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch() {
    apiRequest('/api/v1/monitoring/frontend-crash', { method: 'POST', timeout: 4000 })
      .then(({ reference }) => this.setState({ reference }))
      .catch(() => {}); // The recovery button also works offline.
  }
  render() {
    if (this.state.failed) return <section role="alert"><h1>Something went wrong</h1><p>Please try again. Unsaved changes may be lost.</p>{this.state.reference && <p>Support reference {this.state.reference}</p>}<button onClick={() => this.setState({ failed: false, reference: null })}>Try again</button></section>;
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
