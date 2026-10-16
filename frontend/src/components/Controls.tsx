import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useEditorStore } from '../store/editorStore';
import { loadPlanGraph, savePlanGraph } from '../api';
import {
  Badge, Button, Dialog, IconBack, IconCheckCircle, IconDownload, IconError, IconHelp, IconInfo,
  IconLayers, IconRedo, IconRoute, IconSave, IconTrash, IconUndo, IconWarning, IconCheck,
  Kbd, Spinner, VisuallyHidden, cx, useBreakpoint,
} from '../ui';
import { PopoverMenu, MenuItem, MenuSeparator } from './PopoverMenu';

// ── Save status ───────────────────────────────────────────────────────────────

type SaveKind = 'idle' | 'saving' | 'error';
type OpKind = 'save' | 'load';

interface SaveStatusProps {
  kind: SaveKind;
  dirty: boolean;
  op: OpKind;
  message: string;
  onRetry: () => void;
}

function SaveStatus({ kind, dirty, op, message, onRetry }: SaveStatusProps) {
  let tone: 'ok' | 'warn' | 'busy' | 'error' = 'ok';
  let icon: React.ReactNode = <IconCheckCircle size={22} />;
  let text = 'Все изменения сохранены';
  if (kind === 'saving') {
    tone = 'busy'; icon = <Spinner size={20} label="" />;
    text = op === 'load' ? 'Загрузка…' : 'Сохранение…';
  } else if (kind === 'error') {
    tone = 'error'; icon = <IconError size={22} />;
    text = op === 'load' ? 'Не удалось загрузить план' : 'Не удалось сохранить';
  } else if (dirty) {
    tone = 'warn'; icon = <IconWarning size={22} />;
    text = 'Есть несохранённые изменения';
  }
  return (
    <div className={cx('ed-status', `ed-status--${tone}`)}>
      <span role="status" aria-live="polite" className="ed-status__text" title={kind === 'error' ? message : undefined}>
        {icon}
        <span>{text}</span>
      </span>
      {kind === 'error' && <Button variant="secondary" onClick={onRetry}>Повторить</Button>}
    </div>
  );
}

// ── Hotkey helpers ────────────────────────────────────────────────────────────

const IS_MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);
const MOD = IS_MAC ? '⌘' : 'Ctrl';

function isTypingTarget(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  if (!el || !el.tagName) return false;
  return el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable;
}

// ── Controls (header) ─────────────────────────────────────────────────────────

interface ControlsProps {
  planId: number;
  /** Хлебные крошки (рендерятся в App, чтобы не менять их props). */
  breadcrumbs: React.ReactNode;
  issuesCount: number;
  showValidation: boolean;
  onToggleValidation: () => void;
  showRoutePreview: boolean;
  onToggleRoutePreview: () => void;
  onOpenCrossFloor: () => void;
  onShowHints: () => void;
}

export const Controls: React.FC<ControlsProps> = ({
  planId, breadcrumbs, issuesCount, showValidation, onToggleValidation,
  showRoutePreview, onToggleRoutePreview, onOpenCrossFloor, onShowHints,
}) => {
  const {
    undo, redo, clear, exportForServer, loadFromServer, historyIndex, history,
    points, connections, polygons, settings, realWidth, realHeight, resolution,
  } = useEditorStore();
  const bp = useBreakpoint();
  const wide = bp === 'desktop' || bp === 'compact';

  const canUndo = historyIndex > 0;
  const canRedo = historyIndex < history.length - 1;

  // «Сохранено» = содержимое совпадает со снимком, взятым при загрузке/сохранении.
  const snapshot = () => JSON.stringify(useEditorStore.getState().exportForServer());
  const [savedSig, setSavedSig] = useState<string>(snapshot);
  const currentSig = useMemo(
    () => JSON.stringify(exportForServer()),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [points, connections, polygons, settings, realWidth, realHeight, resolution],
  );
  const dirty = currentSig !== savedSig;

  const [kind, setKind] = useState<SaveKind>('idle');
  const [op, setOp] = useState<OpKind>('save');
  const [message, setMessage] = useState('');
  const [showInfo, setShowInfo] = useState(false);

  const handleLoad = async () => {
    if (dirty && !window.confirm('Несохранённые изменения будут потеряны. Загрузить план с сервера?')) return;
    setOp('load'); setKind('saving');
    try {
      loadFromServer(await loadPlanGraph(planId));
      setSavedSig(snapshot());
      setKind('idle');
    } catch (err) {
      setMessage((err as Error).message);
      setKind('error');
    }
  };

  const handleSave = async () => {
    setOp('save'); setKind('saving');
    try {
      loadFromServer(await savePlanGraph(planId, exportForServer()));
      setSavedSig(snapshot());
      setKind('idle');
    } catch (err) {
      setMessage((err as Error).message);
      setKind('error');
    }
  };

  const handleClear = () => {
    if (window.confirm('Очистить всё? Это действие нельзя отменить.')) clear();
  };

  // Ctrl/Cmd+Z — отменить, Ctrl/Cmd+Shift+Z или Ctrl+Y — повторить (не в полях ввода).
  const hotkeys = useRef({ undo, redo });
  hotkeys.current = { undo, redo };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || isTypingTarget(e.target)) return;
      const k = e.key.toLowerCase();
      if (k === 'z' && !e.shiftKey) { e.preventDefault(); hotkeys.current.undo(); }
      else if ((k === 'z' && e.shiftKey) || k === 'y') { e.preventDefault(); hotkeys.current.redo(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const saving = kind === 'saving';

  const undoBtn = (
    <Button iconLeft={<IconUndo size={22} />} onClick={undo} disabled={!canUndo} title={`Отменить последнее действие (${MOD}+Z)`}>
      Отменить
      <span className="ed-kbd" aria-hidden="true"><Kbd>{MOD}</Kbd><Kbd>Z</Kbd></span>
    </Button>
  );
  const redoBtn = (
    <Button iconLeft={<IconRedo size={22} />} onClick={redo} disabled={!canRedo} title={`Вернуть отменённое действие (${MOD}+Shift+Z)`}>
      Повторить
      <span className="ed-kbd" aria-hidden="true"><Kbd>{MOD}</Kbd><Kbd>⇧</Kbd><Kbd>Z</Kbd></span>
    </Button>
  );
  const validationBtn = (
    <Button
      className="ed-toggle-btn"
      aria-pressed={showValidation}
      iconLeft={<IconCheck size={22} />}
      onClick={onToggleValidation}
      title="Найти ошибки и пропуски на плане"
    >
      Проверка плана
      {issuesCount > 0 && (
        <Badge tone="danger">{issuesCount}<VisuallyHidden> проблем</VisuallyHidden></Badge>
      )}
    </Button>
  );
  const routeBtn = (
    <Button
      className="ed-toggle-btn"
      aria-pressed={showRoutePreview}
      iconLeft={<IconRoute size={22} />}
      onClick={onToggleRoutePreview}
      title="Построить маршрут между двумя точками и посмотреть его на плане"
    >
      Проверить маршрут
    </Button>
  );
  const crossBtn = (
    <Button iconLeft={<IconLayers size={22} />} onClick={onOpenCrossFloor} title="Лестницы и лифты, соединяющие этажи">
      Связи между этажами
    </Button>
  );

  return (
    <header className="ed-head">
      <div className="ed-head__row">
        <Button
          variant="ghost"
          className="ed-head__back"
          iconLeft={<IconBack size={22} />}
          onClick={() => { window.location.href = `?view=select&floor_id=${planId}`; }}
          title="Вернуться к выбору этажа"
        >
          <span className="ed-long">Назад к выбору этажа</span>
          <span className="ed-short">Назад</span>
        </Button>

        <div className="ed-head__crumbs">{breadcrumbs}</div>

        <SaveStatus kind={kind} dirty={dirty} op={op} message={message} onRetry={op === 'load' ? handleLoad : handleSave} />

        <Button
          variant="primary"
          iconLeft={<IconSave size={22} />}
          loading={saving && op === 'save'}
          disabled={saving}
          onClick={handleSave}
          title={`Сохранить план на сервере (план №${planId})`}
        >
          Сохранить
        </Button>
      </div>

      <div className="ed-head__row ed-head__row--tools" role="toolbar" aria-label="Действия с планом">
        {undoBtn}
        {redoBtn}
        <span className="ed-head__sep" aria-hidden="true" />
        {validationBtn}
        {wide && routeBtn}
        {wide && crossBtn}
        <span className="ed-head__grow" />
        <PopoverMenu label="Ещё" menuLabel="Дополнительные действия" align="end">
          {!wide && (
            <>
              <MenuItem icon={<IconRoute size={20} />} onSelect={onToggleRoutePreview}>
                {showRoutePreview ? 'Закрыть проверку маршрута' : 'Проверить маршрут'}
              </MenuItem>
              <MenuItem icon={<IconLayers size={20} />} onSelect={onOpenCrossFloor}>Связи между этажами</MenuItem>
              <MenuSeparator />
            </>
          )}
          <MenuItem icon={<IconInfo size={20} />} onSelect={() => setShowInfo(true)}>Сведения о плане</MenuItem>
          <MenuItem icon={<IconHelp size={20} />} onSelect={onShowHints}>Показать подсказки по управлению</MenuItem>
          <MenuItem icon={<IconDownload size={20} />} onSelect={handleLoad}>Загрузить сохранённый план</MenuItem>
          <MenuSeparator />
          <MenuItem icon={<IconTrash size={20} />} danger onSelect={handleClear}>Очистить план</MenuItem>
        </PopoverMenu>
      </div>

      <Dialog
        open={showInfo}
        onClose={() => setShowInfo(false)}
        title="Сведения о плане"
        size="sm"
        footer={<Button variant="primary" onClick={() => setShowInfo(false)}>Понятно</Button>}
      >
        <dl className="ed-info">
          <dt>Номер плана</dt><dd>{planId}</dd>
          <dt>Размер в метрах</dt><dd>{realWidth} × {realHeight} м</dd>
          <dt>Масштаб</dt><dd>{resolution} пикселей на метр</dd>
          <dt>Размер холста</dt><dd>{(realWidth * resolution).toFixed(0)} × {(realHeight * resolution).toFixed(0)} пикселей</dd>
        </dl>
      </Dialog>
    </header>
  );
};
