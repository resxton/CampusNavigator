import type { NodeType, Point } from './types';

const LETTERS = ['А', 'Б', 'В', 'Г', 'Д', 'Е', 'Ж', 'З'];

/**
 * Suggests a default name for a newly placed nav-node based on its type and context.
 * The result is shown as defaultValue in the name prompt so the user can correct it.
 *
 * Important for stairs/elevators: the letter suffix (А, Б, …) must match across floors
 * so the routing algorithm can connect them by name.
 */
export function suggestNodeName(
  node_type: NodeType,
  existingNodes: Point[],
  floorName: string,
  linkedObjectName?: string,
): string {
  const sameType = existingNodes.filter(n => n.node_type === node_type);
  // Занятые имена того же типа (как в проверке плана: без учёта регистра и пробелов по краям).
  const taken = new Set(sameType.map(n => nameKey(n.name)));
  const n = sameType.length;

  switch (node_type) {
    case 'room':
      // Name comes from the linked object; empty until polygon is bound
      return linkedObjectName ?? '';
    case 'corridor':
      return firstFree(n + 1, i => `К-${i}`, taken);
    case 'stairs':
      return firstFree(n, i => `Лест-${LETTERS[i] ?? i + 1}`, taken);
    case 'elevator':
      return firstFree(n + 1, i => `Лифт-${i}`, taken);
    case 'toilet':
      return firstFree(n + 1, i => `Туалет-${i}`, taken);
    case 'passage':
      return linkedObjectName ?? firstFree(n + 1, i => `Проход-${i}`, taken);
    case 'exit':
      return firstFree(n, i => `Выход-${LETTERS[i] ?? i + 1}`, taken);
  }
}

export const nameKey = (name?: string | null): string => (name ?? '').trim().toLowerCase();

/**
 * Первое свободное имя, начиная с «следующего по счёту». Счёт по количеству точек отстаёт от нумерации, как только
 * точку удалили или назвали вручную (было К-1, К-3 → «по счёту» К-3 уже занято), поэтому занятые имена пропускаем.
 */
function firstFree(start: number, make: (i: number) => string, taken: Set<string>): string {
  for (let i = start; ; i++) {
    const candidate = make(i);
    if (!taken.has(nameKey(candidate))) return candidate;
  }
}
