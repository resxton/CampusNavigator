import React from 'react';
import { Alert, Button } from '../ui';

interface State { error: Error | null }

/** Ошибка при отрисовке не должна оставлять белый экран: показываем, что случилось, и даём выход. */
export class ErrorBoundary extends React.Component<{ children: React.ReactNode }, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('Ошибка интерфейса редактора', error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    const floor = new URLSearchParams(window.location.search).get('floor_id');
    return (
      <div style={{ maxWidth: 560, margin: '12vh auto', padding: '0 16px', display: 'flex', flexDirection: 'column', gap: 16 }}>
        <Alert tone="danger" title="Не удалось показать этот план">
          Редактор столкнулся с ошибкой{floor ? ` на этаже ${floor}` : ''}. Данные на сервере не пострадали: ничего не было сохранено.
          <code style={{ display: 'block', marginTop: 8, fontSize: 12, wordBreak: 'break-word' }}>{this.state.error.message}</code>
        </Alert>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <Button variant="primary" onClick={() => window.location.reload()}>Обновить страницу</Button>
          <Button variant="secondary" onClick={() => { window.location.href = floor ? `?view=select&floor_id=${floor}` : '?view=select'; }}>
            К выбору этажа
          </Button>
        </div>
      </div>
    );
  }
}
