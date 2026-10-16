import React, { useEffect, useState } from 'react';
import { Point } from '../types';
import { useEditorStore } from '../store/editorStore';
import { Alert, Badge, Button, Dialog, IconLink, IconTrash, NODE_TYPE_LABEL, NodeTypeIcon, TextField } from '../ui';
import './panels.css';

interface Props {
  point: Point;
  onClose: () => void;
}

const COORD_PAIR = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/;

const NAME_HINT: Record<string, string> = {
  stairs: 'Лестницы с одинаковым названием на разных этажах автоматически связываются между собой.',
  elevator: 'Лифты с одинаковым названием на разных этажах автоматически связываются между собой.',
  passage: 'Переходы с одинаковым названием на разных этажах автоматически связываются между собой.',
  exit: 'Например: «Главный вход». Название видно в поиске и в маршруте.',
  room: 'Например: «Аудитория 101». Название видно в поиске и в маршруте.',
};

export function NodeEditPanel({ point, onClose }: Props) {
  const { updateNode, removePoint } = useEditorStore();

  const [name, setName] = useState(point.name ?? '');
  const [lat, setLat]   = useState(point.lat != null ? String(point.lat) : '');
  const [lon, setLon]   = useState(point.lon != null ? String(point.lon) : '');
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    setName(point.name ?? '');
    setLat(point.lat != null ? String(point.lat) : '');
    setLon(point.lon != null ? String(point.lon) : '');
    setConfirmDelete(false);
  }, [point.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const isExit = point.node_type === 'exit';
  const typeLabel = NODE_TYPE_LABEL[point.node_type] ?? point.node_type;

  const latNum = lat.trim() !== '' ? parseFloat(lat) : undefined;
  const lonNum = lon.trim() !== '' ? parseFloat(lon) : undefined;
  const latError = latNum !== undefined && (isNaN(latNum) || latNum < -90 || latNum > 90)
    ? 'Широта — число от −90 до 90, например 55.7654' : undefined;
  const lonError = lonNum !== undefined && (isNaN(lonNum) || lonNum < -180 || lonNum > 180)
    ? 'Долгота — число от −180 до 180, например 37.6842' : undefined;
  const hasError = isExit && !!(latError || lonError);

  const save = () => {
    if (hasError) return;
    updateNode(point.id, {
      name: name.trim() || undefined,
      lat: latNum !== undefined && !isNaN(latNum) ? latNum : undefined,
      lon: lonNum !== undefined && !isNaN(lonNum) ? lonNum : undefined,
    });
    onClose();
  };

  const remove = () => {
    removePoint(point.id);
    onClose();
  };

  const onEnter = (e: React.KeyboardEvent) => { if (e.key === 'Enter') save(); };

  if (confirmDelete) {
    return (
      <Dialog
        key="confirm"
        open
        onClose={() => setConfirmDelete(false)}
        title="Удалить точку?"
        size="sm"
        footer={
          <>
            <Button variant="ghost" data-autofocus onClick={() => setConfirmDelete(false)}>Не удалять</Button>
            <Button variant="danger" solid iconLeft={<IconTrash size={18} />} onClick={remove}>Да, удалить точку</Button>
          </>
        }
      >
        <p>Будет удалена точка «{point.name || typeLabel}» и все линии, которые к ней подходят. Помещения, у которых она была входом, останутся без входа.</p>
        <p className="pn-muted">Если удалите по ошибке, воспользуйтесь отменой последнего действия.</p>
      </Dialog>
    );
  }

  return (
    <Dialog
      key="edit"
      open
      onClose={onClose}
      title="Свойства точки"
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Отмена</Button>
          <Button variant="primary" onClick={save} disabled={hasError}>Применить</Button>
        </>
      }
    >
      <div className="pn-row">
        <span className="pn-muted">Тип точки:</span>
        <Badge tone="accent" icon={<NodeTypeIcon type={point.node_type} size={14} color="currentColor" />}>{typeLabel}</Badge>
      </div>

      <TextField
        label="Название"
        data-autofocus
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={onEnter}
        hint={NAME_HINT[point.node_type] ?? 'Необязательно. Название видно в поиске и в маршруте.'}
      />

      {isExit && (
        <>
          <Alert tone="info">Координаты нужны, чтобы строить уличную часть маршрута от этого выхода.</Alert>
          <div className="pn-grid-2">
            <TextField
              label="Широта"
              inputMode="decimal"
              value={lat}
              error={latError}
              onKeyDown={onEnter}
              onChange={(e) => {
                const v = e.target.value;
                const m = v.match(COORD_PAIR);
                if (m) { setLat(m[1]); setLon(m[2]); } else { setLat(v); }
              }}
              placeholder="55.7654"
              hint="Можно вставить обе координаты через запятую"
            />
            <TextField
              label="Долгота"
              inputMode="decimal"
              value={lon}
              error={lonError}
              onKeyDown={onEnter}
              onChange={(e) => {
                const v = e.target.value;
                const m = v.match(COORD_PAIR);
                if (m) { setLat(m[1]); setLon(m[2]); } else { setLon(v); }
              }}
              placeholder="37.6842"
            />
          </div>
          {lat && lon && !hasError && (
            <a className="pn-link" href={`https://yandex.ru/maps/?pt=${lon},${lat}&z=18`} target="_blank" rel="noreferrer">
              <IconLink size={20} /> Проверить на карте (откроется в новой вкладке)
            </a>
          )}
        </>
      )}

      <div className="pn-danger-zone">
        <Button variant="danger" iconLeft={<IconTrash size={18} />} onClick={() => setConfirmDelete(true)}>Удалить точку</Button>
      </div>
    </Dialog>
  );
}
