import React, { useState, useCallback } from 'react';
import { Breadcrumb, BreadcrumbLevel, TreeCampus, LOCATION_DELETED_EVENT, getPlansWithTransitions, renameBreadcrumb } from '../api';
import { IconChevronRight, IconEdit, IconTrash } from '../ui';
import { DeleteLocationDialog } from './DeleteLocationDialog';
import { PopoverMenu, MenuItem, MenuSeparator, MenuHeading } from './PopoverMenu';
import { sameFloorTarget, structuresConnected } from './structureSwitch';

interface Props {
  breadcrumbs: Breadcrumb[];
  tree: TreeCampus[];
  onChange: (updated: Breadcrumb[]) => void;
}

// Keys used to descend one level into the tree at each breadcrumb depth.
const CHILD_KEYS = ['buildings', 'structures', 'floors'] as const;

// Query-param names for the select-view URL, indexed by breadcrumb depth.
const PARAM_KEYS = ['campus_id', 'building_id', 'structure_id'] as const;

function getSiblings(
  index: number,
  breadcrumbs: Breadcrumb[],
  tree: TreeCampus[],
): Array<{ id: number; name: string; sort_order?: number }> {
  if (!tree.length || !breadcrumbs.length) return [];

  // Walk down the tree following the current breadcrumb path to reach level `index`.
  let current: Array<Record<string, unknown>> = tree as unknown as Array<Record<string, unknown>>;
  for (let i = 0; i < index; i++) {
    const node = current.find(item => item.id === breadcrumbs[i].id);
    if (!node) return [];
    current = (node[CHILD_KEYS[i]] as Array<Record<string, unknown>>) ?? [];
  }

  const isFloorLevel = index === breadcrumbs.length - 1;
  if (isFloorLevel) {
    return [...(current as Array<{ id: number; name: string; sort_order?: number }>)]
      .sort((a, b) => {
        const na = parseInt(a.name.match(/\d+/)?.[0] ?? '0', 10);
        const nb = parseInt(b.name.match(/\d+/)?.[0] ?? '0', 10);
        return nb - na;
      });
  }
  return current as Array<{ id: number; name: string }>;
}

function navigateSibling(index: number, id: number, breadcrumbs: Breadcrumb[]) {
  const isFloorLevel = index === breadcrumbs.length - 1;
  if (isFloorLevel) {
    window.location.href = `?floor_id=${id}`;
    return;
  }
  const p = new URLSearchParams({ view: 'select' });
  // Preserve all ancestor params up to (not including) this level.
  breadcrumbs.slice(0, index).forEach((c, i) => p.set(PARAM_KEYS[i], String(c.id)));
  p.set(PARAM_KEYS[index], String(id));
  window.location.href = `?${p.toString()}`;
}

/**
 * Смена строения: если между строениями есть переход и в новом есть этаж с тем же названием, открываем этот этаж сразу
 * (человек идёт по переходу на тот же этаж), иначе — экран выбора, как раньше.
 */
async function switchStructure(index: number, targetId: number, breadcrumbs: Breadcrumb[], tree: TreeCampus[]) {
  const floorId = sameFloorTarget(tree, breadcrumbs, targetId);
  if (floorId != null) {
    try {
      const plans = await getPlansWithTransitions();
      if (structuresConnected(tree, plans, breadcrumbs[index].id, targetId)) {
        window.location.href = `?floor_id=${floorId}`;
        return;
      }
    } catch { /* переходы не загрузились — обычный выбор строения */ }
  }
  navigateSibling(index, targetId, breadcrumbs);
}

const LEVEL_LABEL: Record<BreadcrumbLevel, string> = {
  campus: 'Кампус',
  building: 'Здание',
  structure: 'Строение',
  floor: 'Этаж',
};

export function Breadcrumbs({ breadcrumbs, tree, onChange }: Props) {
  const [deleting, setDeleting] = useState<Breadcrumb | null>(null);
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [editingValue, setEditingValue] = useState('');

  const startEditing = (index: number) => {
    setEditingIndex(index);
    setEditingValue(breadcrumbs[index].name);
  };

  // Single handler shared by Enter keydown and onBlur — no duplication.
  const commitRename = useCallback(async (index: number, name: string) => {
    setEditingIndex(null);
    const crumb = breadcrumbs[index];
    if (!name || name === crumb.name) return;
    await renameBreadcrumb(crumb.level, crumb.id, name);
    onChange(breadcrumbs.map((c, j) => (j === index ? { ...c, name } : c)));
  }, [breadcrumbs, onChange]);

  if (!breadcrumbs.length) return null;

  return (
    <>
    <nav className="bc" aria-label="Расположение плана">
      <ol className="bc__list">
        {breadcrumbs.map((crumb, i) => {
          const siblings = getSiblings(i, breadcrumbs, tree);
          const isLast = i === breadcrumbs.length - 1;
          const canSwitch = siblings.length > 1;
          const levelLabel = LEVEL_LABEL[crumb.level];

          return (
            <li key={crumb.id} className={isLast ? 'bc__item bc__item--last' : 'bc__item'}>
              {i > 0 && <IconChevronRight size={16} className="bc__sep" aria-hidden="true" />}

              {editingIndex === i ? (
                <input
                  autoFocus
                  className="bc__input"
                  aria-label={`Новое название: ${levelLabel.toLowerCase()}`}
                  value={editingValue}
                  onChange={e => setEditingValue(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter')  commitRename(i, editingValue.trim());
                    if (e.key === 'Escape') setEditingIndex(null);
                  }}
                  onBlur={() => commitRename(i, editingValue.trim())}
                  style={{ width: `${Math.max(editingValue.length + 2, 8)}ch` }}
                />
              ) : (
                <PopoverMenu
                  variant="ghost"
                  triggerClassName={isLast ? 'bc__crumb bc__crumb--last' : 'bc__crumb'}
                  menuLabel={`${levelLabel}: ${crumb.name}`}
                  chevron={isLast}
                  label={<span className="bc__name" title={crumb.name}>{crumb.name}</span>}
                >
                  {canSwitch && (
                    <>
                      <MenuHeading>{`Выбрать: ${levelLabel.toLowerCase()}`}</MenuHeading>
                      {siblings.map(s => (
                        <MenuItem
                          key={s.id}
                          selected={s.id === crumb.id}
                          onSelect={() => {
                            if (s.id === crumb.id) return;
                            if (crumb.level === 'structure') void switchStructure(i, s.id, breadcrumbs, tree);
                            else navigateSibling(i, s.id, breadcrumbs);
                          }}
                        >
                          {s.name}
                        </MenuItem>
                      ))}
                      <MenuSeparator />
                    </>
                  )}
                  <MenuItem icon={<IconEdit size={20} />} onSelect={() => startEditing(i)}>
                    {`Переименовать: ${levelLabel.toLowerCase()}`}
                  </MenuItem>
                  <MenuItem danger icon={<IconTrash size={20} />} onSelect={() => setDeleting(crumb)}>
                    {`Удалить: ${levelLabel.toLowerCase()}`}
                  </MenuItem>
                </PopoverMenu>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
    {deleting && <DeleteLocationDialog key={`${deleting.level}:${deleting.id}`} target={deleting} inEditor
      onClose={() => setDeleting(null)} onDeleted={() => {
        const params = new URLSearchParams({ view: 'select' });
        const index = breadcrumbs.findIndex(c => c.level === deleting.level);
        breadcrumbs.slice(0, index).forEach((c, i) => params.set(PARAM_KEYS[i], String(c.id)));
        window.dispatchEvent(new Event(LOCATION_DELETED_EVENT));
        window.location.href = `?${params}`;
      }} />}
    </>
  );
}
