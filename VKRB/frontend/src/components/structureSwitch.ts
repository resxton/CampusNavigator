import type { Breadcrumb, PlanWithTransitions, TreeCampus } from '../api';

/** Нормализация названия этажа для сравнения: регистр и пробелы по краям не важны. */
const key = (s: string) => s.trim().toLowerCase();

interface FoundStructure { id: number; floors: { id: number; name: string }[] }

function structuresOf(tree: TreeCampus[]): FoundStructure[] {
  return tree.flatMap(c => c.buildings.flatMap(b => b.structures.map(s => ({ id: s.id, floors: s.floors }))));
}

/**
 * Этаж целевого строения с тем же названием, что у текущего этажа (последняя крошка), или null:
 * нет этажа с таким названием, у крошек нет этажа или строение не найдено в дереве.
 */
export function sameFloorTarget(tree: TreeCampus[], breadcrumbs: Breadcrumb[], targetStructureId: number): number | null {
  const current = breadcrumbs[breadcrumbs.length - 1];
  if (!current || current.level !== 'floor') return null;
  const target = structuresOf(tree).find(s => s.id === targetStructureId);
  const match = target?.floors.filter(f => key(f.name) === key(current.name)) ?? [];
  return match.length === 1 ? match[0].id : null;   // два этажа с одним названием — неоднозначно, не угадываем
}

/**
 * Есть ли переход между строениями: в обоих есть точка-переход с одним и тем же названием (как маршрутизатор:
 * переходы одного здания соединяются по ТОЧНОМУ совпадению названия на разных планах).
 */
export function structuresConnected(
  tree: TreeCampus[], plans: PlanWithTransitions[], structureA: number, structureB: number,
): boolean {
  const structureOfFloor = new Map<number, number>();
  structuresOf(tree).forEach(s => s.floors.forEach(f => structureOfFloor.set(f.id, s.id)));
  const names = new Map<number, Set<string>>();
  for (const plan of plans) {
    const sid = structureOfFloor.get(plan.floor_id);
    if (sid == null) continue;
    for (const node of plan.transition_nodes) {
      if (node.node_type !== 'passage' || !node.name) continue;
      (names.get(sid) ?? names.set(sid, new Set()).get(sid)!).add(node.name);
    }
  }
  const a = names.get(structureA), b = names.get(structureB);
  return !!a && !!b && [...a].some(n => b.has(n));
}
