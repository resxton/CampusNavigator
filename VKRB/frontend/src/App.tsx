import React, { useCallback, useEffect, useRef, useState } from 'react';
import './components/editor.css';
import { useEditorStore } from './store/editorStore';
import { SVGCanvas } from './components/SVGCanvas';
import { ModeSelector, ModeHint } from './components/ModeSelector';
import { Controls } from './components/Controls';
import { ImageUpload } from './components/ImageUpload';
import { Settings } from './components/Settings';
import { Breadcrumbs } from './components/Breadcrumbs';
import { getOrCreateFloorPlan, loadPlanGraph, getPlansTree, findBreadcrumb, Breadcrumb, TreeCampus } from './api';
import { PolygonBindDialog } from './components/PolygonBindDialog';
import { PolygonEditDialog } from './components/PolygonEditDialog';
import { LandingPage } from './components/LandingPage';
import { CrossFloorPanel } from './components/CrossFloorPanel';
import { OutdoorLinksPanel } from './components/OutdoorLinksPanel';
import { RoutePreviewPanel } from './components/RoutePreviewPanel';
import { NodeEditPanel } from './components/NodeEditPanel';
import { DataCheckPanel } from './components/DataCheckPanel';
import { ValidationPanel, countValidationIssues } from './components/ValidationPanel';
import { Point } from './types';
import {
  Alert, Button, Drawer, IconChevronRight, IconClose, IconFit, IconMinus, IconPlus, IconSettings,
  IconButton, Kbd, Panel, Spinner, Skeleton, useBreakpoint,
} from './ui';

const params = new URLSearchParams(window.location.search);
const FLOOR_ID    = Number(params.get('floor_id'))  || null;
const PLAN_ID     = Number(params.get('plan_id'))   || null;
const VIEW_SELECT = params.get('view') === 'select';

const HINT_KEY = 'vkrb.editor.controlsHintDismissed';
function readHintVisible(): boolean {
  try { return localStorage.getItem(HINT_KEY) !== '1'; } catch { return true; }
}
function writeHintVisible(visible: boolean) {
  try {
    if (visible) localStorage.removeItem(HINT_KEY); else localStorage.setItem(HINT_KEY, '1');
  } catch { /* localStorage недоступен — подсказка просто не запоминается */ }
}

function App() {
  const { loadFromServer, setFloorName, setPlanId: setStorePlanId, points, connections, polygons, realWidth, realHeight, resolution } = useEditorStore();
  const issuesCount = countValidationIssues(points, connections, polygons);

  const [planId, setPlanId]           = useState<number | null>(PLAN_ID);
  const [breadcrumbs, setBreadcrumbs] = useState<Breadcrumb[]>([]);
  const [tree, setTree]               = useState<TreeCampus[]>([]);
  const [showCrossFloor, setShowCrossFloor] = useState(false);
  const [showOutdoor, setShowOutdoor] = useState(false);
  const [showRoutePreview, setShowRoutePreview] = useState(false);
  const [showValidation, setShowValidation] = useState(false);
  const [dataCheck, setDataCheck] = useState<{ dirty: boolean } | null>(null);
  const [routeOverlay, setRouteOverlay] = useState<any>(null);
  const [editingNode, setEditingNode] = useState<Point | null>(null);
  const [showRightPanel, setShowRightPanel] = useState(true);
  const [inspectorDrawer, setInspectorDrawer] = useState(false);
  const [showHint, setShowHint] = useState(readHintVisible);
  const bp = useBreakpoint();
  const isDesktop = bp === 'desktop';
  const canvasRef = useRef<HTMLElement>(null);

  // Pan / zoom state
  const [pan, setPan]     = useState({ x: 20, y: 20 });
  const [zoom, setZoom]   = useState(1);
  const [altHeld, setAltHeld] = useState(false);
  const isPanning  = useRef(false);
  const panOrigin  = useRef({ mx: 0, my: 0, px: 0, py: 0 });
  const ZOOM_MIN = 0.1;
  const ZOOM_MAX = 4;

  useEffect(() => {
    const down = (e: KeyboardEvent) => { if (e.key === 'Alt') { e.preventDefault(); setAltHeld(true); } };
    const up   = (e: KeyboardEvent) => { if (e.key === 'Alt') { setAltHeld(false); isPanning.current = false; } };
    window.addEventListener('keydown', down);
    window.addEventListener('keyup',   up);
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); };
  }, []);

  const [error,   setError]   = useState<string | null>(null);
  const [loading, setLoading] = useState(FLOOR_ID !== null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!FLOOR_ID) return;
    (async () => {
      try {
        const [meta, treeData] = await Promise.all([
          getOrCreateFloorPlan(FLOOR_ID),
          getPlansTree(),
        ]);
        setPlanId(meta.id);
        setStorePlanId(meta.id);
        setFloorName(meta.title);
        setTree(treeData as unknown as TreeCampus[]);
        const crumbs = findBreadcrumb(treeData, FLOOR_ID);
        if (crumbs) setBreadcrumbs(crumbs);
        const graph = await loadPlanGraph(meta.id);
        loadFromServer(graph);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setLoading(false);
      }
    })();
  }, [attempt]); // eslint-disable-line react-hooks/exhaustive-deps

  const retryLoad = () => { setError(null); setLoading(true); setAttempt(a => a + 1); };

  const dismissHint = () => { setShowHint(false); writeHintVisible(false); };
  const revealHint = useCallback(() => { setShowHint(true); writeHintVisible(true); }, []);

  // Вписать план в видимую область холста (без увеличения выше 100%: мелкие планы не растягиваем).
  const fitView = useCallback(() => {
    const rect = canvasRef.current?.getBoundingClientRect();
    const w = realWidth * resolution;
    const h = realHeight * resolution;
    if (!rect || !rect.width || !rect.height || !w || !h) return;
    const pad = 24;
    const z = Math.max(ZOOM_MIN, Math.min(1, (rect.width - pad * 2) / w, (rect.height - pad * 2) / h));
    setZoom(z);
    setPan({ x: (rect.width - w * z) / 2, y: (rect.height - h * z) / 2 });
  }, [realWidth, realHeight, resolution]);

  // При первой загрузке плана вписываем его в экран, а не показываем 100% с обрезом.
  const fittedRef = useRef(false);
  const ready = !loading && !error && !!planId && !VIEW_SELECT;
  useEffect(() => {
    if (!ready || fittedRef.current) return;
    fittedRef.current = true;
    fitView();
  }, [ready, fitView]);

  const centerOn = (t: { x: number; y: number }) => {
    // pan/zoom transform: screen-inside-main = pan + svgCoord * zoom.
    // Центр видимой области холста берём из его реальных размеров.
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    setPan({ x: rect.width / 2 - t.x * zoom, y: rect.height / 2 - t.y * zoom });
  };

  // ── Render ───────────────────────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="ed-state" role="status" aria-live="polite">
        <Spinner size={28} label="" />
        <h1 className="ed-state__title">Загружаем план этажа…</h1>
        <div className="ed-state__skeleton" aria-hidden="true">
          <Skeleton height={14} width="100%" />
          <Skeleton height={14} width="72%" />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="ed-state">
        <Alert
          tone="danger"
          title="Не удалось загрузить план этажа"
          actions={
            <>
              <Button variant="primary" onClick={retryLoad}>Повторить</Button>
              <Button variant="secondary" onClick={() => { window.location.href = FLOOR_ID ? `?view=select&floor_id=${FLOOR_ID}` : '?view=select'; }}>
                Назад к выбору этажа
              </Button>
            </>
          }
        >
          Проверьте подключение к интернету и попробуйте ещё раз. Подробности: {error}
        </Alert>
      </div>
    );
  }

  if (!planId || VIEW_SELECT) {
    return <LandingPage />;
  }

  const inspectorContent = (
    <>
      <ImageUpload planId={planId} />
      <Settings />
    </>
  );

  const zoomOut = () => setZoom(Math.max(ZOOM_MIN, zoom / 1.2));
  const zoomIn  = () => setZoom(Math.min(ZOOM_MAX, zoom * 1.2));

  return (
    <div className="ed">

      <Controls
        planId={planId}
        breadcrumbs={<Breadcrumbs breadcrumbs={breadcrumbs} tree={tree} onChange={setBreadcrumbs} />}
        issuesCount={issuesCount}
        showValidation={showValidation}
        onToggleValidation={() => setShowValidation(v => !v)}
        showRoutePreview={showRoutePreview}
        onToggleRoutePreview={() => setShowRoutePreview(v => !v)}
        onOpenCrossFloor={() => setShowCrossFloor(true)}
        onOpenOutdoor={() => setShowOutdoor(true)}
        onOpenDataCheck={(dirty) => setDataCheck({ dirty })}
        onShowHints={revealHint}
      />

      <div className="ed-body">

        <aside className="ed-tools" aria-label="Режимы редактора">
          <ModeSelector />
        </aside>

        <PolygonBindDialog />
        <PolygonEditDialog />
        {showCrossFloor && <CrossFloorPanel onClose={() => setShowCrossFloor(false)} />}
        {showOutdoor && <OutdoorLinksPanel onClose={() => setShowOutdoor(false)} />}
        {showRoutePreview && planId && (
          <RoutePreviewPanel
            currentPlanId={planId}
            onRouteChange={setRouteOverlay}
            onClose={() => { setShowRoutePreview(false); setRouteOverlay(null); }}
          />
        )}
        <DataCheckPanel open={dataCheck !== null} dirty={dataCheck?.dirty ?? false} onClose={() => setDataCheck(null)} />
        {showValidation && (
          <ValidationPanel
            onClose={() => setShowValidation(false)}
            onFocus={centerOn}
          />
        )}

        <div className="ed-stage">
          <ModeHint />

          {/* Canvas area */}
          <main
            ref={canvasRef}
            className="ed-canvas"
            aria-label="План этажа"
            style={{ cursor: altHeld ? 'grab' : undefined }}
            onMouseDown={e => {
              if (!e.altKey) return;
              e.preventDefault();
              isPanning.current = true;
              panOrigin.current = { mx: e.clientX, my: e.clientY, px: pan.x, py: pan.y };
            }}
            onMouseMove={e => {
              if (!isPanning.current) return;
              setPan({
                x: panOrigin.current.px + (e.clientX - panOrigin.current.mx),
                y: panOrigin.current.py + (e.clientY - panOrigin.current.my),
              });
            }}
            onMouseUp={() => { isPanning.current = false; }}
            onMouseLeave={() => { isPanning.current = false; }}
            onWheel={e => {
              // Plain wheel scroll = scroll page; Ctrl/Cmd + wheel = zoom to cursor.
              if (!e.ctrlKey && !e.metaKey) return;
              e.preventDefault();
              const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
              const cursorX = e.clientX - rect.left;
              const cursorY = e.clientY - rect.top;
              const factor = e.deltaY < 0 ? 1.1 : 1 / 1.1;
              const newZoom = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, zoom * factor));
              if (newZoom === zoom) return;
              // Keep the world point under the cursor fixed:
              //   worldUnderCursor = (cursor - pan) / zoom
              //   pan' = cursor - worldUnderCursor * newZoom
              const worldX = (cursorX - pan.x) / zoom;
              const worldY = (cursorY - pan.y) / zoom;
              setPan({ x: cursorX - worldX * newZoom, y: cursorY - worldY * newZoom });
              setZoom(newZoom);
            }}
          >
            <div
              className="ed-canvas__world"
              style={{
                transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
                pointerEvents: altHeld ? 'none' : 'auto',
              }}
            >
              <SVGCanvas routeOverlay={routeOverlay} onNodeEdit={setEditingNode} zoom={zoom} />
              {editingNode && (
                <NodeEditPanel point={editingNode} onClose={() => setEditingNode(null)} />
              )}
            </div>

            {/* Inspector toggle */}
            {(!isDesktop || !showRightPanel) && (
              <Button
                className="ed-canvas__inspector-btn"
                iconLeft={<IconSettings />}
                onClick={() => (isDesktop ? setShowRightPanel(true) : setInspectorDrawer(true))}
              >
                Панель плана
              </Button>
            )}

            {/* Controls hint */}
            {showHint && (
              <div className="ed-canvas__hint" role="note">
                <div className="ed-canvas__hint-text">
                  <span><Kbd>Alt</Kbd> + перетаскивание — двигать план</span>
                  <span><Kbd>Ctrl</Kbd> / <Kbd>⌘</Kbd> + колесо — масштаб</span>
                </div>
                <IconButton label="Закрыть подсказку" icon={<IconClose />} onClick={dismissHint} tooltipSide="top" />
              </div>
            )}

            {/* Zoom controls */}
            <div className="ed-zoom" role="group" aria-label="Масштаб плана">
              <IconButton label="Уменьшить" icon={<IconMinus />} onClick={zoomOut} tooltipSide="top" />
              <span className="ed-zoom__value" aria-live="polite">{Math.round(zoom * 100)}%</span>
              <IconButton label="Увеличить" icon={<IconPlus />} onClick={zoomIn} tooltipSide="top" />
              <span className="ed-zoom__sep" aria-hidden="true" />
              <Button variant="ghost" iconLeft={<IconFit />} onClick={fitView} aria-label="Вписать в экран" title="Вписать план в экран">
                Вписать
              </Button>
            </div>
          </main>
        </div>

        {/* Right panel (desktop) */}
        {isDesktop && showRightPanel && (
          <aside className="ed-inspector" aria-label="Панель плана">
            <Panel
              title="Панель плана"
              actions={
                <Button variant="ghost" iconLeft={<IconChevronRight />} onClick={() => setShowRightPanel(false)}>
                  Скрыть
                </Button>
              }
            >
              {inspectorContent}
            </Panel>
          </aside>
        )}
      </div>

      {/* Right panel (compact / tablet / phone) */}
      {!isDesktop && (
        <Drawer open={inspectorDrawer} onClose={() => setInspectorDrawer(false)} title="Панель плана">
          <div className="ed-drawer-body">{inspectorContent}</div>
        </Drawer>
      )}
    </div>
  );
}

export default App;
