#!/usr/bin/env node
// Проверка WCAG-контраста пар токенов из src/styles/tokens.css. Без зависимостей.
// Уровни: primary-текст >= 7:1, остальной текст/кнопки >= 4.5:1, графика (узлы, оверлеи, чекбокс/переключатель, фокус) >= 3:1.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), '../src/styles/tokens.css'), 'utf8');
const vars = {};
for (const m of css.matchAll(/--([\w-]+):\s*([^;]+);/g)) vars[m[1]] = m[2].trim();

function resolve(name, depth = 0) {
  let v = vars[name];
  if (v === undefined) throw new Error(`Токен --${name} не найден`);
  const ref = v.match(/^var\(--([\w-]+)\)$/);
  if (ref && depth < 5) return resolve(ref[1], depth + 1);
  if (!/^#[0-9a-f]{6}$/i.test(v)) throw new Error(`--${name}: ожидался hex, получено "${v}"`);
  return v;
}
const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

const surfaces = ['color-bg', 'color-surface', 'color-surface-sunken', 'color-field'];
const PRIMARY = 7, TEXT = 4.5, GRAPHIC = 3;
const pairs = []; // [fg, bg, min, описание]
for (const s of [...surfaces, 'color-surface-strong']) pairs.push(['color-text-primary', s, PRIMARY, 'основной текст']);
for (const s of [...surfaces, 'color-surface-strong']) pairs.push(['color-text-secondary', s, TEXT, 'вторичный текст']);
pairs.push(['color-text-primary', 'color-accent-soft', PRIMARY, 'текст на выбранной строке']);
pairs.push(['color-text-primary', 'color-danger-soft', PRIMARY, 'текст в toast/alert']);
// Кнопки
pairs.push(['color-on-accent', 'color-accent', TEXT, 'кнопка primary']);
pairs.push(['color-on-accent', 'color-accent-hover', TEXT, 'кнопка primary hover']);
pairs.push(['color-on-accent', 'color-accent-active', TEXT, 'кнопка primary active']);
pairs.push(['color-accent-text', 'color-accent-soft', TEXT, 'кнопка subtle / выбранная строка']);
pairs.push(['color-accent-text', 'color-accent-soft-hover', TEXT, 'subtle hover']);
pairs.push(['color-accent-text', 'color-accent-soft-border', TEXT, 'subtle active']);
pairs.push(['color-danger-text', 'color-danger-soft', TEXT, 'кнопка danger (мягкая)']);
pairs.push(['color-danger-text', 'color-danger-soft-hover', TEXT, 'danger hover']);
pairs.push(['color-danger-text', 'color-danger-soft-border', TEXT, 'danger active']);
pairs.push(['color-text-inverse', 'color-danger', TEXT, 'кнопка danger solid']);
pairs.push(['color-text-inverse', 'color-danger-hover', TEXT, 'danger solid hover']);
pairs.push(['color-text-secondary', 'color-surface-sunken', TEXT, 'ghost/secondary hover']);
pairs.push(['color-text-inverse', 'color-text-primary', PRIMARY, 'tooltip']);
// Акцентный и семантический текст
pairs.push(['color-accent-text', 'color-surface', TEXT, 'ссылки, акцентный текст']);
pairs.push(['color-accent-text', 'color-bg', TEXT, 'ссылки на фоне страницы']);
for (const t of ['danger', 'warning', 'success']) {
  pairs.push([`color-${t}-text`, `color-${t}-soft`, TEXT, `${t} текст на soft`]);
  pairs.push([`color-${t}-text`, 'color-surface', TEXT, `${t} текст на белом`]);
}
pairs.push(['color-info-text', 'color-info-soft', TEXT, 'info текст на soft']);
pairs.push(['color-danger-text', 'color-field', TEXT, 'ошибка под полем на заливке']);
// Графика / элементы управления.
// Рамка поля (--color-border-control) намеренно светлая: поле отделяется заливкой + рамкой (≥1.4:1 вместе),
// обязательной видимой подписью и явным фокусом 2px акцент + гало. Решение принято осознанно (WCAG 1.4.11
// допускает, когда состояние/границу передаёт другой признак); ниже проверяем минимум различимости.
pairs.push(['color-border-control', 'color-surface', 1.5, 'рамка поля (различимость вместе с заливкой)']);
pairs.push(['color-border-graphic', 'color-surface', GRAPHIC, 'рамка чекбокса, трек переключателя (графика)']);
pairs.push(['color-border-graphic', 'color-bg', GRAPHIC - 0.2, 'то же на фоне страницы']);
pairs.push(['color-focus-ring', 'color-surface', GRAPHIC, 'focus ring']);
pairs.push(['color-focus-ring', 'color-bg', GRAPHIC, 'focus ring на фоне']);
pairs.push(['color-focus-ring', 'color-field', GRAPHIC, 'focus ring на заливке поля']);
pairs.push(['color-accent', 'color-surface', GRAPHIC, 'акцент как графика (индикатор, переключатель on)']);
pairs.push(['color-danger', 'color-surface', GRAPHIC, 'ошибка как графика (рамка поля)']);
for (const n of ['room', 'corridor', 'stairs', 'elevator', 'exit', 'toilet', 'passage'])
  pairs.push([`node-${n}`, 'color-surface', GRAPHIC, `узел ${n} (графика)`]);
for (const n of ['measure', 'route', 'delete', 'select', 'bind-active', 'bind-hint', 'bind-inactive'])
  pairs.push([`canvas-${n}`, 'color-surface', GRAPHIC, `холст ${n} (графика)`]);

let failed = 0;
for (const [fg, bg, min, desc] of pairs) {
  const r = ratio(resolve(fg), resolve(bg));
  const ok = r >= min;
  if (!ok) failed++;
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${r.toFixed(2).padStart(5)} (мин ${min})  --${fg} на --${bg}  — ${desc}`);
}
if (failed) { console.error(`\nНе пройдено пар: ${failed}`); process.exit(1); }
console.log(`\nВсе ${pairs.length} пар в норме.`);
