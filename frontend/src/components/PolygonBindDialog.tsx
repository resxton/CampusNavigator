import React, { useState, useEffect, useRef } from 'react';
import { useEditorStore } from '../store/editorStore';
import { getObjectTypes, createObjectType, createObject, getObjectNameTaken } from '../api';
import { createGuarded } from './objectNameGuard';

/** Создание помещения с подтверждением, если такое название уже есть в структуре (на любом этаже). */
const createObjectGuarded = (data: Parameters<typeof createObject>[0]) =>
  createGuarded(data, { create: createObject, taken: getObjectNameTaken, confirm: (m) => window.confirm(m) });
import { Alert, Button, Chip, Dialog, NODE_TYPE_LABEL, SegmentedControl, Select, Spinner, TextField, Textarea } from '../ui';
import { nodeTitle } from './panelParts';
import './panels.css';

/**
 * Modal dialog that appears after a polygon is drawn.
 * Lets the user bind the polygon to a DB object and set one or more entry nav-nodes.
 */
export const PolygonBindDialog: React.FC = () => {
  const store = useEditorStore();
  const { pendingPolygon, dbObjects, points, planId, addPolygon, setPendingPolygon, autoBindOnMatch } = store;

  const [mode, setMode] = useState<'existing' | 'new'>('new');
  const [selectedObjectId, setSelectedObjectId] = useState<number | ''>('');
  const [newObjectName, setNewObjectName] = useState('');
  const [description, setDescription] = useState('');
  const [entryNodeIds, setEntryNodeIds] = useState<string[]>([]);
  const [addingNode, setAddingNode] = useState('');
  const [objectFilter, setObjectFilter] = useState('');
  const [selectError, setSelectError] = useState<string | undefined>(undefined);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const autoBindFired = useRef(false);

  const bindablePoints = points.filter(p => p.node_type !== 'corridor' && p.node_type !== 'passage');

  const BINDABLE_TYPES = ['room', 'passage', 'stairs', 'elevator', 'toilet', 'exit'] as const;

  // Pre-fill name and auto-select matching nav-node
  useEffect(() => {
    if (!pendingPolygon) { autoBindFired.current = false; return; }
    setNewObjectName(pendingPolygon.suggestedName);
    setSelectedObjectId('');
    setDescription('');
    setError(null);
    setMode('new');
    setAddingNode('');
    setObjectFilter('');
    setSelectError(undefined);
    const match = points.find(
      p => (BINDABLE_TYPES as readonly string[]).includes(p.node_type) && p.name === pendingPolygon.suggestedName
    );
    setEntryNodeIds(match ? [match.id] : []);
  }, [pendingPolygon]);

  // Auto-bind: skip dialog when flag is on and a matching node exists
  useEffect(() => {
    if (!pendingPolygon || !autoBindOnMatch || !planId || autoBindFired.current) return;
    const match = points.find(
      p => (BINDABLE_TYPES as readonly string[]).includes(p.node_type) && p.name === pendingPolygon.suggestedName
    );
    if (!match) return;

    autoBindFired.current = true;
    const name = pendingPolygon.suggestedName || 'Без названия';
    setLoading(true);
    (async () => {
      try {
        let types = await getObjectTypes();
        let typeId: number;
        if (types.length === 0) {
          const t = await createObjectType({ name: 'Помещение' });
          typeId = t.id;
        } else {
          typeId = types[0].id;
        }
        const obj = await createObjectGuarded({ plan_id: planId, object_type_id: typeId, name, description: null });
        store.setDbObjects([
          ...dbObjects,
          { id: obj.id, name: obj.name, description: obj.description,
            object_type_id: obj.object_type.id, object_type_name: obj.object_type.name,
            polygon_points: pendingPolygon.points, nav_node_ids: [Number(match.id)] },
        ]);
        addPolygon({
          object_id: obj.id,
          points: pendingPolygon.points,
          name: obj.name,
          description: null,
          nav_node_client_ids: [match.id],
        });
        setPendingPolygon(null);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setLoading(false);
      }
    })();
  }, [pendingPolygon, autoBindOnMatch]);

  if (!pendingPolygon) return null;

  const isAutoBind = autoBindOnMatch && loading && !!points.find(
    p => (BINDABLE_TYPES as readonly string[]).includes(p.node_type) && p.name === pendingPolygon.suggestedName
  );

  const handleCancel = () => setPendingPolygon(null);

  const handleConfirm = async () => {
    if (!planId) { setError('Не удалось определить текущий план. Обновите страницу и повторите.'); return; }
    setLoading(true);
    setError(null);

    try {
      let objectId: number;
      let objectName: string;

      if (mode === 'existing') {
        if (!selectedObjectId) { setSelectError('Выберите объект из списка'); setLoading(false); return; }
        const obj = dbObjects.find(o => o.id === selectedObjectId)!;
        objectId   = obj.id;
        objectName = obj.name;
      } else {
        const name = newObjectName.trim() || 'Без названия';
        let types = await getObjectTypes();
        let typeId: number;
        if (types.length === 0) {
          const t = await createObjectType({ name: 'Помещение' });
          typeId = t.id;
        } else {
          typeId = types[0].id;
        }
        const desc = description.trim() || null;
        const obj = await createObjectGuarded({ plan_id: planId, object_type_id: typeId, name, description: desc });
        objectId   = obj.id;
        objectName = obj.name;
        store.setDbObjects([
          ...dbObjects,
          { id: obj.id, name: obj.name, description: obj.description,
            object_type_id: obj.object_type.id, object_type_name: obj.object_type.name,
            polygon_points: pendingPolygon.points, nav_node_ids: entryNodeIds.map(Number) },
        ]);
      }

      addPolygon({
        object_id: objectId,
        points: pendingPolygon.points,
        name: objectName,
        description: description.trim() || null,
        nav_node_client_ids: entryNodeIds,
      });
      setPendingPolygon(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const removeEntry = (id: string) => setEntryNodeIds(prev => prev.filter(x => x !== id));
  const addEntry = (id: string) => {
    if (id && !entryNodeIds.includes(id)) setEntryNodeIds(prev => [...prev, id]);
    setAddingNode('');
  };

  const pointLabel = (id: string) => {
    const pt = points.find(p => p.id === id);
    if (!pt) return 'Удалённая точка';
    return nodeTitle(NODE_TYPE_LABEL[pt.node_type] ?? pt.node_type, pt.name, pt.x, pt.y);
  };

  if (isAutoBind) return (
    <Dialog open onClose={handleCancel} title="Привязка помещения" size="sm"
      footer={error ? <Button onClick={handleCancel}>Закрыть</Button> : undefined}>
      <div className="pn-row" role="status">
        <Spinner label="" />
        <span>Привязываем «{pendingPolygon.suggestedName}»…</span>
      </div>
      {error && <Alert tone="danger" title="Не получилось привязать">{error}</Alert>}
    </Dialog>
  );

  const filteredObjects = dbObjects.filter(o => o.name.toLowerCase().includes(objectFilter.trim().toLowerCase()));
  const availableNodes = bindablePoints.filter(p => !entryNodeIds.includes(p.id));

  return (
    <Dialog
      open
      onClose={handleCancel}
      title="Привязка помещения"
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={handleCancel}>Отмена</Button>
          <Button variant="primary" onClick={handleConfirm} loading={loading}>
            {loading ? 'Сохраняем…' : 'Сохранить'}
          </Button>
        </>
      }
    >
      <p className="pn-lead">Контур нарисован. Укажите, какое помещение он обозначает и откуда в него входят.</p>

      <SegmentedControl
        ariaLabel="Как привязать контур"
        fullWidth
        value={mode}
        onChange={(m) => { setMode(m); setSelectError(undefined); }}
        options={[
          { value: 'new', label: 'Новое помещение' },
          { value: 'existing', label: 'Уже существующее', disabled: dbObjects.length === 0 },
        ]}
      />
      {dbObjects.length === 0 && <p className="pn-muted">Существующих помещений на этом плане пока нет.</p>}

      {mode === 'new' ? (
        <TextField
          label="Название помещения"
          data-autofocus
          value={newObjectName}
          onChange={e => setNewObjectName(e.target.value)}
          placeholder="Например: Аудитория 101"
        />
      ) : (
        <div className="pn-stack pn-stack--tight">
          {dbObjects.length > 8 && (
            <TextField label="Найти помещение" type="search" value={objectFilter}
              onChange={e => setObjectFilter(e.target.value)} placeholder="Начните вводить название" />
          )}
          <Select
            label="Помещение"
            value={selectedObjectId}
            error={selectError}
            onChange={e => {
              const id = Number(e.target.value);
              setSelectedObjectId(id);
              setSelectError(undefined);
              const obj = dbObjects.find(o => o.id === id);
              setDescription(obj?.description ?? '');
            }}
          >
            <option value="">— выберите из списка —</option>
            {filteredObjects.map(o => (
              <option key={o.id} value={o.id}>{o.name}</option>
            ))}
          </Select>
          {objectFilter && filteredObjects.length === 0 && <p className="pn-muted">Ничего не найдено. Измените запрос.</p>}
        </div>
      )}

      <Textarea
        label="Описание (необязательно)"
        value={description}
        onChange={e => setDescription(e.target.value)}
        placeholder="Например: лекционная аудитория на 120 мест"
      />

      <div className="pn-block">
        <h3 className="pn-label">Входы в помещение</h3>
        {entryNodeIds.length === 0 ? (
          <Alert tone="warning" title="Вход не выбран">
            Без входа маршрут до этого помещения построить не получится. Добавьте хотя бы одну точку входа.
          </Alert>
        ) : (
          <div className="pn-chips">
            {entryNodeIds.map(id => (
              <Chip key={id} onRemove={() => removeEntry(id)} removeLabel="Убрать вход">{pointLabel(id)}</Chip>
            ))}
          </div>
        )}
        <Select
          label={entryNodeIds.length === 0 ? 'Добавить вход' : 'Добавить ещё один вход'}
          value={addingNode}
          onChange={e => addEntry(e.target.value)}
          disabled={availableNodes.length === 0}
          hint={availableNodes.length === 0 ? 'Нет подходящих точек. Сначала поставьте на плане точку у двери.' : 'Помещение может иметь несколько входов.'}
        >
          <option value="">— выберите точку —</option>
          {availableNodes.map(p => (
            <option key={p.id} value={p.id}>{nodeTitle(NODE_TYPE_LABEL[p.node_type] ?? p.node_type, p.name, p.x, p.y)}</option>
          ))}
        </Select>
      </div>

      {error && <Alert tone="danger" title="Не удалось сохранить">{error}</Alert>}
    </Dialog>
  );
};
