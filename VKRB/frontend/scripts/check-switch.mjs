#!/usr/bin/env node
// Проверка выбора этажа при смене строения в крошках (src/components/structureSwitch.ts), на настоящем модуле:
// Node (>= 22.18) сам исполняет .ts.
const { sameFloorTarget, structuresConnected } = await import('../src/components/structureSwitch.ts').catch((e) => {
  console.error(`Не удалось загрузить structureSwitch.ts (нужен Node >= 22.18): ${e.message}`);
  process.exit(1);
});

let failed = 0;
const eq = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${label}: ${JSON.stringify(got)}${ok ? '' : `, ожидалось ${JSON.stringify(want)}`}`);
};

const floor = (id, name) => ({ id, name });
const tree = [{ id: 1, name: 'К', buildings: [{ id: 1, name: 'ГУК', structures: [
  { id: 3, name: 'Север', floors: [floor(14, '1 этаж'), floor(15, '3 этаж'), floor(16, '5 этаж')] },
  { id: 4, name: 'Вышка', floors: [floor(21, '1 этаж'), floor(22, '4 этаж'), floor(23, ' 5 ЭТАЖ ')] },
  { id: 6, name: 'Дубли', floors: [floor(61, '1 этаж'), floor(62, '1 этаж')] },
] }] }];
const crumbs = (floorName) => [
  { id: 1, name: 'К', level: 'campus' }, { id: 1, name: 'ГУК', level: 'building' },
  { id: 3, name: 'Север', level: 'structure' }, { id: 14, name: floorName, level: 'floor' },
];
const pass = (planId, floorId, ...names) => ({ plan_id: planId, floor_id: floorId, floor_name: '', transition_nodes: names.map((name, i) => ({ id: planId * 10 + i, x: 0, y: 0, name, node_type: 'passage' })) });

eq('есть такой же этаж → его id', sameFloorTarget(tree, crumbs('1 этаж'), 4), 21);
eq('регистр и пробелы не мешают', sameFloorTarget(tree, crumbs('5 этаж'), 4), 23);
eq('такого этажа нет → null', sameFloorTarget(tree, crumbs('3 этаж'), 4), null);
eq('два этажа с этим названием → null (не угадываем)', sameFloorTarget(tree, crumbs('1 этаж'), 6), null);
eq('нет крошки-этажа → null', sameFloorTarget(tree, crumbs('1 этаж').slice(0, 3), 4), null);
eq('строения нет в дереве → null', sameFloorTarget(tree, crumbs('1 этаж'), 99), null);

const plans = [pass(14, 14, 'Север-вышка-1'), pass(21, 21, 'Север-вышка-1'), pass(16, 16, 'Другое'), pass(22, 22)];
eq('общий переход (точное имя) → связаны', structuresConnected(tree, plans, 3, 4), true);
eq('симметрично', structuresConnected(tree, plans, 4, 3), true);
eq('имена отличаются регистром → не связаны (как у маршрутизатора)',
  structuresConnected(tree, [pass(14, 14, 'Север-вышка-1'), pass(21, 21, 'север-вышка-1')], 3, 4), false);
eq('переход только в одном строении → не связаны', structuresConnected(tree, [pass(14, 14, 'А')], 3, 4), false);
eq('не-переходы не считаются',
  structuresConnected(tree, [{ plan_id: 14, floor_id: 14, floor_name: '', transition_nodes: [{ id: 1, x: 0, y: 0, name: 'Л1', node_type: 'stairs' }] },
    { plan_id: 21, floor_id: 21, floor_name: '', transition_nodes: [{ id: 2, x: 0, y: 0, name: 'Л1', node_type: 'stairs' }] }], 3, 4), false);
eq('нет данных о переходах → не связаны', structuresConnected(tree, [], 3, 4), false);

if (failed) { console.error(`\n${failed} проверок не прошли`); process.exit(1); }
console.log('\nВсе проверки смены строения прошли.');
