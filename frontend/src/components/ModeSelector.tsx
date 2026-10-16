import React from 'react';
import { useEditorStore } from '../store/editorStore';
import { EditorMode, NodeType } from '../types';
import {
  Button, IconCheck, IconEdit, IconEntry, IconLink, IconPlus, IconPolygon, IconRuler, IconSettings, IconTrash, IconClose,
  NodeTypeIcon, NODE_TYPE_LABEL, Toggle, cx,
} from '../ui';
import { PopoverMenu } from './PopoverMenu';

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

/**
 * Контекстная полоса над холстом: подсказка по текущему режиму, выбор типа точки («Точки»),
 * параметры режима и быстрые действия. Полоса не перекрывает холст.
 */
export const ModeHint: React.FC = () => {
  const {
    mode, polygonPoints, settings, finishPolygon,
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

  const current = MODE_LIST.find(m => m.value === mode);
  const ModeIcon = current?.Icon;
  const hasParams = (mode === 'create' && nodeTypeToCreate === 'corridor') || mode === 'polygon';

  return (
    <div className="ed-ctx">
      <div className="ed-ctx__row">
        <p className="ed-ctx__hint" role="status">
          {ModeIcon && <span className="ed-ctx__hint-icon"><ModeIcon size={18} /></span>}
          <span>{MODE_HELP[mode]}</span>
        </p>

        <div className="ed-ctx__actions">
          {hasParams && (
            <PopoverMenu
              panel
              variant="ghost"
              label="Параметры"
              menuLabel="Параметры режима"
              icon={<IconSettings />}
              align="end"
            >
              <div className="ms__params">
                {mode === 'create' && (
                  <>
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
                  </>
                )}
                {mode === 'polygon' && (
                  <Toggle
                    checked={autoBindOnMatch}
                    onChange={setAutoBindOnMatch}
                    label="Привязывать автоматически"
                    hint="Если есть комната с таким же названием"
                  />
                )}
              </div>
            </PopoverMenu>
          )}

          {mode === 'polygon' && polygonPoints.length >= 3 && (
            <Button variant="primary" iconLeft={<IconCheck />} onClick={handleFinishPolygon}>
              {`Завершить контур (${polygonPoints.length})`}
            </Button>
          )}

          {mode === 'measure' && measurementSegments.length > 0 && (
            <Button variant="ghost" iconLeft={<IconClose />} onClick={clearMeasurements}>Убрать измерения</Button>
          )}

          <Button
            variant="ghost"
            className="ed-ctx__quick"
            iconLeft={<IconLink />}
            onClick={autoConnectRoomsToCorridor}
            title="Соединить каждую комнату с двумя ближайшими точками коридора"
          >
            Соединить комнаты с коридором
          </Button>
        </div>
      </div>

      {mode === 'create' && (
        <div className="ed-ctx__types" role="group" aria-label="Тип точки">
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
                <NodeTypeIcon type={type} size={18} />
                <span>{NODE_TYPE_LABEL[type]}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};

// ── Рейка режимов ─────────────────────────────────────────────────────────────

export const ModeSelector: React.FC = () => {
  const mode = useEditorStore(s => s.mode);
  const setMode = useEditorStore(s => s.setMode);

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
                aria-label={`${label}. ${hint}`}
                data-tip={hint}
                onClick={() => setMode(value)}
              >
                <Icon size={22} />
                <span className="ms__mode-label">{label}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
};
