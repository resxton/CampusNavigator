#!/usr/bin/env node
// Проверка автоматических названий точек (src/utils.ts, suggestNodeName): новое имя не должно совпадать с уже занятым.
// Node (>= 22.18) исполняет .ts сам, вырезая типы: импортируем настоящий utils.ts, без сборки и без TypeScript API
// (в TypeScript 7 JS-API transpileModule нет).
const { suggestNodeName } = await import('../src/utils.ts').catch((e) => {
  console.error(`Не удалось загрузить src/utils.ts (нужен Node >= 22.18): ${e.message}`);
  process.exit(1);
});

let failed = 0;
const eq = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${label}: ${JSON.stringify(got)}${ok ? '' : `, ожидалось ${JSON.stringify(want)}`}`);
};
const pt = (node_type, name) => ({ id: name + Math.random(), x: 0, y: 0, node_type, name });
const names = (type, list) => list.map((n) => pt(type, n));

// без пропусков нумерация прежняя
eq('пустой план → К-1', suggestNodeName('corridor', [], '1 этаж'), 'К-1');
eq('К-1, К-2 → К-3', suggestNodeName('corridor', names('corridor', ['К-1', 'К-2']), '1 этаж'), 'К-3');
eq('лестницы: первая — А', suggestNodeName('stairs', [], '1 этаж'), 'Лест-А');
eq('лестницы: после А — Б', suggestNodeName('stairs', names('stairs', ['Лест-А']), '1 этаж'), 'Лест-Б');
eq('выход: первый — А', suggestNodeName('exit', [], '1 этаж'), 'Выход-А');
// баг: после удаления счёт по количеству отстаёт и предлагал уже занятое имя
eq('К-1, К-3 (К-2 удалили) → не К-3', suggestNodeName('corridor', names('corridor', ['К-1', 'К-3']), '1 этаж'), 'К-4');
eq('К-2, К-3 → К-4', suggestNodeName('corridor', names('corridor', ['К-2', 'К-3']), '1 этаж'), 'К-4');
eq('вручную названа К-2 → К-3', suggestNodeName('corridor', names('corridor', ['К-2']), '1 этаж'), 'К-3');
eq('регистр и пробелы не спасают: " к-2 "', suggestNodeName('corridor', names('corridor', [' к-2 ', 'К-1']), '1 этаж'), 'К-3');
eq('Лифт-1, Лифт-3 → Лифт-4', suggestNodeName('elevator', names('elevator', ['Лифт-1', 'Лифт-3']), '1 этаж'), 'Лифт-4');
eq('Туалет-2 → Туалет-3 не повторяет', suggestNodeName('toilet', names('toilet', ['Туалет-2']), '1 этаж'), 'Туалет-3');
eq('Лест-Б, Лест-В → Лест-Г', suggestNodeName('stairs', names('stairs', ['Лест-Б', 'Лест-В']), '1 этаж'), 'Лест-Г');
eq('Выход-Б → Выход-В', suggestNodeName('exit', names('exit', ['Выход-Б']), '1 этаж'), 'Выход-В');
eq('Проход-2 занят', suggestNodeName('passage', names('passage', ['Проход-2']), '1 этаж'), 'Проход-3');
// имена других типов не мешают
eq('комната «К-1» не занимает имя коридора (конфликт только внутри типа)', suggestNodeName('corridor', [pt('room', 'К-1')], '1 этаж'), 'К-1');
// связанное имя перехода и комнаты не меняется
eq('переход со связанным именем', suggestNodeName('passage', names('passage', ['Север-1']), '1 этаж', 'Север-1'), 'Север-1');
eq('комната без объекта', suggestNodeName('room', [], '1 этаж'), '');

if (failed) { console.error(`\n${failed} проверок не прошли`); process.exit(1); }
console.log('\nВсе проверки названий прошли.');
