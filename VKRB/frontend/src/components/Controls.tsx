import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useEditorStore } from '../store/editorStore';
import { loadPlanGraph, savePlanGraph, getGraphConflict, GraphConflictInfo, SHAFT_RENAMED_EVENT, LOCATION_DELETED_EVENT } from '../api';
import { GraphConflictDialog } from './GraphConflictDialog';
import {
  Badge, Button, Dialog, IconBack, IconButton, IconDownload, IconError, IconHelp, IconInfo,
  IconLayers, IconLink, IconRedo, IconRoute, IconRuler, IconSave, IconTrash, IconUndo, IconChecklist, IconDatabaseCheck,
  Spinner, Tooltip, cx, useBreakpoint,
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

/** Тихий индикатор: цветная точка + короткая подпись. На телефоне подпись видна только скринридеру. */
function SaveStatus({ kind, dirty, op, message, onRetry }: SaveStatusProps) {
  let tone: 'ok' | 'warn' | 'busy' | 'error' = 'ok';
  let text = 'Сохранено';
  if (kind === 'saving') {
    tone = 'busy';
    text = op === 'load' ? 'Загрузка…' : 'Сохранение…';
  } else if (kind === 'error') {
    tone = 'error';
    text = op === 'load' ? 'Не удалось загрузить' : 'Не удалось сохранить';
  } else if (dirty) {
    tone = 'warn';
    text = 'Есть изменения';
  }
  return (
    <div className={cx('ed-status', `ed-status--${tone}`)}>
      <span role="status" aria-live="polite" className="ed-status__text" title={kind === 'error' ? message : text}>
        {tone === 'busy' ? <Spinner size={14} label="" /> : tone === 'error' ? <IconError size={16} /> : <span className="ed-status__dot" aria-hidden="true" />}
        <span className="ed-status__label">{text}</span>
      </span>
      {kind === 'error' && <Button variant="danger" onClick={onRetry}>Повторить</Button>}
    </div>
  );
}

function IconMore({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="5" cy="12" r="1.75" /><circle cx="12" cy="12" r="1.75" /><circle cx="19" cy="12" r="1.75" />
    </svg>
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
  onOpenOutdoor: () => void;
  /** `dirty` — на плане есть несохранённые правки (диалогу нужно предупредить о переходе на другой этаж). */
  onOpenDataCheck: (dirty: boolean) => void;
  onShowHints: () => void;
}

export const Controls: React.FC<ControlsProps> = ({
  planId, breadcrumbs, issuesCount, showValidation, onToggleValidation,
  showRoutePreview, onToggleRoutePreview, onOpenCrossFloor, onOpenOutdoor, onOpenDataCheck, onShowHints,
}) => {
  const {
    undo, redo, clear, autoConnectRoomsToCorridor, exportForServer, loadFromServer, historyIndex, history,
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
  const dirtyRef = useRef(false);
  const deletedLocationRef = useRef(false);
  dirtyRef.current = dirty;

  // Шахта переименована (панель «Связи между этажами»): сервер переименовал и её узлы. Подхватываем имена на
  // открытом плане; если несохранённых правок не было, это не «изменения»; новую ревизию принимаем, только если она
  // выросла ровно на 1 (это наша правка, иначе следующее сохранение дало бы конфликт самому себе).
  useEffect(() => {
    const onRenamed = async (e: Event) => {
      const { id, name } = (e as CustomEvent<{ id: number; name: string }>).detail;
      const st = useEditorStore.getState();
      if (!st.points.some(p => p.shaft_id === id && p.name !== name)) return;
      const wasDirty = dirtyRef.current;
      st.renameShaftLocally(id, name);
      if (!wasDirty) setSavedSig(JSON.stringify(useEditorStore.getState().exportForServer()));
      try {
        const fresh = await loadPlanGraph(planId);
        const known = useEditorStore.getState().graphRevision;
        if (known != null && fresh.revision === known + 1) useEditorStore.getState().setGraphRevision(fresh.revision);
      } catch { /* нет связи: расхождение ревизий покажет диалог конфликта при сохранении */ }
    };
    window.addEventListener(SHAFT_RENAMED_EVENT, onRenamed);
    return () => window.removeEventListener(SHAFT_RENAMED_EVENT, onRenamed);
  }, [planId]);

  // Закрытие/перезагрузка вкладки с несохранёнными правками: без этого смена масштаба оставила бы план «съехавшим»
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e: BeforeUnloadEvent) => {
      if (deletedLocationRef.current) return;
      e.preventDefault(); e.returnValue = '';
    };
    // The deletion dialog already confirms losing these edits. Only a successful delete permits leaving.
    const deleted = () => { deletedLocationRef.current = true; };
    window.addEventListener('beforeunload', warn);
    window.addEventListener(LOCATION_DELETED_EVENT, deleted);
    return () => {
      window.removeEventListener('beforeunload', warn);
      window.removeEventListener(LOCATION_DELETED_EVENT, deleted);
    };
  }, [dirty]);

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

  const [conflict, setConflict] = useState<GraphConflictInfo | null>(null);

  const handleSave = async () => {
    setOp('save'); setKind('saving');
    try {
      const { graphRevision } = useEditorStore.getState();
      loadFromServer(await savePlanGraph(planId, exportForServer(), { baseRevision: graphRevision }));
      setSavedSig(snapshot());
      setKind('idle');
    } catch (err) {
      const c = getGraphConflict(err);
      if (c) {
        // Не ошибка: правки остаются в редакторе, дальше решает диалог.
        setConflict(c);
        setKind('idle');
        return;
      }
      setMessage((err as Error).message);
      setKind('error');
    }
  };

  /** Файл с тем, что ушло бы в PUT, плюс метаданные, чтобы правки можно было разобрать вручную. */
  const downloadMyEdits = () => {
    const st = useEditorStore.getState();
    const now = new Date();
    const p2 = (n: number) => String(n).padStart(2, '0');
    const stamp = `${now.getFullYear()}-${p2(now.getMonth() + 1)}-${p2(now.getDate())}_${p2(now.getHours())}-${p2(now.getMinutes())}`;
    const data = {
      plan_id: planId,
      title: st.floorName ?? null,
      saved_at: now.toISOString(),
      base_revision: st.graphRevision,
      ...exportForServer(),
    };
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `plan-${planId}-мои-правки-${stamp}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const conflictReload = async () => {
    loadFromServer(await loadPlanGraph(planId));
    setSavedSig(snapshot());
    setConflict(null);
  };
  const conflictDownloadAndReload = async () => {
    downloadMyEdits();
    await conflictReload();
  };
  const conflictOverwrite = async () => {
    loadFromServer(await savePlanGraph(planId, exportForServer(), { force: true }));
    setSavedSig(snapshot());
    setConflict(null);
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

  /** Вторичное действие шапки: иконка + текст; на узкой шапке остаётся иконка (подпись — в подсказке). */
  const action = (
    label: string, tip: string, icon: React.ReactNode, onClick: () => void,
    opts: { pressed?: boolean; badge?: React.ReactNode; ariaLabel?: string } = {},
  ) => (
    <Tooltip content={tip}>
      <Button
        variant={opts.pressed ? 'subtle' : 'ghost'}
        className="ed-act"
        aria-pressed={opts.pressed}
        aria-label={opts.ariaLabel ?? label}
        iconLeft={icon}
        onClick={onClick}
      >
        <span className="ed-act__label">{label}</span>
        {opts.badge}
      </Button>
    </Tooltip>
  );

  const validationBtn = action(
    'Проверка плана', 'Ошибки и пропуски на этом плане — по тому, что сейчас на экране, включая несохранённое', <IconChecklist />, onToggleValidation,
    {
      pressed: showValidation,
      ariaLabel: issuesCount > 0 ? `Проверка плана, проблем: ${issuesCount}` : 'Проверка плана',
      badge: issuesCount > 0 ? <Badge tone="danger">{issuesCount}</Badge> : undefined,
    },
  );
  const routeBtn = action('Маршрут', 'Построить маршрут между двумя точками и посмотреть его на плане', <IconRoute />, onToggleRoutePreview, { pressed: showRoutePreview });
  const crossBtn = action('Связи между этажами', 'Лестницы и лифты, соединяющие этажи', <IconLayers />, onOpenCrossFloor);
  const outdoorBtn = action('Уличные переходы', 'Расстояния между выходами для маршрутов по улице', <IconRuler />, onOpenOutdoor);

  return (
    <header className="ed-head">
      <div className="ed-head__row">
        <Button
          variant="ghost"
          className="ed-head__back"
          iconLeft={<IconBack />}
          onClick={() => {
            if (dirty && !window.confirm('Есть несохранённые изменения. Выйти без сохранения?')) return;
            window.location.href = `?view=select&floor_id=${planId}`;
          }}
          title="Вернуться к выбору этажа"
        >
          Назад
        </Button>

        <div className="ed-head__crumbs">{breadcrumbs}</div>

        <SaveStatus kind={kind} dirty={dirty} op={op} message={message} onRetry={op === 'load' ? handleLoad : handleSave} />

        <span className="ed-head__break" aria-hidden="true" />

        <div className="ed-head__group" role="group" aria-label="История изменений">
          <IconButton label={`Отменить (${MOD}+Z)`} icon={<IconUndo />} onClick={undo} disabled={!canUndo} />
          <IconButton label={`Повторить (${MOD}+Shift+Z)`} icon={<IconRedo />} onClick={redo} disabled={!canRedo} />
        </div>

        <span className="ed-head__sep" aria-hidden="true" />

        <div className="ed-head__group" role="toolbar" aria-label="Действия с планом">
          {validationBtn}
          {wide && routeBtn}
          {wide && crossBtn}
          {bp === 'desktop' && outdoorBtn}
          <PopoverMenu label="Ещё" menuLabel="Ещё" icon={<IconMore />} iconOnly variant="ghost" align="end">
            {!wide && (
              <>
                <MenuItem icon={<IconRoute size={20} />} onSelect={onToggleRoutePreview}>
                  {showRoutePreview ? 'Закрыть проверку маршрута' : 'Проверить маршрут'}
                </MenuItem>
                <MenuItem icon={<IconLayers size={20} />} onSelect={onOpenCrossFloor}>Связи между этажами</MenuItem>
                <MenuSeparator />
              </>
            )}
            {bp !== 'desktop' && <MenuItem icon={<IconRuler size={20} />} onSelect={onOpenOutdoor}>Уличные переходы</MenuItem>}
            <MenuItem icon={<IconDatabaseCheck size={20} />} onSelect={() => onOpenDataCheck(dirty)}>Проверка данных</MenuItem>
            <MenuItem icon={<IconLink size={20} />} onSelect={autoConnectRoomsToCorridor}>Соединить комнаты с коридором</MenuItem>
            <MenuItem icon={<IconInfo size={20} />} onSelect={() => setShowInfo(true)}>Сведения о плане</MenuItem>
            <MenuItem icon={<IconHelp size={20} />} onSelect={onShowHints}>Показать подсказки по управлению</MenuItem>
            <MenuItem icon={<IconDownload size={20} />} onSelect={handleLoad}>Загрузить сохранённый план</MenuItem>
            <MenuSeparator />
            <MenuItem icon={<IconTrash size={20} />} danger onSelect={handleClear}>Очистить план</MenuItem>
          </PopoverMenu>
        </div>

        <Button
          variant="primary"
          className="ed-head__save"
          iconLeft={<IconSave />}
          loading={saving && op === 'save'}
          disabled={saving}
          onClick={handleSave}
          title={`Сохранить план на сервере (план №${planId})`}
        >
          Сохранить
        </Button>
      </div>

      <GraphConflictDialog
        conflict={conflict}
        onDownloadAndReload={conflictDownloadAndReload}
        onReload={conflictReload}
        onOverwrite={conflictOverwrite}
        onCancel={() => setConflict(null)}
      />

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
