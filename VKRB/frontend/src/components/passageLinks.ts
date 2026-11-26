import { getPlansTree, getPlansWithTransitions, TreeCampus } from '../api';

/** Точка-переход в том же здании (чужой план), с которой можно связаться по названию. */
export interface PassagePeer {
  nodeId: number;
  name: string;
  planId: number;
  structureName: string;
  floorName: string;
}

/** Сводка по тому, с чем свяжется переход с введённым названием (маршрутизатор сравнивает названия ТОЧНО). */
export type PassageMatch =
  | { kind: 'none' }                                   // название пустое
  | { kind: 'exact'; peer: PassagePeer }               // ровно одна пара — свяжется
  | { kind: 'crowded'; peers: PassagePeer[] }          // у названия уже есть пара: станет третьей точкой группы
  | { kind: 'near'; peer: PassagePeer }                // совпадает без учёта регистра/пробелов, но не точно
  | { kind: 'free' };                                  // пары с таким названием пока нет

/** Нормализация только для ПОДСКАЗКИ «похоже на…»; на связывание она не влияет. */
export function normalizeName(name: string): string {
  return name.replace(/\s+/g, ' ').trim().toLowerCase().replace(/ё/g, 'е');
}

/**
 * Что найдётся по названию среди переходов того же здания (peers уже без узлов текущего плана и без
 * самой редактируемой точки). Точное совпадение имеет приоритет над «похожим».
 */
export function matchPassage(name: string, peers: PassagePeer[]): PassageMatch {
  const typed = name.trim();
  if (!typed) return { kind: 'none' };
  const exact = peers.filter(p => p.name === typed);
  if (exact.length === 1) return { kind: 'exact', peer: exact[0] };
  if (exact.length > 1) return { kind: 'crowded', peers: exact };
  const norm = normalizeName(typed);
  const near = peers.find(p => normalizeName(p.name) === norm);
  if (near) return { kind: 'near', peer: near };
  return { kind: 'free' };
}

/** Названия, которые ждут пары (ровно одна точка с таким названием), по алфавиту; для быстрого выбора. */
export function waitingPeers(peers: PassagePeer[], limit = 8): PassagePeer[] {
  const byName = new Map<string, PassagePeer[]>();
  peers.forEach(p => byName.set(p.name, [...(byName.get(p.name) ?? []), p]));
  return [...byName.values()]
    .filter(list => list.length === 1)
    .map(list => list[0])
    .sort((a, b) => a.name.localeCompare(b.name, 'ru'))
    .slice(0, limit);
}

interface FloorInfo { structureName: string; floorName: string; buildingId: number }

function floorIndex(tree: TreeCampus[]): Map<number, FloorInfo> {
  const result = new Map<number, FloorInfo>();
  tree.forEach(c => c.buildings.forEach(b => b.structures.forEach(s =>
    s.floors.forEach(f => result.set(f.id, { structureName: s.name, floorName: f.name, buildingId: b.id })))));
  return result;
}

/**
 * Переходы с названием в здании этажа floorId: исключая узлы плана currentPlanId (они с редактируемым узлом
 * не свяжутся) и сам узел currentNodeId. Два лёгких запроса; при ошибке вызывающий просто не показывает подсказки.
 */
export async function loadPassagePeers(floorId: number, currentPlanId: number | null, currentNodeId: number | null): Promise<PassagePeer[]> {
  const [tree, plans] = await Promise.all([getPlansTree(), getPlansWithTransitions()]);
  const floors = floorIndex(tree);
  const here = floors.get(floorId);
  if (!here) return [];
  const peers: PassagePeer[] = [];
  plans.forEach(plan => {
    const info = floors.get(plan.floor_id);
    if (!info || info.buildingId !== here.buildingId) return;
    if (currentPlanId != null && plan.plan_id === currentPlanId) return;
    plan.transition_nodes.forEach(n => {
      if (n.node_type !== 'passage' || !n.name || n.id === currentNodeId) return;
      peers.push({ nodeId: n.id, name: n.name, planId: plan.plan_id, structureName: info.structureName, floorName: info.floorName });
    });
  });
  return peers;
}
