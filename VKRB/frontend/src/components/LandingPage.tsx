import React, { useEffect, useState } from 'react';
import { Breadcrumb, BreadcrumbLevel, getPlansTree, createCampus, createBuilding, createStructure, createFloor } from '../api';
import { DeleteLocationDialog } from './DeleteLocationDialog';
import { RenameLocationDialog } from './RenameLocationDialog';
import { PopoverMenu, MenuItem } from './PopoverMenu';
import {
  Alert, Badge, Button, EmptyState, IconBack, IconChevronRight, IconLayers, IconPlus, IconRoute,
  List, ListRow, NumberField, Skeleton, TextField, IconTrash, IconEdit,
} from '../ui';
import { describeCreateError, describeLoadError } from './entryErrors';
import './entry.css';

interface Floor     { id: number; name: string; sort_order: number; plan: { id: number } | null; }
interface Structure { id: number; name: string; floors: Floor[]; }
interface Building  { id: number; name: string; structures: Structure[]; }
interface Campus    { id: number; name: string; buildings: Building[]; }

const _p = new URLSearchParams(window.location.search);
const PRESELECT_CAMPUS    = Number(_p.get('campus_id'))    || null;
const PRESELECT_BUILDING  = Number(_p.get('building_id'))  || null;
const PRESELECT_STRUCTURE = Number(_p.get('structure_id')) || null;
const PRESELECT_FLOOR     = Number(_p.get('floor_id'))     || null;

// ── inline "add" form ────────────────────────────────────────────────
function AddRow({
  title,
  label,
  placeholder,
  existing,
  onAdd,
  withLevel,
}: {
  title: string;
  label: string;
  placeholder: string;
  existing: string[];
  onAdd: (name: string, level?: number | null) => Promise<void>;
  /** Показать необязательное поле «Уровень» (для этажей). */
  withLevel?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [level, setLevel] = useState('');
  const [busy, setBusy] = useState(false);
  const [err,  setErr]  = useState('');

  const close = () => { setOpen(false); setName(''); setLevel(''); setErr(''); };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const trimmed = name.trim();
    if (!trimmed) { setErr('Введите название.'); return; }
    if (existing.some(n => n.trim().toLowerCase() === trimmed.toLowerCase())) {
      setErr('Такое название уже есть в списке. Укажите другое.');
      return;
    }
    const levelText = level.trim().replace(',', '.');
    const levelNum = levelText === '' ? null : Number(levelText);
    if (withLevel && levelNum !== null && !Number.isFinite(levelNum)) {
      setErr('Уровень — число, например 2 или 2.1. Или оставьте поле пустым.');
      return;
    }
    setBusy(true); setErr('');
    try {
      await onAdd(trimmed, withLevel ? levelNum : undefined);
      close();
    } catch (e2) {
      setErr(describeCreateError(e2));
    } finally {
      setBusy(false);
    }
  };

  if (!open) {
    return (
      <Button className="entry-addbtn" variant="ghost" fullWidth iconLeft={<IconPlus size={18} />} onClick={() => setOpen(true)}>
        {title}
      </Button>
    );
  }

  return (
    <form className="entry-add" onSubmit={submit} onKeyDown={e => { if (e.key === 'Escape') close(); }} noValidate>
      <TextField
        label={label}
        placeholder={placeholder}
        value={name}
        autoFocus
        error={err || undefined}
        onChange={e => { setName(e.target.value); if (err) setErr(''); }}
      />
      {withLevel && (
        <NumberField
          label="Уровень (необязательно)"
          step={0.1}
          placeholder="из названия"
          value={level}
          hint="1, 2, 2.1 — антресоль между 2 и 3, −1 — подвал. Пусто — уровень определяется из названия."
          onChange={e => { setLevel(e.target.value); if (err) setErr(''); }}
        />
      )}
      <div className="entry-add__actions">
        <Button type="submit" variant="primary" loading={busy}>Создать</Button>
        <Button variant="ghost" onClick={close} disabled={busy}>Отмена</Button>
      </div>
    </form>
  );
}

// ── one level column ─────────────────────────────────────────────────
interface Item { id: number; name: string; badge?: string; }

function LevelColumn({
  title, state, hint, items, selectedId, onSelect, emptyTitle, emptyDesc, add, deleteLevel, onDelete, onRename,
}: {
  title: string;
  deleteLevel: BreadcrumbLevel;
  onDelete: (target: Breadcrumb) => void;
  onRename: (target: Breadcrumb, siblings: string[]) => void;
  state: 'active' | 'inactive';
  hint?: string;
  items: Item[];
  selectedId: number | '';
  onSelect: (id: number) => void;
  emptyTitle: string;
  emptyDesc: string;
  add?: React.ReactNode;
}) {
  return (
    <section className={`entry-col is-${state}`} aria-labelledby={`entry-col-${title}`}>
      <h2 className="entry-col__title" id={`entry-col-${title}`}>
        {title}
        {!hint && items.length > 0 && <span className="entry-col__count">{items.length}</span>}
      </h2>
      {hint ? (
        <p className="entry-col__hint">{hint}</p>
      ) : (
        <>
          {items.length === 0 ? (
            <EmptyState icon={<IconLayers size={24} />} title={emptyTitle} description={emptyDesc} />
          ) : (
            <List>
              {items.map(it => (
                <div className="entry-choice" key={it.id}>
                  <ListRow
                    title={it.name}
                    meta={it.badge && <Badge tone="warning">{it.badge}</Badge>}
                    selected={it.id === selectedId}
                    chevron={title !== 'Этаж'}
                    onClick={() => onSelect(it.id)}
                  />
                  <PopoverMenu label="Ещё" menuLabel={`Действия: ${it.name}`} variant="ghost" chevron={false} align="end">
                    <MenuItem icon={<IconEdit size={18} />} onSelect={() => onRename(
                      { id: it.id, name: it.name, level: deleteLevel }, items.filter(other => other.id !== it.id).map(other => other.name),
                    )}>Переименовать</MenuItem>
                    <MenuItem danger icon={<IconTrash size={18} />} onSelect={() => onDelete({ id: it.id, name: it.name, level: deleteLevel })}>
                      Удалить
                    </MenuItem>
                  </PopoverMenu>
                </div>
              ))}
            </List>
          )}
          {add}
        </>
      )}
    </section>
  );
}

// ── main component ───────────────────────────────────────────────────
export const LandingPage: React.FC = () => {
  const [tree,    setTree]    = useState<Campus[]>([]);
  const [loading, setLoading] = useState(true);
  const [renaming, setRenaming] = useState<{ target: Breadcrumb; siblings: string[] } | null>(null);
  const [deleting, setDeleting] = useState<Breadcrumb | null>(null);
  const [status, setStatus] = useState('');
  const [error,   setError]   = useState<string | null>(null);

  const [campusId,    setCampusId]    = useState<number | ''>('');
  const [buildingId,  setBuildingId]  = useState<number | ''>('');
  const [structureId, setStructureId] = useState<number | ''>('');
  const [floorId,     setFloorId]     = useState<number | ''>('');

  const loadTree = (preselect?: number | null, initial = false) => {
    setError(null);
    return getPlansTree()
      .then(data => {
        const typed = data as unknown as Campus[];
        setTree(typed);
        setLoading(false);
        const fid = preselect ?? (initial ? PRESELECT_FLOOR : null);

        // Preselect by floor_id (highest priority)
        if (fid) {
          for (const campus of typed) {
            for (const building of campus.buildings) {
              for (const structure of building.structures) {
                for (const floor of structure.floors) {
                  if (floor.id === fid) {
                    setCampusId(campus.id);
                    setBuildingId(building.id);
                    setStructureId(structure.id);
                    setFloorId(floor.id);
                    return;
                  }
                }
              }
            }
          }
        }

        // Preselect by structure_id
        if (initial && PRESELECT_STRUCTURE) {
          for (const campus of typed) {
            for (const building of campus.buildings) {
              for (const structure of building.structures) {
                if (structure.id === PRESELECT_STRUCTURE) {
                  setCampusId(campus.id);
                  setBuildingId(building.id);
                  setStructureId(structure.id);
                  return;
                }
              }
            }
          }
        }

        // Preselect by building_id
        if (initial && PRESELECT_BUILDING) {
          for (const campus of typed) {
            for (const building of campus.buildings) {
              if (building.id === PRESELECT_BUILDING) {
                setCampusId(campus.id);
                setBuildingId(building.id);
                return;
              }
            }
          }
        }

        // Preselect by campus_id
        if (initial && PRESELECT_CAMPUS) {
          const campus = typed.find(c => c.id === PRESELECT_CAMPUS);
          if (campus) setCampusId(campus.id);
        }
      })
      .catch(e => { setError(describeLoadError(e)); setLoading(false); });
  };

  useEffect(() => { loadTree(undefined, true); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const campus    = tree.find(c => c.id === campusId);
  const building  = campus?.buildings.find(b => b.id === buildingId);
  const structure = building?.structures.find(s => s.id === structureId);
  const floor     = structure?.floors.find(f => f.id === floorId);

  const handleCampus    = (id: number | '') => { setCampusId(id); setBuildingId(''); setStructureId(''); setFloorId(''); };
  const handleBuilding  = (id: number | '') => { setBuildingId(id); setStructureId(''); setFloorId(''); };
  const handleStructure = (id: number | '') => { setStructureId(id); setFloorId(''); };


  const requestRename = (target: Breadcrumb, siblings: string[]) => setRenaming({ target, siblings });
  const locationRenamed = (name: string) => {
    if (!renaming) return;
    const target = renaming.target;
    const renamed = <T extends { id: number; name: string }>(item: T, level: BreadcrumbLevel): T =>
      target.level === level && target.id === item.id ? { ...item, name } : item;
    setTree(current => current.map(c => ({ ...renamed(c, 'campus'),
      buildings: c.buildings.map(b => ({ ...renamed(b, 'building'),
        structures: b.structures.map(st => ({ ...renamed(st, 'structure'),
          floors: st.floors.map(f => renamed(f, 'floor')),
        })),
      })),
    })));
    setRenaming(null);
    setStatus(`Название изменено на «${name}».`);
  };

  const locationDeleted = () => {
    if (!deleting) return;
    const removed = deleting;
    const updated = tree.filter(c => !(removed.level === 'campus' && c.id === removed.id)).map(c => ({ ...c,
      buildings: c.buildings.filter(b => !(removed.level === 'building' && b.id === removed.id)).map(b => ({ ...b,
        structures: b.structures.filter(st => !(removed.level === 'structure' && st.id === removed.id)).map(st => ({ ...st,
          floors: st.floors.filter(f => !(removed.level === 'floor' && f.id === removed.id)),
        })),
      })),
    }));
    const nextCampus = updated.find(c => c.id === campusId);
    const nextBuilding = nextCampus?.buildings.find(b => b.id === buildingId);
    const nextStructure = nextBuilding?.structures.find(st => st.id === structureId);
    const nextFloor = nextStructure?.floors.find(f => f.id === floorId);
    setTree(updated);
    setCampusId(nextCampus?.id ?? '');
    setBuildingId(nextBuilding?.id ?? '');
    setStructureId(nextStructure?.id ?? '');
    setFloorId(nextFloor?.id ?? '');
    const params = new URLSearchParams({ view: 'select' });
    if (nextCampus) params.set('campus_id', String(nextCampus.id));
    if (nextBuilding) params.set('building_id', String(nextBuilding.id));
    if (nextStructure) params.set('structure_id', String(nextStructure.id));
    if (nextFloor) params.set('floor_id', String(nextFloor.id));
    window.history.replaceState(null, '', `?${params}`);
    setDeleting(null);
    setStatus(`«${removed.name}» удалён.`);
  };

  const level = campusId === '' ? 0 : buildingId === '' ? 1 : structureId === '' ? 2 : 3;
  const goLevel = (l: number) => {
    if (l <= 0) handleCampus('');
    else if (l === 1) handleBuilding('');
    else if (l === 2) handleStructure('');
    else setFloorId('');
  };
  const steps = [
    { name: 'Кампус', value: campus?.name },
    { name: 'Здание', value: building?.name },
    { name: 'Строение', value: structure?.name },
    { name: 'Этаж', value: floor?.name },
  ];
  const sortedFloors = (structure?.floors ?? []).slice().sort((a, b) => {
    const na = parseInt(a.name.match(/\d+/)?.[0] ?? '0', 10);
    const nb = parseInt(b.name.match(/\d+/)?.[0] ?? '0', 10);
    return nb - na;
  });
  const st = (l: number): 'active' | 'inactive' => (l === level ? 'active' : 'inactive');
  const hintFor = (l: number, prev: string) => (level < l ? `Сначала выберите ${prev}.` : undefined);

  return (
    <main className="entry-page">
      <div className="entry-wrap">
        <header className="entry-head">
          <h1>Редактор планов этажей</h1>
          <p>Выберите этаж, который хотите редактировать.</p>
        </header>

        {status && <Alert tone="success" onClose={() => setStatus('')}>{status}</Alert>}
        {loading && (
          <div className="entry-loading entry-board" role="status" aria-label="Загрузка структуры…">
            {[0, 1, 2, 3].map(i => (
              <div key={i} className="entry-loading__col">
                <Skeleton height={16} width="40%" />
                <Skeleton height={36} radius={8} />
                <Skeleton height={36} radius={8} />
                <Skeleton height={36} radius={8} />
              </div>
            ))}
          </div>
        )}

        {error && (
          <Alert
            tone="danger"
            title="Не удалось загрузить список"
            actions={<Button variant="secondary" onClick={() => { setLoading(true); loadTree(undefined, true); }}>Повторить</Button>}
          >
            {error}
          </Alert>
        )}

        {!loading && !error && (
          <>
            <nav aria-label="Шаги выбора">
              <ol className="entry-steps">
                {steps.map((s, i) => {
                  const done = i < level;
                  const current = i === level;
                  return (
                    <li key={s.name} className="entry-step-item">
                      {done ? (
                        <button type="button" className="entry-step entry-step--done" onClick={() => goLevel(i)}
                          aria-label={`${s.name}: ${s.value}. Изменить`}>
                          {s.value}
                        </button>
                      ) : (
                        <span className={`entry-step${current ? ' entry-step--current' : ''}`} aria-current={current ? 'step' : undefined}>
                          {s.name}
                        </span>
                      )}
                      {i < steps.length - 1 && <span className="entry-step__sep" aria-hidden="true"><IconChevronRight size={16} /></span>}
                    </li>
                  );
                })}
              </ol>
            </nav>

            {level > 0 && (
              <Button className="entry-back" variant="ghost" iconLeft={<IconBack size={18} />} onClick={() => goLevel(level - 1)}>
                Назад
              </Button>
            )}

            <div className="entry-board">
            <div className="entry-cols">
              <LevelColumn
                title="Кампус"
                deleteLevel="campus"
                onDelete={setDeleting}
                onRename={requestRename}
                state={st(0)}
                items={tree}
                selectedId={campusId}
                onSelect={handleCampus}
                emptyTitle="Кампусов пока нет"
                emptyDesc="Создайте первый кампус, чтобы начать."
                add={
                  <AddRow
                    title="Создать кампус"
                    label="Название кампуса"
                    placeholder="Например, Главный кампус"
                    existing={tree.map(c => c.name)}
                    onAdd={async name => {
                      const created = await createCampus(name);
                      await loadTree();
                      setCampusId(created.id); setBuildingId(''); setStructureId(''); setFloorId('');
                    }}
                  />
                }
              />
              <LevelColumn
                title="Здание"
                deleteLevel="building"
                onDelete={setDeleting}
                onRename={requestRename}
                state={st(1)}
                hint={hintFor(1, 'кампус')}
                items={campus?.buildings ?? []}
                selectedId={buildingId}
                onSelect={handleBuilding}
                emptyTitle="Зданий пока нет"
                emptyDesc="Создайте здание в выбранном кампусе."
                add={campus && (
                  <AddRow
                    title="Создать здание"
                    label="Название здания"
                    placeholder="Например, Корпус А"
                    existing={campus.buildings.map(b => b.name)}
                    onAdd={async name => {
                      const created = await createBuilding(campus.id, name);
                      await loadTree();
                      setBuildingId(created.id); setStructureId(''); setFloorId('');
                    }}
                  />
                )}
              />
              <LevelColumn
                title="Строение"
                deleteLevel="structure"
                onDelete={setDeleting}
                onRename={requestRename}
                state={st(2)}
                hint={hintFor(2, 'здание')}
                items={building?.structures ?? []}
                selectedId={structureId}
                onSelect={handleStructure}
                emptyTitle="Строений пока нет"
                emptyDesc="Создайте секцию или строение в выбранном здании."
                add={building && (
                  <AddRow
                    title="Создать строение"
                    label="Название секции или строения"
                    placeholder="Например, Секция 1"
                    existing={building.structures.map(s => s.name)}
                    onAdd={async name => {
                      const created = await createStructure(building.id, name);
                      await loadTree();
                      setStructureId(created.id); setFloorId('');
                    }}
                  />
                )}
              />
              <LevelColumn
                title="Этаж"
                deleteLevel="floor"
                onDelete={setDeleting}
                onRename={requestRename}
                state={st(3)}
                hint={hintFor(3, 'строение')}
                items={sortedFloors.map(f => ({ id: f.id, name: f.name, badge: f.plan ? undefined : 'Нет плана' }))}
                selectedId={floorId}
                onSelect={setFloorId}
                emptyTitle="Этажей пока нет"
                emptyDesc="Создайте первый этаж в выбранном строении."
                add={structure && (
                  <AddRow
                    title="Создать этаж"
                    label="Название этажа"
                    placeholder="Например, 1 этаж"
                    existing={structure.floors.map(f => f.name)}
                    withLevel
                    onAdd={async (name, level) => {
                      const nextOrder = Math.max(0, ...((structure.floors.map(f => f.sort_order)))) + 1;
                      const created = await createFloor(structure.id, name, nextOrder, level);
                      await loadTree(created.id);
                    }}
                  />
                )}
              />
            </div>
            </div>

            <div className="entry-open">
              <p className="entry-open__text">
                {floor ? <>Выбран этаж: <strong>{floor.name}</strong></> : 'Выберите этаж, чтобы открыть редактор.'}
              </p>
              <Button
                variant="primary"
                iconLeft={<IconRoute size={18} />}
                disabled={!floorId}
                onClick={() => { if (floorId) window.location.href = `?floor_id=${floorId}`; }}
              >
                {floor ? `Открыть «${floor.name}»` : 'Открыть редактор'}
              </Button>
            </div>
          </>
        )}
      </div>
      {renaming && <RenameLocationDialog key={`${renaming.target.level}:${renaming.target.id}`} target={renaming.target}
        siblings={renaming.siblings} onClose={() => setRenaming(null)} onRenamed={locationRenamed} />}
      {deleting && <DeleteLocationDialog key={`${deleting.level}:${deleting.id}`} target={deleting}
        onClose={() => setDeleting(null)} onDeleted={locationDeleted} />}
    </main>
  );
};
