import React from 'react';
import ReactDOM from 'react-dom/client';
import './styles/tokens.css';
import './styles/base.css';
import App from './App';
import { LoginGate } from './components/LoginGate';
import { ErrorBoundary } from './components/ErrorBoundary';
import { Gallery } from './ui/Gallery';

const params = new URLSearchParams(window.location.search);
const root = ReactDOM.createRoot(document.getElementById('root') as HTMLElement);

if (params.get('view') === 'ds') {
  // Галерея дизайн-системы: без API и без логина.
  root.render(<React.StrictMode><Gallery /></React.StrictMode>);
} else {
  root.render(
    <React.StrictMode>
      <LoginGate>
        <ErrorBoundary>
          <App />
        </ErrorBoundary>
      </LoginGate>
    </React.StrictMode>
  );
}
