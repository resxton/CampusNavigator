import React, { useEffect, useState } from 'react';
import { ExitZone, Point } from '../types';
import { findShaftByName, useEditorStore } from '../store/editorStore';
import { createShaft, ShaftKind } from '../api';
import { Alert, Badge, Button, Chip, Dialog, IconLink, IconPlus, IconTrash, NODE_TYPE_LABEL, NodeTypeIcon, SegmentedControl, Select, TextField } from '../ui';
import { PassageLinkHints } from './PassageLinkHints';
import './panels.css';

interface Props {
  point: Point;
  onClose: () => void;
}

const COORD_PAIR = /^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/;

const NEW_SHAFT = '__new';

const KIND_TEXT: Record<ShaftKind, { shaft: string; one: string }> = {
  stairs: { shaft: 'лестницы', one: 'лестницей' },
  elevator: { shaft: 'лифта', one: 'лифтом' },
};

const NAME_HINT: Record<string, string> = {
  stairs: 'Название видно в маршруте. Связь между этажами задаёт шахта (поле ниже), а не название.',
  elevator: 'Название видно в маршруте. Связь между этажами задаёт шахта (поле ниже), а не название.',
  passage: 'Переходы с одинаковым названием (точно, с учётом регистра) в разных строениях или на разных этажах одного здания соединяются между собой.',
  exit: 'Например: «Главный вход». Название видно в поиске и в маршруте.',
  room: 'Например: «Аудитория 101». Название видно в поиске и в маршруте.',
};

export function NodeEditPanel({ point, onClose }: Props) {
  const { updateNode, removePoint, shafts, structureId, planId, floorName, setShafts, initShaftContext } = useEditorStore();

  const [name, setName] = useState(point.name ?? '');
  const [lat, setLat]   = useState(point.lat != null ? String(point.lat) : '');
  const [lon, setLon]   = useState(point.lon != null ? String(point.lon) : '');
  const [confirmDelete, setConfirmDelete] = useState(false);

  // Шахта (stairs/elevator). shaftTouched — пользователь выбрал значение сам; иначе при сохранении
  // сработает автопривязка по названию (если шахты нет).
  const [shaftId, setShaftId] = useState<number | null>(point.shaft_id ?? null);
  const [shaftTouched, setShaftTouched] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newShaftName, setNewShaftName] = useState('');
  const [shaftBusy, setShaftBusy] = useState(false);
  const [shaftError, setShaftError] = useState<string | undefined>();
  const [exitZone, setExitZone] = useState<ExitZone>(point.exit_zone ?? 'outside');

  useEffect(() => {
    if (shafts == null) void initShaftContext();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setName(point.name ?? '');
    setLat(point.lat != null ? String(point.lat) : '');
    setLon(point.lon != null ? String(point.lon) : '');
    setConfirmDelete(false);
    setShaftId(point.shaft_id ?? null);
    setShaftTouched(false);
    setCreating(false);
    setShaftError(undefined);
    setExitZone(point.exit_zone ?? 'outside');
  }, [point.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const isExit = point.node_type === 'exit';
  const isShaftType = point.node_type === 'stairs' || point.node_type === 'elevator';
  const kind = point.node_type as ShaftKind;
  const initialZone: ExitZone = point.exit_zone ?? 'outside';

  const kindShafts = (shafts ?? []).filter(sh => sh.kind === kind);
  const selectedShaft = shaftId != null ? kindShafts.find(sh => sh.id === shaftId) : undefined;
  const sameNameShaft = shaftId == null && !shaftTouched ? findShaftByName(shafts, kind, name) : undefined;

  // Этажи, на которых уже есть узлы выбранной шахты (другие этажи — с сервера, этот — по текущему плану).
  const shaftFloors = (() => {
    if (!selectedShaft) return [] as string[];
    const others = selectedShaft.nodes.filter(n => n.plan_id !== planId);
    const seen = new Map<number, { name: string; level: number | null }>();
    others.forEach(n => seen.set(n.floor_id, { name: n.floor_name, level: n.level }));
    const list = [...seen.values()].sort((a, b) => (a.level ?? 0) - (b.level ?? 0)).map(f => f.name);
    return [...list, `${floorName || 'Этот этаж'} (этот)`];
  })();
  const otherFloorsCount = selectedShaft ? selectedShaft.nodes.filter(n => n.plan_id !== planId).length : 0;

  const pickShaft = (v: string) => {
    setShaftError(undefined);
    if (v === NEW_SHAFT) {
      setCreating(true);
      setNewShaftName(name.trim() || point.name || '');
      return;
    }
    setCreating(false);
    setShaftTouched(true);
    setShaftId(v === '' ? null : Number(v));
  };

  const submitNewShaft = async () => {
    const n = newShaftName.trim();
    if (!n) { setShaftError('Введите название шахты'); return; }
    if (structureId == null) { setShaftError('Не удалось определить структуру здания — обновите страницу'); return; }
    setShaftBusy(true);
    setShaftError(undefined);
    try {
      const created = await createShaft({ structure_id: structureId, kind, name: n });
      setShafts([...(shafts ?? []), created]);
      setShaftId(created.id);
      setShaftTouched(true);
      setCreating(false);
    } catch (e) {
      const msg = (e as Error).message;
      setShaftError(msg.includes('409')
        ? `Шахта «${n}» уже есть. Выберите её в списке или дайте другое название.`
        : `Не удалось создать шахту: ${msg}`);
    } finally {
      setShaftBusy(false);
    }
  };
  const typeLabel = NODE_TYPE_LABEL[point.node_type] ?? point.node_type;

  const latNum = lat.trim() !== '' ? parseFloat(lat) : undefined;
  const lonNum = lon.trim() !== '' ? parseFloat(lon) : undefined;
  const latError = latNum !== undefined && (isNaN(latNum) || latNum < -90 || latNum > 90)
    ? 'Широта — число от −90 до 90, например 55.7654' : undefined;
  const lonError = lonNum !== undefined && (isNaN(lonNum) || lonNum < -180 || lonNum > 180)
    ? 'Долгота — число от −180 до 180, например 37.6842' : undefined;
  const hasError = (isExit && !!(latError || lonError)) || creating;

  const save = () => {
    if (hasError) return;
    updateNode(point.id, {
      name: name.trim() || undefined,
      lat: latNum !== undefined && !isNaN(latNum) ? latNum : undefined,
      lon: lonNum !== undefined && !isNaN(lonNum) ? lonNum : undefined,
      ...(isShaftType && shaftTouched ? { shaft_id: shaftId } : {}),
      ...(isExit ? { exit_zone: exitZone } : {}),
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

      {point.node_type === 'passage' && (
        <PassageLinkHints
          name={name}
          nodeId={/^[1-9]\d*$/.test(point.id) ? Number(point.id) : null}
          onPick={setName}
        />
      )}

      {isShaftType && (
        <div className="pn-stack pn-stack--tight">
          <Select
            label={`Шахта ${KIND_TEXT[kind].shaft}`}
            value={creating ? NEW_SHAFT : shaftId ?? ''}
            onChange={(e) => pickShaft(e.target.value)}
            disabled={shafts == null}
            hint={shafts == null
              ? 'Список шахт пока не загружен. Точку можно сохранить и так.'
              : `Все точки одной шахты на разных этажах считаются одной ${kind === 'stairs' ? 'лестницей' : 'лифтом'}; маршрут идёт между ними по шахте.`}
          >
            <option value="">— без шахты —</option>
            {kindShafts.map(sh => <option key={sh.id} value={sh.id}>{sh.name}</option>)}
            <option value={NEW_SHAFT}>Создать новую шахту…</option>
          </Select>

          {creating && (
            <div className="pn-subform">
              <TextField
                label="Название новой шахты"
                value={newShaftName}
                onChange={(e) => setNewShaftName(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void submitNewShaft(); } }}
                error={shaftError}
                data-autofocus
              />
              <div className="pn-row">
                <Button variant="primary" iconLeft={<IconPlus size={18} />} onClick={submitNewShaft} loading={shaftBusy}>Создать шахту</Button>
                <Button variant="ghost" onClick={() => { setCreating(false); setShaftError(undefined); }} disabled={shaftBusy}>Отмена</Button>
              </div>
            </div>
          )}
          {!creating && shaftError && <Alert tone="danger">{shaftError}</Alert>}

          {selectedShaft && (
            <div className="pn-stack pn-stack--tight">
              <span className="pn-label">Узлы этой шахты есть на этажах</span>
              <div className="pn-chips">{shaftFloors.map(f => <Chip key={f}>{f}</Chip>)}</div>
              {otherFloorsCount === 0 && (
                <p className="pn-muted">Пока на других этажах нет точек этой шахты: отметьте такую же шахту у лестницы или лифта на соседнем этаже.</p>
              )}
            </div>
          )}
          {sameNameShaft && (
            <Alert tone="info">
              Шахта {KIND_TEXT[kind].shaft} «{sameNameShaft.name}» уже есть, и название совпадает: при применении точка привяжется к ней автоматически.
              Чтобы этого не было, выберите «— без шахты —».
            </Alert>
          )}
        </div>
      )}

      {isExit && (
        <>
          <div className="pn-stack pn-stack--tight">
            <span className="pn-label">Расположение выхода</span>
            <SegmentedControl<ExitZone>
              ariaLabel="Расположение выхода"
              fullWidth
              value={exitZone}
              onChange={setExitZone}
              options={[
                { value: 'outside', label: 'Снаружи периметра' },
                { value: 'inside', label: 'Внутри периметра (во дворе)' },
              ]}
            />
            <p className="pn-muted">Наружные выходы связываются на улице только с наружными, внутренние (во двор) — только с внутренними.</p>
          </div>
          {exitZone !== initialZone && (
            <Alert tone="warning">
              Расположение выхода изменено. После сохранения плана уличные связи этого выхода будут пересчитаны: связи с выходами другого класса удалятся.
            </Alert>
          )}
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
