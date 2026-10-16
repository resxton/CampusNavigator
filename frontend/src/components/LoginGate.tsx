import React, { useState } from 'react';
import { getToken, login } from '../api';
import { Alert, Button, Card, IconRoute, TextField } from '../ui';
import { describeLoginError } from './entryErrors';
import './entry.css';

interface Props {
  children: React.ReactNode;
}

/**
 * Gatekeeper for the editor: /admin/* now requires an is_admin Bearer token
 * (see backend app/api/deps.py:get_current_admin), so nothing in the app
 * works until we have one. Shows a login form until a token is stored,
 * then renders children. api.ts clears the token on any 401/403, which
 * naturally kicks the user back here on next reload.
 */
export function LoginGate({ children }: Props) {
  const [authed, setAuthed] = useState(() => getToken() !== null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  if (authed) return <>{children}</>;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading) return;
    setLoading(true);
    setError(null);
    try {
      await login(email, password);
      setAuthed(true);
    } catch (err) {
      setError(describeLoginError(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="entry-page entry-page--center">
      <Card className="entry-login">
        <form className="entry-login__form" onSubmit={submit}>
          <div className="entry-login__head">
            <span className="entry-logo" aria-hidden="true"><IconRoute size={20} /></span>
            <h1>Вход в редактор планов</h1>
            <p className="entry-muted">Введите email и пароль администратора.</p>
          </div>
          {error && <Alert tone="danger" title="Войти не получилось">{error}</Alert>}
          <TextField
            label="Email"
            type="email"
            name="email"
            autoComplete="username"
            required
            autoFocus
            value={email}
            onChange={e => setEmail(e.target.value)}
          />
          <TextField
            label="Пароль"
            type="password"
            name="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={e => setPassword(e.target.value)}
          />
          <Button type="submit" variant="primary" size="lg" fullWidth loading={loading}>
            {loading ? 'Входим…' : 'Войти'}
          </Button>
          <p className="entry-muted">
            Нужна учётная запись с правами администратора. Учётная запись мобильного
            приложения сюда не подходит.
          </p>
        </form>
      </Card>
    </main>
  );
}
