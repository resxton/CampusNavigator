import React from 'react';
import { useEditorStore } from '../store/editorStore';
import { EditorSettings } from '../types';
import { Button, Card, NumberField, Toggle } from '../ui';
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

  return (
    <div className="pn-inspector">
      <Card title="Как выглядит план">
        <div className="pn-stack">
          <svg className="pn-preview" viewBox="0 0 240 100" role="img" aria-label="Пример: так будут выглядеть помещение, точки и линия">
            <polygon points="20,15 120,15 120,85 20,85" fill={settings.polygonFillColor} fillOpacity={settings.polygonOpacity}
              stroke={settings.polygonStrokeColor} strokeWidth={2} />
            {[[20, 15], [120, 15], [120, 85], [20, 85]].map(([x, y]) => (
              <circle key={`${x}-${y}`} cx={x} cy={y} r={settings.polygonVertexRadius} fill={settings.polygonVertexColor} />
            ))}
            <line x1={70} y1={50} x2={200} y2={50} stroke={settings.lineColor} strokeWidth={settings.lineWidth} />
            {[70, 200].map((x) => (
              <circle key={x} cx={x} cy={50} r={settings.pointRadius} fill={settings.pointColor} stroke={settings.pointStrokeColor} strokeWidth={2} />
            ))}
          </svg>
          <p className="pn-muted">Пример обновляется сразу при изменении настроек ниже.</p>
        </div>
      </Card>

      <Card title="Точки">
        <div className="pn-stack">
          <NumberField label="Размер точки" unit="px" min={1} value={settings.pointRadius}
            hint="Радиус точки на плане. Чем больше, тем легче попасть."
            onChange={num('pointRadius')} />
          <ColorField label="Цвет точки" value={settings.pointColor} onChange={(v) => updateSettings({ pointColor: v })} />
          <ColorField label="Цвет рамки точки" value={settings.pointStrokeColor} onChange={(v) => updateSettings({ pointStrokeColor: v })} />
        </div>
      </Card>

      <Card title="Линии между точками">
        <div className="pn-stack">
          <NumberField label="Толщина линии" unit="px" min={1} value={settings.lineWidth} onChange={num('lineWidth')} />
          <ColorField label="Цвет линии" value={settings.lineColor} onChange={(v) => updateSettings({ lineColor: v })} />
        </div>
      </Card>

      <Card title="Помещения (контуры)">
        <div className="pn-stack">
          <ColorField label="Цвет заливки" value={settings.polygonFillColor} onChange={(v) => updateSettings({ polygonFillColor: v })} />
          <div className="pn-range">
            <div className="pn-range__head">
              <label className="ui-field__label" htmlFor="pn-opacity">Непрозрачность заливки</label>
              <span className="pn-strong">{Math.round(settings.polygonOpacity * 100)}%</span>
            </div>
            <input id="pn-opacity" className="pn-range__input" type="range" min={0} max={1} step={0.05} value={settings.polygonOpacity}
              onChange={(e) => updateSettings({ polygonOpacity: Number(e.target.value) })} />
            <div className="ui-field__hint">0% — заливка не видна, 100% — полностью закрашено.</div>
          </div>
          <ColorField label="Цвет границы" value={settings.polygonStrokeColor} onChange={(v) => updateSettings({ polygonStrokeColor: v })} />
          <NumberField label="Размер угловых точек" unit="px" min={1} value={settings.polygonVertexRadius} onChange={num('polygonVertexRadius')} />
          <ColorField label="Цвет угловых точек" value={settings.polygonVertexColor} onChange={(v) => updateSettings({ polygonVertexColor: v })} />
        </div>
      </Card>

      <Card title="Подписи">
        <Toggle checked={settings.askNames} onChange={(v) => updateSettings({ askNames: v })}
          label="Спрашивать название при создании"
          hint="После добавления точки или контура редактор сразу предложит ввести название." />
      </Card>

      <Button variant="secondary" fullWidth onClick={() => updateSettings({ ...DEFAULTS })}>
        Вернуть стандартный вид
      </Button>
    </div>
  );
};
