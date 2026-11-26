import React, { useEffect, useRef, useState } from 'react';
import { ApiError, Breadcrumb, LocationDeletionPreview, deleteLocation, previewLocationDeletion } from '../api';
import { Alert, Button, Dialog, IconTrash, Spinner } from '../ui';
import { describeLoadError } from './entryErrors';
import './locationDeletion.css';

const LABELS: Record<keyof LocationDeletionPreview['counts'], string> = {
  buildings: 'Здания', structures: 'Строения', floors: 'Этажи', plans: 'Планы', objects: 'Помещения',
  nodes: 'Навигационные точки', edges: 'Связи между точками', outdoor_links: 'Уличные переходы', shafts: 'Шахты лестниц и лифтов',
};

export function DeleteLocationDialog({ target, inEditor = false, onClose, onDeleted }: {
  target: Breadcrumb;
  inEditor?: boolean;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const [preview, setPreview] = useState<LocationDeletionPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [attempt, setAttempt] = useState(0);
  const submitting = useRef(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setPreview(null);
    previewLocationDeletion(target.level, target.id)
      .then(data => { if (active) { setPreview(data); setError(''); } })
      .catch(err => { if (active) setError(err instanceof ApiError && err.status === 404
        ? 'Элемент уже удалён. Закройте окно и обновите список.' : describeLoadError(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [target.level, target.id, attempt]);

  const close = () => { if (!submitting.current) onClose(); };
  const confirm = async () => {
    if (!preview || loading || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError('');
    try {
      await deleteLocation(target.level, target.id, preview.confirmation_token);
      onDeleted();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        onDeleted(); // someone else already removed it; reconcile the local tree
      } else if (err instanceof ApiError && err.status === 409) {
        setNotice('Состав данных изменился или удаление заблокировано. Проверьте обновлённый список и подтвердите ещё раз.');
        setAttempt(value => value + 1);
      } else {
        setError(describeLoadError(err));
      }
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };

  return (
    <Dialog open onClose={close} title={`Удалить «${preview?.name ?? target.name}»?`} dismissOnOverlay={!busy}
      footer={<>
        <Button onClick={close} disabled={busy} data-autofocus>Отмена</Button>
        <Button variant="danger" solid iconLeft={<IconTrash size={18} />} loading={busy}
          disabled={!preview || loading || busy} onClick={confirm}>Удалить</Button>
      </>}>
      <div className="ld-body" aria-busy={loading || busy}>
        <p>Удаление необратимо. Вместе с выбранным элементом будут удалены вложенные данные и их изображения.</p>
        {inEditor && <Alert tone="warning">Текущий план будет закрыт. Его несохранённые изменения будут потеряны.</Alert>}
        {notice && <Alert tone="warning" title="Нужно повторное подтверждение">{notice}</Alert>}
        {loading && <Spinner label="Проверяем состав удаления…" />}
        {error && <Alert tone="danger" title="Не удалось выполнить действие"
          actions={!preview && <Button onClick={() => setAttempt(value => value + 1)}>Повторить</Button>}>{error}</Alert>}
        {preview && !loading && <>
          <dl className="ld-counts">
            {Object.entries(LABELS).filter(([key]) => preview.counts[key as keyof typeof LABELS] > 0).map(([key, label]) => (
              <div key={key}><dt>{label}</dt><dd>{preview.counts[key as keyof typeof LABELS]}</dd></div>
            ))}
          </dl>
          {!Object.values(preview.counts).some(Boolean) && <p>Вложенных данных нет — будет удалён только выбранный элемент.</p>}
          {(preview.external_nodes > 0 || preview.external_objects > 0) &&
            <Alert tone="warning">Связи с оставшимися этажами будут разорваны.
              {preview.external_objects > 0 && ` У помещений вне удаляемого раздела будут удалены затронутые входы: ${preview.external_objects}.`}
            </Alert>}
        </>}
      </div>
    </Dialog>
  );
}
