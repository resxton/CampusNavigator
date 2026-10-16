import React from 'react';
import { useEditorStore } from '../store/editorStore';
import { EditorMode, NodeType } from '../types';
import {
  Button, IconCheck, IconEdit, IconEntry, IconLink, IconPlus, IconPolygon, IconRuler, IconTrash, IconClose,
  NodeTypeIcon, NODE_TYPE_LABEL, Toggle, cx,
} from '../ui';

// ── Режимы ────────────────────────────────────────────────────────────────────

const MODE_LIST: { value: EditorMode; label: string; hint: string; Icon: React.ComponentType<{ size?: number }> }[] = [
  { value: 'create',  label: 'Точки',   hint: 'Ставьте узлы на плане',           Icon: IconPlus    },
  { value: 'edit',    label: 'Правка',  hint: 'Перетаскивайте точки',            Icon: IconEdit    },
  { value: 'connect', label: 'Связи',   hint: 'Соединяйте точки линиями',        Icon: IconLink    },
  { value: 'bind',    label: 'Входы',   hint: 'Привязывайте точки к помещениям', Icon: IconEntry   },
  { value: 'polygon', label: 'Полигон', hint: 'Обводите контур помещения',       Icon: IconPolygon },
  { value: 'measure', label: 'Линейка', hint: 'Измеряйте расстояния',            Icon: IconRuler   },
  { value: 'delete',  label: 'Удалить', hint: 'Нажмите на лишний элемент',       Icon: IconTrash   },
];

/** Подробная подсказка для строки над холстом. */
const MODE_HELP: Record<EditorMode, string> = {
  create:  'Точки — нажмите на плане, чтобы поставить узел выбранного типа.',
  edit:    'Правка — перетащите точку на новое место. Нажмите на линию связи, чтобы добавить изгиб.',
  connect: 'Связи — нажмите на одну точку, затем на другую, чтобы соединить их.',
  bind:    'Входы — выберите помещение и точку, чтобы привязать их друг к другу.',
  polygon: 'Полигон — нажимайте на углы помещения, затем нажмите «Завершить контур».',
  measure: 'Линейка — нажмите на две точки плана, чтобы узнать расстояние между ними.',
  delete:  'Удалить — нажмите на точку, связь или контур, который нужно убрать.',
};

const NODE_TYPES: NodeType[] = ['room', 'corridor', 'stairs', 'elevator', 'exit', 'toilet', 'passage'];

/** Строка с подсказкой по текущему режиму (показывается над холстом). */
export const ModeHint: React.FC = () => {
  const mode = useEditorStore(s => s.mode);
  return (
    <p className="ed-hint" role="status">
      {MODE_HELP[mode]}
    </p>
  );
};

// ── Главный компонент ─────────────────────────────────────────────────────────

export const ModeSelector: React.FC = () => {
  const {
    mode, setMode,
    polygonPoints, settings, finishPolygon,
    measurementSegments, clearMeasurements,
    nodeTypeToCreate, setNodeTypeToCreate,
    autoConnectRoomsToCorridor,
    autoBindOnMatch, setAutoBindOnMatch,
    autoConnectCorridor, setAutoConnectCorridor,
    autoLinkCorridorToNonCorridor, setAutoLinkCorridorToNonCorridor,
  } = useEditorStore();

  const handleFinishPolygon = () => {
    if (polygonPoints.length < 3) return;
    let name = '';
    if (settings.askNames) {
      const result = prompt('Название полигона:');
      if (result === null) return;
      name = result;
    }
    finishPolygon(polygonPoints, name);
  };

  const showContext = mode === 'create' || mode === 'polygon' || (mode === 'measure' && measurementSegments.length > 0);

  return (
    <nav className="ms" aria-label="Инструменты редактора">
      <ul className="ms__modes">
        {MODE_LIST.map(({ value, label, hint, Icon }) => {
          const active = mode === value;
          return (
            <li key={value} className="ms__mode-li">
              <button
                type="button"
                className={cx('ms__mode', active && 'is-active')}
                aria-pressed={active}
                onClick={() => setMode(value)}
                title={`${label} — ${hint.charAt(0).toLowerCase()}${hint.slice(1)}`}
              >
                <span className="ms__mode-icon"><Icon size={28} /></span>
                <span className="ms__mode-text">
                  <span className="ms__mode-label">{label}</span>
                  <span className="ms__mode-hint">{hint}</span>
                </span>
                {active && <IconCheck size={22} className="ms__mode-check" />}
              </button>
            </li>
          );
        })}
      </ul>

      {showContext && (
        <div className="ms__ctx">
          {mode === 'create' && (
            <fieldset className="ms__group">
              <legend className="ms__legend">Тип точки</legend>
              <div className="ms__types">
                {NODE_TYPES.map(type => {
                  const active = nodeTypeToCreate === type;
                  return (
                    <button
                      key={type}
                      type="button"
                      className={cx('ms__type', active && 'is-active')}
                      aria-pressed={active}
                      onClick={() => setNodeTypeToCreate(type)}
                    >
                      <NodeTypeIcon type={type} size={26} />
                      <span>{NODE_TYPE_LABEL[type]}</span>
                    </button>
                  );
                })}
              </div>
            </fieldset>
          )}

          {mode === 'create' && nodeTypeToCreate === 'corridor' && (
            <div className="ms__group">
              <span className="ms__legend">Коридор</span>
              <Toggle
                checked={autoConnectCorridor}
                onChange={setAutoConnectCorridor}
                label="Соединять в цепочку"
                hint="Новая точка связывается с предыдущей"
              />
              <Toggle
                checked={autoLinkCorridorToNonCorridor}
                onChange={setAutoLinkCorridorToNonCorridor}
                label="Связывать с комнатами"
                hint="Новая точка связывается с ближайшей не-коридорной"
              />
            </div>
          )}

          {mode === 'polygon' && (
            <div className="ms__group">
              <span className="ms__legend">Контур</span>
              <Toggle
                checked={autoBindOnMatch}
                onChange={setAutoBindOnMatch}
                label="Привязывать автоматически"
                hint="Если есть комната с таким же названием"
              />
              {polygonPoints.length >= 3 ? (
                <Button variant="primary" fullWidth iconLeft={<IconCheck size={22} />} onClick={handleFinishPolygon}>
                  {`Завершить контур (${polygonPoints.length})`}
                </Button>
              ) : (
                <p className="ms__note">Поставьте не меньше трёх углов, чтобы завершить контур.</p>
              )}
            </div>
          )}

          {mode === 'measure' && measurementSegments.length > 0 && (
            <div className="ms__group">
              <Button fullWidth iconLeft={<IconClose size={22} />} onClick={clearMeasurements}>
                Убрать измерения
              </Button>
            </div>
          )}
        </div>
      )}

      <div className="ms__group ms__group--actions">
        <span className="ms__legend">Быстрое действие</span>
        <Button
          fullWidth
          iconLeft={<IconLink size={22} />}
          onClick={autoConnectRoomsToCorridor}
          title="Соединить каждую комнату с двумя ближайшими точками коридора"
        >
          <span className="ed-long">Соединить комнаты с коридором</span>
          <span className="ed-short">Авто-связь</span>
        </Button>
      </div>
    </nav>
  );
};
