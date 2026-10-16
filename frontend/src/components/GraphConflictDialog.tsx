import React, { useEffect, useState } from 'react';
import { Alert, Button, Dialog, IconDownload, IconSave } from '../ui';
import type { GraphConflictInfo } from '../api';
import './graphConflict.css';

type Stage = 'choose' | 'reload' | 'overwrite';

interface GraphConflictDialogProps {
  /** null — диалог закрыт. */
  conflict: GraphConflictInfo | null;
  /** Скачать файл с правками и загрузить актуальную версию. */
  onDownloadAndReload: () => Promise<void>;
  /** Загрузить актуальную версию, правки редактора пропадут. */
  onReload: () => Promise<void>;
  /** Сохранить поверх чужой версии (force). */
  onOverwrite: () => Promise<void>;
  /** Остаться в редакторе с правками. */
  onCancel: () => void;
}

const pad = (n: number) => String(n).padStart(2, '0');

/** «17 октября в 09:41»; null, если время неизвестно или не разобрать. */
export function formatSavedAt(iso: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const date = d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
  return `${date} в ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function describeWho(c: GraphConflictInfo): string {
  const when = formatSavedAt(c.updated_at);
  const who = c.updated_by ? `сохранил(а) ${c.updated_by}` : 'был сохранён другим пользователем';
  return `Пока вы редактировали, этот план ${who}${when ? ` ${when}` : ''}. Если сохранить сейчас, их правки будут потеряны.`;
}

export const GraphConflictDialog: React.FC<GraphConflictDialogProps> = ({
  conflict, onDownloadAndReload, onReload, onOverwrite, onCancel,
}) => {
  const [stage, setStage] = useState<Stage>('choose');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Каждый новый конфликт начинается с выбора действия.
  useEffect(() => {
    if (conflict) { setStage('choose'); setBusy(false); setError(null); }
  }, [conflict]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true); setError(null);
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const close = () => { if (!busy) onCancel(); };

  let footer: React.ReactNode;
  let body: React.ReactNode;

  if (stage === 'choose') {
    footer = <Button onClick={close} disabled={busy}>Отмена, остаться в редакторе</Button>;
    body = (
      <>
        <ul className="gc__opts">
          <li className="gc__opt">
            <Button variant="primary" fullWidth iconLeft={<IconDownload />} loading={busy} disabled={busy} data-autofocus
              onClick={() => run(onDownloadAndReload)}>
              Скачать мои правки и загрузить актуальную версию
            </Button>
            <p className="gc__hint">Ваши правки сохранятся в файл на компьютере, в редакторе откроется то, что сохранено на сервере.</p>
          </li>
          <li className="gc__opt">
            <Button variant="subtle" fullWidth disabled={busy} onClick={() => setStage('reload')}>
              Загрузить актуальную версию
            </Button>
            <p className="gc__hint">Ваши правки пропадут.</p>
          </li>
          <li className="gc__opt">
            <Button variant="danger" fullWidth iconLeft={<IconSave />} disabled={busy} onClick={() => setStage('overwrite')}>
              Сохранить поверх
            </Button>
            <p className="gc__hint">Ваша версия заменит сохранённую на сервере.</p>
          </li>
        </ul>
      </>
    );
  } else {
    const isReload = stage === 'reload';
    footer = (
      <>
        <Button onClick={() => { setStage('choose'); setError(null); }} disabled={busy}>Назад</Button>
        <Button variant={isReload ? 'primary' : 'danger'} solid={!isReload} loading={busy} disabled={busy} data-autofocus
          onClick={() => run(isReload ? onReload : onOverwrite)}>
          {isReload ? 'Да, загрузить актуальную версию' : 'Да, сохранить поверх'}
        </Button>
      </>
    );
    body = (
      <p className="gc__confirm">
        {isReload
          ? 'Ваши несохранённые правки будут потеряны. Загрузить актуальную версию плана?'
          : 'Правки другого пользователя будут перезаписаны вашей версией, вернуть их не получится. Сохранить поверх?'}
      </p>
    );
  }

  return (
    <Dialog open={conflict !== null} onClose={close} title="План уже изменён" size="sm" dismissOnOverlay={false} footer={footer}>
      <div className="gc">
        {conflict && <p className="gc__lead">{describeWho(conflict)}</p>}
        {body}
        {error && (
          <Alert tone="danger" title="Не удалось выполнить действие">
            Проверьте соединение и попробуйте ещё раз. Ваши правки в редакторе не потеряны.
            <span className="gc__tech">{error}</span>
          </Alert>
        )}
      </div>
    </Dialog>
  );
};
