import React, { useState } from 'react';
import { getToken, login } from '../api';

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
    setLoading(true);
    setError(null);
    try {
      await login(email, password);
      setAuthed(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{
      minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center',
      background: '#F9FAFB', fontFamily: 'system-ui, sans-serif',
    }}>
      <form onSubmit={submit} style={{
        width: 320, background: '#fff', border: '1px solid #E5E7EB', borderRadius: 10,
        boxShadow: '0 8px 32px rgba(0,0,0,0.08)', padding: 24, display: 'flex',
        flexDirection: 'column', gap: 12,
      }}>
        <div style={{ fontWeight: 600, fontSize: 16, marginBottom: 4 }}>Вход в редактор</div>
        <input
          type="email"
          required
          placeholder="Email"
          value={email}
          onChange={e => setEmail(e.target.value)}
          style={{ padding: '8px 10px', fontSize: 13, border: '1px solid #D1D5DB', borderRadius: 6 }}
        />
        <input
          type="password"
          required
          placeholder="Пароль"
          value={password}
          onChange={e => setPassword(e.target.value)}
          style={{ padding: '8px 10px', fontSize: 13, border: '1px solid #D1D5DB', borderRadius: 6 }}
        />
        {error && (
          <div style={{ fontSize: 12, color: '#DC2626', background: '#FEF2F2', padding: '6px 8px', borderRadius: 6 }}>
            {error}
          </div>
        )}
        <button
          type="submit"
          disabled={loading}
          style={{
            padding: '8px 0', fontSize: 13, fontWeight: 600, border: 'none', borderRadius: 6,
            background: loading ? '#E5E7EB' : '#2563EB', color: loading ? '#9CA3AF' : '#fff',
            cursor: loading ? 'default' : 'pointer',
          }}
        >
          {loading ? 'Входим…' : 'Войти'}
        </button>
        <div style={{ fontSize: 11, color: '#9CA3AF' }}>
          Нужна учётная запись с правами администратора — обычная регистрация
          мобильного приложения сюда не подходит.
        </div>
      </form>
    </div>
  );
}
