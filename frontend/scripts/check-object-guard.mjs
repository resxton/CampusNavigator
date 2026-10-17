#!/usr/bin/env node
// Подтверждение при создании помещения с уже занятым названием (src/components/objectNameGuard.ts). Node (>= 22.18).
const { createGuarded, NameDeclinedError, duplicateQuestion } = await import('../src/components/objectNameGuard.ts').catch((e) => {
  console.error(`Не удалось загрузить objectNameGuard.ts (нужен Node >= 22.18): ${e.message}`);
  process.exit(1);
});

let failed = 0;
const check = (label, ok, extra = '') => { if (!ok) failed++; console.log(`${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : ` ${extra}`}`); };

const info = { code: 'object_name_taken', message: '', existing: [{ id: 349, floor_name: '1 этаж', structure_name: 'УЛК' }, { id: 351, floor_name: '1 этаж', structure_name: 'УЛК' }] };
const takenOf = (e) => (e && e.taken ? info : null);
const data = { plan_id: 16, name: ' 235л ' };
const makeIo = (answer, createImpl) => {
  const calls = []; const asked = [];
  return { calls, asked, io: {
    create: async (d) => { calls.push(d); return createImpl(d); },
    taken: takenOf,
    confirm: (m) => { asked.push(m); return answer; },
  } };
};
const freeThenTaken = (d) => { if (d.allow_duplicate) return { id: 1 }; throw { taken: true }; };

{ const t = makeIo(true, async () => ({ id: 7 })); const r = await createGuarded(data, t.io);
  check('название свободно: создаётся сразу, без вопросов', r.id === 7 && t.asked.length === 0 && t.calls.length === 1); }
{ const t = makeIo(true, freeThenTaken); const r = await createGuarded(data, t.io);
  check('занято и пользователь подтвердил: второй вызов с allow_duplicate', r.id === 1 && t.calls.length === 2 && t.calls[1].allow_duplicate === true && t.calls[0].allow_duplicate === undefined); }
{ const t = makeIo(false, freeThenTaken); let err; try { await createGuarded(data, t.io); } catch (e) { err = e; }
  check('занято и отказ: NameDeclinedError, второго вызова нет', err instanceof NameDeclinedError && t.calls.length === 1); }
{ const t = makeIo(true, () => { throw new Error('500 Internal'); }); let err; try { await createGuarded(data, t.io); } catch (e) { err = e; }
  check('другая ошибка пробрасывается и вопроса нет', err && err.message === '500 Internal' && t.asked.length === 0); }
{ const q = duplicateQuestion(' 235л ', info);
  check('вопрос называет название и этажи без повторов', q.includes('«235л»') && q.includes('(1 этаж)') && !q.includes('1 этаж, 1 этаж'), q); }

if (failed) { console.error(`\n${failed} проверок не прошли`); process.exit(1); }
console.log('\nВсе проверки защиты от дублей названий прошли.');
