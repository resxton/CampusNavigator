import React from 'react';
import { useEditorStore } from '../store/editorStore';
import { EditorSettings } from '../types';
import { Button, NumberField, Section, Toggle } from '../ui';
import { themedSetting } from '../constants';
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

export const Settings: React.FC = () => {
  const { settings, updateSettings } = useEditorStore();

  const num = (key: 'pointRadius' | 'lineWidth' | 'polygonVertexRadius') => (e: React.ChangeEvent<HTMLInputElement>) => {
    const v = Number(e.target.value);
    if (Number.isFinite(v) && v >= 1) updateSettings({ [key]: v });
  };

  const fillColor = themedSetting('polygonFillColor', settings.polygonFillColor);
  const fillOpacity = fillColor === settings.polygonFillColor ? settings.polygonOpacity : settings.polygonOpacity * 0.25;
  const strokeColor = themedSetting('polygonStrokeColor', settings.polygonStrokeColor);
  const vertexColor = themedSetting('polygonVertexColor', settings.polygonVertexColor);
  const lineColor = themedSetting('lineColor', settings.lineColor);
  const pointColor = themedSetting('pointColor', settings.pointColor);
  const pointStroke = themedSetting('pointStrokeColor', settings.pointStrokeColor);

  return (
    <div className="pn-inspector">
      <Section title="Как выглядит план">
        <svg className="pn-preview" viewBox="0 0 240 90" role="img" aria-label="Пример: так будут выглядеть помещение, точки и линия">
          <polygon points="20,12 120,12 120,78 20,78" style={{ fill: fillColor, stroke: strokeColor }} fillOpacity={fillOpacity} strokeWidth={2} />
          {[[20, 12], [120, 12], [120, 78], [20, 78]].map(([x, y]) => (
            <circle key={`${x}-${y}`} cx={x} cy={y} r={settings.polygonVertexRadius} style={{ fill: vertexColor }} />
          ))}
          <line x1={70} y1={45} x2={200} y2={45} style={{ stroke: lineColor }} strokeWidth={settings.lineWidth} />
          {[70, 200].map((x) => (
            <circle key={x} cx={x} cy={45} r={settings.pointRadius} style={{ fill: pointColor, stroke: pointStroke }} strokeWidth={2} />
          ))}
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
