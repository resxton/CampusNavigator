import React, { useState, useEffect } from 'react';
import { useEditorStore } from '../store/editorStore';
import { Alert, Button, Dialog, NODE_TYPE_LABEL, Select, TextField, Textarea } from '../ui';
import { nodeTitle } from './panelParts';
import './panels.css';

export const PolygonEditDialog: React.FC = () => {
  const store = useEditorStore();
  const { editingPolygonIndex, polygons, dbObjects, points, updatePolygon, setEditingPolygonIndex } = store;

  const poly = editingPolygonIndex !== null ? polygons[editingPolygonIndex] : null;

  const [name, setName]               = useState('');
  const [description, setDescription] = useState('');
  const [objectId, setObjectId]       = useState<number | ''>('');
  const [entryNodeId, setEntryNodeId] = useState('');

  useEffect(() => {
    if (!poly) return;
    setName(poly.name ?? '');
    setDescription(poly.description ?? '');
    setObjectId(poly.object_id ?? '');
    setEntryNodeId(poly.nav_node_client_ids?.[0] ?? '');
  }, [editingPolygonIndex]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!poly || editingPolygonIndex === null) return null;

  const close = () => setEditingPolygonIndex(null);

  const handleConfirm = () => {
    updatePolygon(editingPolygonIndex, {
      name:                name.trim() || undefined,
      description:         description.trim() || null,
      object_id:           objectId === '' ? undefined : objectId,
      // The select edits the primary entrance only; further entrances (set in the bind
      // dialog) are kept as they are.
      nav_node_client_ids: [
        ...(entryNodeId ? [entryNodeId] : []),
        ...(poly.nav_node_client_ids ?? []).slice(1),
      ],
    });
    close();
  };

  const roomPoints = points.filter(p => p.node_type === 'room');
  const extraEntrances = (poly.nav_node_client_ids?.length ?? 0) - 1;

  return (
    <Dialog
      open
      onClose={close}
      title="Свойства помещения"
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={close}>Отмена</Button>
          <Button variant="primary" onClick={handleConfirm}>Сохранить</Button>
        </>
      }
    >
      <TextField
        label="Название"
        data-autofocus
        value={name}
        onChange={e => setName(e.target.value)}
        placeholder="Например: Аудитория 101"
      />

      <Textarea
        label="Описание (необязательно)"
        value={description}
        onChange={e => setDescription(e.target.value)}
        placeholder="Например: лекционная аудитория на 120 мест"
      />

      <Select
        label="Связанное помещение в базе"
        value={objectId}
        hint="Если выбрать помещение из списка, контур будет ему соответствовать, а пустые поля заполнятся."
        onChange={e => {
          const id = Number(e.target.value) || '';
          setObjectId(id);
          if (id) {
            const obj = dbObjects.find(o => o.id === id);
            if (obj) {
              if (!name) setName(obj.name);
              if (!description) setDescription(obj.description ?? '');
            }
          }
        }}
      >
        <option value="">— не привязано —</option>
        {dbObjects.map(o => (
          <option key={o.id} value={o.id}>{o.name}</option>
        ))}
      </Select>

      <Select
        label="Основной вход"
        value={entryNodeId}
        onChange={e => setEntryNodeId(e.target.value)}
        hint="Точка на плане у двери помещения: к ней строится маршрут."
      >
        <option value="">— без входа —</option>
        {roomPoints.map(p => (
          <option key={p.id} value={p.id}>{nodeTitle(NODE_TYPE_LABEL.room, p.name, p.x, p.y)}</option>
        ))}
      </Select>

      {!entryNodeId && (
        <Alert tone="warning" title="Вход не выбран">Без входа маршрут до этого помещения построить не получится.</Alert>
      )}
      {extraEntrances > 0 && (
        <Alert tone="info">Есть ещё входы: {extraEntrances}. Их можно изменить в режиме привязки — здесь они сохранятся как есть.</Alert>
      )}
    </Dialog>
  );
};
