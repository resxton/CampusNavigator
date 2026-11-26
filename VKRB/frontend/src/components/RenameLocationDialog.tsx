import React, { useId, useRef, useState } from 'react';
import { ApiError, Breadcrumb, renameBreadcrumb } from '../api';
import { Button, Dialog, TextField } from '../ui';
import { describeLoadError } from './entryErrors';

export function RenameLocationDialog({ target, siblings, onClose, onRenamed }: {
  target: Breadcrumb;
  siblings: string[];
  onClose: () => void;
  onRenamed: (name: string) => void;
}) {
  const [value, setValue] = useState(target.name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submitting = useRef(false);
  const formId = useId();
  const close = () => { if (!submitting.current) onClose(); };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (submitting.current) return;
    const name = value.trim();
    if (!name) { setError('Введите название.'); return; }
    if (name.length > 255) { setError('Название должно быть не длиннее 255 символов.'); return; }
    if (name === target.name) { onClose(); return; }
    if (siblings.some(other => other.trim().toLowerCase() === name.toLowerCase())) {
      setError('Такое название уже есть в списке. Укажите другое.');
      return;
    }
    submitting.current = true;
    setBusy(true);
    setError('');
    try {
      await renameBreadcrumb(target.level, target.id, name);
      onRenamed(name);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409 ? 'Такое название уже есть в списке.'
        : err instanceof ApiError && err.status === 404 ? 'Элемент уже удалён. Обновите список.'
          : describeLoadError(err));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };

  return <Dialog open onClose={close} title={`Переименовать «${target.name}»`} size="sm" dismissOnOverlay={!busy}
    footer={<>
      <Button onClick={close} disabled={busy}>Отмена</Button>
      <Button type="submit" form={formId} variant="primary" loading={busy}>Сохранить</Button>
    </>}>
    <form id={formId} onSubmit={submit} noValidate>
      <TextField label="Новое название" required value={value} maxLength={255} disabled={busy}
        error={error || undefined} data-autofocus autoFocus
        onChange={event => { setValue(event.target.value); setError(''); }} />
    </form>
  </Dialog>;
}
