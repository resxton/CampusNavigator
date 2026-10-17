#!/usr/bin/env node
// Проверка настроек плана при загрузке (src/editorSettings.ts): сохранённое старой версией редактора не должно оставлять
// поля undefined. Node (>= 22.18) исполняет .ts сам.
const { mergeEditorSettings, DEFAULT_SETTINGS } = await import('../src/editorSettings.ts').catch((e) => {
  console.error(`Не удалось загрузить editorSettings.ts (нужен Node >= 22.18): ${e.message}`);
  process.exit(1);
});

let failed = 0;
const eq = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : `: ${JSON.stringify(got)}, ожидалось ${JSON.stringify(want)}`}`);
};

// Ровно то, что лежало в базе у плана 1 (9 этаж Вышки): без pointStrokeColor — из-за него редактор не открывался
const oldPlan = { askNames: true, lineColor: '#0000ff', lineWidth: 3, pointColor: '#ff0000', pointRadius: 5, polygonOpacity: 0.6,
  polygonFillColor: '#ffeeba', polygonStrokeColor: '#ffc107', polygonVertexColor: '#ffc107', polygonVertexRadius: 5 };
const merged = mergeEditorSettings(oldPlan);
eq('недостающее поле берётся из значений по умолчанию', merged.pointStrokeColor, DEFAULT_SETTINGS.pointStrokeColor);
eq('сохранённые значения не затираются', [merged.lineColor, merged.lineWidth, merged.pointRadius, merged.polygonOpacity], ['#0000ff', 3, 5, 0.6]);
eq('все поля заданы строкой/числом/булевым (ничего undefined)', Object.keys(DEFAULT_SETTINGS).every((k) => merged[k] !== undefined && merged[k] !== null), true);

eq('нет настроек (null) → значения по умолчанию', mergeEditorSettings(null), DEFAULT_SETTINGS);
eq('не объект → значения по умолчанию', mergeEditorSettings('мусор'), DEFAULT_SETTINGS);
eq('undefined → значения по умолчанию', mergeEditorSettings(undefined), DEFAULT_SETTINGS);
eq('null в поле → значение по умолчанию', mergeEditorSettings({ ...oldPlan, pointColor: null }).pointColor, DEFAULT_SETTINGS.pointColor);
eq('число вместо строки → по умолчанию', mergeEditorSettings({ lineColor: 5 }).lineColor, DEFAULT_SETTINGS.lineColor);
eq('пустая строка цвета → по умолчанию', mergeEditorSettings({ lineColor: '' }).lineColor, DEFAULT_SETTINGS.lineColor);
eq('NaN в числе → по умолчанию', mergeEditorSettings({ lineWidth: NaN }).lineWidth, DEFAULT_SETTINGS.lineWidth);
eq('askNames=false сохраняется', mergeEditorSettings({ askNames: false }).askNames, false);
eq('неизвестные поля отбрасываются', 'мусор' in mergeEditorSettings({ мусор: 1 }), false);
eq('результат не делит объект с DEFAULT_SETTINGS', mergeEditorSettings({}) !== DEFAULT_SETTINGS, true);

if (failed) { console.error(`\n${failed} проверок не прошли`); process.exit(1); }
console.log('\nВсе проверки настроек прошли.');
