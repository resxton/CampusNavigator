import React, { useEffect, useState } from 'react';
import { useEditorStore } from '../store/editorStore';
import { EditorSettings } from '../types';
import { Alert, Button, NumberField, Section, Toggle } from '../ui';
import { getFloors, patchFloorLevel } from '../api';
import { NodeTypeIcon } from '../ui/icons';
import { themedSetting, polygonFillOpacity } from '../constants';
import { ColorField } from './panelParts';
import './panels.css';

// Совпадает с DEFAULT_SETTINGS в store/editorStore.ts (там не экспортируется).
const DEFAULTS: EditorSettings = {
  pointRadius: 6,
  pointColor: '#007AFF',
  pointStrokeColor: '#FFFFFF',
  lineWidth: 2,
  lineColor: '#4A90E2',
  askNames: true,
  polygonVertexRadius: 4,
  polygonVertexColor: '#8E8E93',
  polygonFillColor: '#F2F2F2',
  polygonStrokeColor: '#BDBDBD',
  polygonOpacity: 0.7,
};

export const LEVEL_HINT = '1, 2, 2.1 — антресоль между 2 и 3, −1 — подвал. Пусто — уровень определяется из названия этажа.';

/** Уровень этажа: хранится на сервере (PATCH /admin/floors/{id}), не относится к плану и не попадает в историю. */
function FloorLevelSection() {
  const { structureId, floorId, floorName } = useEditorStore();
  const [saved, setSaved] = useState<number | null | undefined>(undefined); // undefined — ещё не загружен
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

  useEffect(() => {
    if (structureId == null || floorId == null) return;
    let alive = true;
    getFloors(structureId)
      .then(list => {
        if (!alive) return;
        const lvl = list.find(f => f.id === floorId)?.level ?? null;
        setSaved(lvl);
        setValue(lvl == null ? '' : String(lvl));
      })
      .catch(() => { /* уровень недоступен — раздел просто не показываем */ });
    return () => { alive = false; };
  }, [structureId, floorId]);

  if (saved === undefined || floorId == null) return null;

  const trimmed = value.trim().replace(',', '.');
  const parsed = trimmed === '' ? null : Number(trimmed);
  const invalid = parsed !== null && !Number.isFinite(parsed);
  const dirty = !invalid && parsed !== saved;

  const save = async () => {
    if (invalid || busy) return;
    setBusy(true); setMsg(null);
    try {
      const out = await patchFloorLevel(floorId, parsed);
      setSaved(out.level ?? null);
      setValue(out.level == null ? '' : String(out.level));
      setMsg({ tone: 'success', text: 'Уровень этажа сохранён.' });
    } catch (e) {
      setMsg({ tone: 'danger', text: `Не удалось сохранить уровень: ${(e as Error).message}` });
    } finally { setBusy(false); }
  };

  return (
    <Section title={`Этаж${floorName ? ` «${floorName}»` : ''}`}>
      <NumberField label="Уровень этажа" step={0.1} value={value} placeholder="из названия"
        error={invalid ? 'Введите число, например 2 или 2.1' : undefined}
        hint={LEVEL_HINT}
        onChange={(e) => { setValue(e.target.value); setMsg(null); }}
        onKeyDown={(e) => { if (e.key === 'Enter') void save(); }} />
      <Button variant="primary" fullWidth onClick={save} loading={busy} disabled={!dirty}>Сохранить уровень</Button>
      {msg && <Alert tone={msg.tone} onClose={() => setMsg(null)}>{msg.text}</Alert>}
    </Section>
  );
}

export const Settings: React.FC = () => {
  const { settings, updateSettings } = useEditorStore();

  const num = (key: 'pointRadius' | 'lineWidth' | 'polygonVertexRadius') => (e: React.ChangeEvent<HTMLInputElement>) => {
    const v = Number(e.target.value);
    if (Number.isFinite(v) && v >= 1) updateSettings({ [key]: v });
  };

  const fillColor = themedSetting('polygonFillColor', settings.polygonFillColor);
  const fillOpacity = polygonFillOpacity(fillColor.startsWith('var('), settings.polygonOpacity);
  const strokeColor = themedSetting('polygonStrokeColor', settings.polygonStrokeColor);
  const customStroke = strokeColor.startsWith('var(') ? undefined : strokeColor;
  const vertexColor = themedSetting('polygonVertexColor', settings.polygonVertexColor);
  const lineColor = themedSetting('lineColor', settings.lineColor);

  return (
    <div className="pn-inspector">
      <FloorLevelSection />

      <Section title="Как выглядит план">
        <svg className="pn-preview" viewBox="0 0 240 90" role="img" aria-label="Пример: так будут выглядеть помещение, точки и линия">
          <polygon points="20,12 120,12 120,78 20,78" strokeLinejoin="round" strokeWidth={1.5}
            style={{ fill: fillColor, stroke: customStroke ?? 'color-mix(in srgb, var(--color-accent) 55%, transparent)' }} fillOpacity={fillOpacity} />
          {[[20, 12], [120, 12], [120, 78], [20, 78]].map(([x, y]) => (
            <circle key={`${x}-${y}`} cx={x} cy={y} r={Math.max(settings.polygonVertexRadius * 0.75, 4.5)} strokeWidth={1.75}
              style={{ fill: 'var(--color-surface)', stroke: vertexColor.startsWith('var(') ? 'var(--color-accent)' : vertexColor }} />
          ))}
          <text x={70} y={31} textAnchor="middle" dominantBaseline="central"
            style={{ fill: 'var(--color-text-secondary)', fontSize: 11, fontWeight: 600, fontFamily: 'var(--font-sans)' }}>Аудитория</text>
          <line x1={70} y1={52} x2={200} y2={52} strokeLinecap="round" strokeWidth={Math.max(settings.lineWidth, 2)}
            style={{ stroke: lineColor.startsWith('var(') ? 'color-mix(in srgb, var(--color-accent) 60%, transparent)' : lineColor }} />
          <circle cx={135} cy={52} r={4.5} strokeWidth={1.75} style={{ fill: 'var(--node-corridor)', stroke: 'var(--color-surface)' }} />
          {([[70, 'room'], [200, 'exit']] as const).map(([x, t]) => {
            const r = Math.max(settings.pointRadius, 11);
            return (
              <g key={x}>
                <circle cx={x} cy={52} r={r + 2} style={{ fill: 'var(--color-surface)' }} opacity={0.9} />
                <circle cx={x} cy={52} r={r} strokeWidth={2} style={{ fill: 'var(--color-surface)', stroke: `var(--node-${t})` }} />
                <NodeTypeIcon type={t} size={Math.round(r * 1.3)} x={x - Math.round(r * 1.3) / 2} y={52 - Math.round(r * 1.3) / 2} strokeWidth={2.1} />
              </g>
            );
          })}
        </svg>
        <p className="pn-muted">Пример обновляется сразу при изменении настроек.</p>
      </Section>

      <Section title="Точки">
        <NumberField label="Размер точки" unit="px" min={1} value={settings.pointRadius}
          hint="Чем больше, тем легче попасть."
          onChange={num('pointRadius')} />
        <ColorField label="Цвет точки" value={settings.pointColor} onChange={(v) => updateSettings({ pointColor: v })} />
        <ColorField label="Цвет рамки точки" value={settings.pointStrokeColor} onChange={(v) => updateSettings({ pointStrokeColor: v })} />
      </Section>

      <Section title="Линии между точками">
        <NumberField label="Толщина линии" unit="px" min={1} value={settings.lineWidth} onChange={num('lineWidth')} />
        <ColorField label="Цвет линии" value={settings.lineColor} onChange={(v) => updateSettings({ lineColor: v })} />
      </Section>

      <Section title="Помещения (контуры)">
        <ColorField label="Цвет заливки" value={settings.polygonFillColor} onChange={(v) => updateSettings({ polygonFillColor: v })} />
        <div className="pn-range">
          <div className="pn-range__head">
            <label className="ui-field__label" htmlFor="pn-opacity">Непрозрачность заливки</label>
            <span className="pn-strong">{Math.round(settings.polygonOpacity * 100)}%</span>
          </div>
          <input id="pn-opacity" className="pn-range__input" type="range" min={0} max={1} step={0.05} value={settings.polygonOpacity}
            onChange={(e) => updateSettings({ polygonOpacity: Number(e.target.value) })} />
        </div>
        <ColorField label="Цвет границы" value={settings.polygonStrokeColor} onChange={(v) => updateSettings({ polygonStrokeColor: v })} />
        <NumberField label="Размер угловых точек" unit="px" min={1} value={settings.polygonVertexRadius} onChange={num('polygonVertexRadius')} />
        <ColorField label="Цвет угловых точек" value={settings.polygonVertexColor} onChange={(v) => updateSettings({ polygonVertexColor: v })} />
      </Section>

      <Section title="Подписи">
        <Toggle checked={settings.askNames} onChange={(v) => updateSettings({ askNames: v })}
          label="Спрашивать название при создании"
          hint="После добавления точки или контура редактор сразу предложит ввести название." />
      </Section>

      <Section title="Сброс">
        <Button variant="ghost" fullWidth onClick={() => updateSettings({ ...DEFAULTS })}>
          Вернуть стандартный вид
        </Button>
      </Section>
    </div>
  );
};
