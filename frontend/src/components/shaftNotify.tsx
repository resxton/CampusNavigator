import React from 'react';
import { createRoot, Root } from 'react-dom/client';
import { Alert, AlertTone } from '../ui';

// Мини-тост для уведомлений из стора (автопривязка к шахте происходит при постановке точки,
// когда никакой диалог не открыт, а ToastProvider в приложении не подключён).
// Использует те же классы ui-toasts / ui-toast, что и ToastProvider из ui/Overlays.
interface Item { id: number; tone: AlertTone; message: string }

let root: Root | null = null;
let items: Item[] = [];
let counter = 0;

function render() {
  if (!root) {
    const host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
  }
  root.render(
    <div className="ui-toasts" aria-live="polite">
      {items.map((t) => (
        <Alert key={t.id} tone={t.tone} className="ui-toast" onClose={() => dismiss(t.id)}>{t.message}</Alert>
      ))}
    </div>,
  );
}

function dismiss(id: number) {
  items = items.filter((t) => t.id !== id);
  render();
}

export function notify(message: string, tone: AlertTone = 'info', durationMs = 7000) {
  const id = ++counter;
  items = [...items, { id, tone, message }];
  render();
  if (durationMs > 0) window.setTimeout(() => dismiss(id), durationMs);
}
