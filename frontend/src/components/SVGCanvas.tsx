import React, { memo, useCallback, useDeferredValue, useRef, useState, useEffect, useMemo } from 'react';
import { useEditorStore } from '../store/editorStore';
import { Point } from '../types';
import { nameKey, suggestNodeName } from '../utils';
import { RouteOverlay } from './RoutePreviewPanel';
import { NavNode } from './NavNode';
import { Anchored, LabelChip, markerScale, labelScale, textWidth, CHIP_H, CHIP_PAD_X } from './canvasMarkers';
import { IconCheck } from '../ui/icons';
import { CANVAS_COLORS, CANVAS_VIEW, polygonFillOpacity, themedSetting } from '../constants';
import './canvas.css';

interface SVGCanvasProps {
  routeOverlay?: RouteOverlay | null;
  onNodeEdit?: (point: Point) => void;
  /** Текущий масштаб холста (App применяет его CSS-transform'ом к обёртке). */
  zoom?: number;
}

export const SVGCanvas: React.FC<SVGCanvasProps> = ({ routeOverlay, onNodeEdit, zoom: zoomProp = 1 }) => {
  const svgRef = useRef<SVGSVGElement>(null);
  const store = useEditorStore();
  const {
    points,
    connections,
    polygons,
    polygonPoints,
    previewPoint,
    selectedPoints,
    measurementSegments,
    mode,
    settings,
    image,
    realWidth,
    realHeight,
    resolution,
    nodeTypeToCreate,
    floorName,
    addPoint,
    setPreviewPoint,
    addPolygonPoint,
    finishPolygon,
    removePoint,
    removePolygon,
    addConnection,
    removeConnection,
    addWaypoint,
    moveWaypoint,
    removeWaypoint,
    movePoint,
    movePolygonVertex,
    setSelectedPoints,
    setEditingPolygonIndex,
    addMeasurementSegment,
    bindingPolygonIndex,
    setBindingPolygonIndex,
    toggleEntryNode,
    autoConnectCorridor,
    autoLinkCorridorToNonCorridor,
    lastCorridorNodeId,
    setLastCorridorNodeId,
  } = store;

  // Размеры в экранных px; маркеры и подписи компенсируют zoom (см. canvasMarkers)
  const pinR      = Math.max(settings.pointRadius, CANVAS_VIEW.PIN_RADIUS);
  const vertexR   = Math.max(settings.polygonVertexRadius * 0.75, CANVAS_VIEW.VERTEX_RADIUS);
  const lineW     = Math.max(settings.lineWidth, CANVAS_VIEW.EDGE_WIDTH);
  const lineColor = themedSetting('lineColor', settings.lineColor);
  const polyFill  = themedSetting('polygonFillColor', settings.polygonFillColor);
  const polyStroke = themedSetting('polygonStrokeColor', settings.polygonStrokeColor);
  const vertexColor = themedSetting('polygonVertexColor', settings.polygonVertexColor);
  const nodeDefaultColor = themedSetting('pointColor', settings.pointColor);
  // Токенные значения берутся из CSS-классов (canvas.css); пользовательские — инлайном
  const customLine   = lineColor.startsWith('var(') ? undefined : lineColor;
  const customFill   = polyFill.startsWith('var(') ? undefined : polyFill;
  const customStroke = polyStroke.startsWith('var(') ? undefined : polyStroke;
  const customVertex = vertexColor.startsWith('var(') ? undefined : vertexColor;
  const polyFillOpacity = polygonFillOpacity(!customFill, settings.polygonOpacity);

  const CLOSE_SNAP_RADIUS = 12;
  const DRAG_THRESHOLD = 4; // px — minimum movement to treat as drag, not click

  // Edit mode drag state — nav-nodes
  const [draggingId, setDraggingId] = useState<string | null>(null);
  // Edit mode drag state — polygon vertices
  const [draggingVertex, setDraggingVertex] = useState<{ polyIdx: number; vtxIdx: number } | null>(null);
  const draggingVertexRef = useRef<{ polyIdx: number; vtxIdx: number } | null>(null);
  const draggingWaypointRef = useRef<{ fromId: string; toId: string; index: number } | null>(null);
  const isDragging = useRef(false);
  const dragOrigin = useRef<{ x: number; y: number } | null>(null);

  // Measure mode: first click anchor
  const [measureStart, setMeasureStart] = useState<{ x: number; y: number } | null>(null);

  // Polygon mode: snap-to-close indicator
  const [isNearFirst, setIsNearFirst] = useState(false);

  const svgWidth  = realWidth  * resolution;
  const svgHeight = realHeight * resolution;

  useEffect(() => {
    setDraggingId(null);
    isDragging.current = false;
    if (mode !== 'connect') setSelectedPoints([]);
    if (mode !== 'measure') setMeasureStart(null);
    if (mode !== 'polygon') setIsNearFirst(false);
    if (mode !== 'bind') setBindingPolygonIndex(null);
  }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- Coordinate helpers ----

  const getSVGCoords = (e: React.MouseEvent): { x: number; y: number } => {
    if (!svgRef.current) return { x: 0, y: 0 };
    // Using getBoundingClientRect rather than getScreenCTM — bbox reliably includes
    // every CSS transform applied to ancestors (pan translate, zoom scale).
    const rect = svgRef.current.getBoundingClientRect();
    const sx = rect.width  > 0 ? svgWidth  / rect.width  : 1;
    const sy = rect.height > 0 ? svgHeight / rect.height : 1;
    return {
      x: (e.clientX - rect.left) * sx,
      y: (e.clientY - rect.top)  * sy,
    };
  };

  // ---- SVG-level handlers ----

  const handleSVGClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!svgRef.current || isDragging.current) return;
    const { x, y } = getSVGCoords(e);

    if (mode === 'bind') {
      setBindingPolygonIndex(null);
      return;
    }
    if (mode === 'create') {
      const suggested = suggestNodeName(nodeTypeToCreate, points, floorName);
      let name = suggested;
      const autoCorridorMode = autoConnectCorridor && nodeTypeToCreate === 'corridor';
      if (settings.askNames && !autoCorridorMode) {
        const result = prompt('Введите название точки:', suggested);
        if (result === null) return;
        name = result;
      }
      // Одинаковые названия точек одного типа на плане — ошибка (их ловит «Проверка плана»); сначала спрашиваем.
      // Комнаты и переходы не проверяем: у комнаты несколько входов с одним названием — норма, у перехода имя общее.
      if (name.trim() && !['room', 'passage'].includes(nodeTypeToCreate)
          && points.some(p => p.node_type === nodeTypeToCreate && nameKey(p.name) === nameKey(name))
          && !window.confirm(`Точка «${name.trim()}» уже есть на этом плане. Создать ещё одну с таким же названием?`)) return;
      addPoint({ x, y, name, node_type: nodeTypeToCreate });
      if (name && nodeTypeToCreate === 'passage') {
        finishPolygon([], name);
      }
      if (autoConnectCorridor && nodeTypeToCreate === 'corridor') {
        // getState() needed: addPoint is batched by React, so the closure's `points`
        // doesn't yet contain the just-added node.
        const newPoints = useEditorStore.getState().points;
        const newNode = newPoints[newPoints.length - 1];
        if (lastCorridorNodeId) {
          addConnection(lastCorridorNodeId, newNode.id);
        }
        setLastCorridorNodeId(newNode.id);
      }
      if (autoLinkCorridorToNonCorridor && nodeTypeToCreate === 'corridor') {
        const newPoints = useEditorStore.getState().points;
        const newNode = newPoints[newPoints.length - 1];
        const nonCorridors = newPoints.filter(
          p => p.id !== newNode.id && p.node_type !== 'corridor'
        );
        if (nonCorridors.length > 0) {
          let nearest = nonCorridors[0];
          let nearestDist = Math.hypot(nearest.x - newNode.x, nearest.y - newNode.y);
          for (let i = 1; i < nonCorridors.length; i++) {
            const p = nonCorridors[i];
            const d = Math.hypot(p.x - newNode.x, p.y - newNode.y);
            if (d < nearestDist) { nearest = p; nearestDist = d; }
          }
          addConnection(newNode.id, nearest.id);
        }
      }
    } else if (mode === 'polygon') {
      if (isNearFirst && polygonPoints.length >= 3) {
        let name = '';
        if (settings.askNames) {
          const result = prompt('Название полигона:');
          if (result === null) return;
          name = result;
        }
        finishPolygon(polygonPoints, name);
        setIsNearFirst(false);
      } else {
        addPolygonPoint({ x, y });
      }
    } else if (mode === 'connect') {
      setSelectedPoints([]);
    } else if (mode === 'measure') {
      if (!measureStart) {
        setMeasureStart({ x, y });
      } else {
        addMeasurementSegment(measureStart, { x, y });
        setMeasureStart(null);
      }
    }
  };

  const handleSVGMouseMove = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!svgRef.current) return;
    const { x, y } = getSVGCoords(e);

    if (mode === 'create' || mode === 'polygon' || mode === 'measure') {
      setPreviewPoint({ x, y });
    }

    if (draggingId !== null && mode === 'edit') {
      const origin = dragOrigin.current;
      if (origin && Math.hypot(x - origin.x, y - origin.y) >= DRAG_THRESHOLD) {
        isDragging.current = true;
        movePoint(draggingId, { x, y });
      }
    }

    if (draggingVertexRef.current !== null && mode === 'edit') {
      isDragging.current = true;
      movePolygonVertex(draggingVertexRef.current.polyIdx, draggingVertexRef.current.vtxIdx, { x, y });
    }

    if (draggingWaypointRef.current !== null && mode === 'edit') {
      isDragging.current = true;
      const { fromId, toId, index } = draggingWaypointRef.current;
      moveWaypoint(fromId, toId, index, { x, y });
    }

    if (mode === 'polygon' && polygonPoints.length >= 3) {
      const first = polygonPoints[0];
      setIsNearFirst(Math.hypot(x - first.x, y - first.y) <= CLOSE_SNAP_RADIUS);
    } else {
      setIsNearFirst(false);
    }
  };

  const stopDrag = () => {
    if (draggingId !== null || draggingVertexRef.current !== null || draggingWaypointRef.current !== null) {
      store.saveHistory();
      setDraggingId(null);
      setDraggingVertex(null);
      draggingVertexRef.current = null;
      draggingWaypointRef.current = null;
      setTimeout(() => { isDragging.current = false; }, 0);
    }
  };

  // ---- Point handlers ----

  const handleSVGMouseDown = (e: React.MouseEvent<SVGSVGElement>) => {
    if (mode !== 'edit') return;
    const { x, y } = getSVGCoords(e);
    const HIT = hitWorld;
    // 1. Polygon vertices
    for (let pi = 0; pi < polygons.length; pi++) {
      const poly = polygons[pi];
      for (let vi = 0; vi < poly.points.length; vi++) {
        const pt = poly.points[vi];
        if (Math.hypot(x - pt.x, y - pt.y) <= HIT) {
          isDragging.current = false;
          dragOrigin.current = { x, y };
          draggingVertexRef.current = { polyIdx: pi, vtxIdx: vi };
          setDraggingVertex({ polyIdx: pi, vtxIdx: vi });
          return;
        }
      }
    }
    // 2. Edge waypoints — Shift+click removes, plain click starts drag
    const WP_HIT = hitWorld;
    for (const conn of connections) {
      const wps = conn.waypoints ?? [];
      for (let wi = 0; wi < wps.length; wi++) {
        const w = wps[wi];
        if (Math.hypot(x - w.x, y - w.y) <= WP_HIT) {
          if (e.shiftKey) {
            removeWaypoint(conn.from_id, conn.to_id, wi);
            return;
          }
          isDragging.current = false;
          dragOrigin.current = { x, y };
          draggingWaypointRef.current = { fromId: conn.from_id, toId: conn.to_id, index: wi };
          return;
        }
      }
    }
  };

  const handlePointMouseDown = (e: React.MouseEvent, id: string) => {
    if (mode !== 'edit') return;
    e.stopPropagation();
    isDragging.current = false;
    dragOrigin.current = getSVGCoords(e);
    setDraggingId(id);
  };

  const handlePointClick = (e: React.MouseEvent, point: Point) => {
    e.stopPropagation();
    if (isDragging.current) return;

    if (mode === 'bind') {
      const bindable = point.node_type !== 'corridor' && point.node_type !== 'passage';
      if (bindingPolygonIndex !== null && bindable) {
        toggleEntryNode(bindingPolygonIndex, point.id);
      }
      return;
    }
    if (mode === 'edit') {
      onNodeEdit?.(point);
      return;
    } else if (mode === 'delete') {
      removePoint(point.id);
    } else if (mode === 'connect') {
      if (selectedPoints.length === 0) {
        setSelectedPoints([point.id]);
      } else if (selectedPoints[0] === point.id) {
        setSelectedPoints([]);
      } else {
        // Toggle: second click on an already-connected pair removes the edge,
        // on an unconnected pair adds it. addConnection deduplicates internally.
        const from_id = selectedPoints[0];
        const to_id   = point.id;
        const alreadyConnected = connections.some(
          c => (c.from_id === from_id && c.to_id === to_id) ||
               (c.from_id === to_id   && c.to_id === from_id)
        );
        alreadyConnected ? removeConnection(from_id, to_id) : addConnection(from_id, to_id);
        setSelectedPoints([]);
      }
    }
  };

  // ---- Connection handlers ----

  // Squared distance from point P to segment AB.
  const distSqToSegment = (p: { x: number; y: number }, a: { x: number; y: number }, b: { x: number; y: number }) => {
    const dx = b.x - a.x, dy = b.y - a.y;
    const len2 = dx * dx + dy * dy;
    if (len2 === 0) return (p.x - a.x) ** 2 + (p.y - a.y) ** 2;
    let t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2;
    t = Math.max(0, Math.min(1, t));
    const px = a.x + t * dx, py = a.y + t * dy;
    return (p.x - px) ** 2 + (p.y - py) ** 2;
  };

  const handleConnectionClick = (
    e: React.MouseEvent,
    from_id: string,
    to_id: string,
    allPts?: { x: number; y: number }[],
  ) => {
    e.stopPropagation();
    if (mode === 'delete') {
      removeConnection(from_id, to_id);
      return;
    }
    if (mode === 'edit' && allPts && allPts.length >= 2) {
      // Find which segment of the polyline was clicked; insert a waypoint at that position.
      const { x, y } = getSVGCoords(e);
      let bestIdx = 0;
      let bestDist = Infinity;
      for (let i = 0; i < allPts.length - 1; i++) {
        const d = distSqToSegment({ x, y }, allPts[i], allPts[i + 1]);
        if (d < bestDist) { bestDist = d; bestIdx = i; }
      }
      addWaypoint(from_id, to_id, bestIdx, { x, y });
    }
  };

  // ---- Polygon handlers ----

  const handlePolygonClick = (e: React.MouseEvent, index: number) => {
    e.stopPropagation();
    if (mode === 'bind') {
      setBindingPolygonIndex(bindingPolygonIndex === index ? null : index);
    } else if (mode === 'edit') {
      setEditingPolygonIndex(index);
    } else if (mode === 'delete') {
      removePolygon(index);
    }
  };

  // ---- Cursor ----

  const svgCursor =
    mode === 'polygon' && isNearFirst ? 'pointer' :
    mode === 'create' || mode === 'polygon' || mode === 'measure' ? 'crosshair' :
    mode === 'edit' && draggingId !== null ? 'grabbing' :
    mode === 'bind' ? 'pointer' :
    mode === 'delete' ? 'default' :
    'default';

  // ---- Distance helper ----

  const pxToMeters = (from: { x: number; y: number }, to: { x: number; y: number }) =>
    (Math.hypot(to.x - from.x, to.y - from.y) / resolution).toFixed(2);

  // ---- Экранный масштаб приходит пропсом из App.tsx (без опроса геометрии каждый кадр) ----
  // Квантуем масштаб, чтобы мелкие колебания не перерисовывали все маркеры.
  const zoom = Math.max(0.01, Math.round(zoomProp * 200) / 200);
  const [hoverNodeId, setHoverNodeId] = useState<string | null>(null);
  const [hoverPoly, setHoverPoly] = useState<number | null>(null);

  const km = markerScale(zoom);
  const kl = labelScale(zoom);
  // «Экранные» px → мировые
  const px = (n: number) => n / zoom;
  // Зона попадания вершин/изломов (логика hit-test — в мировых координатах)
  const hitWorld = Math.max(CANVAS_VIEW.HIT / zoom, 5);

  // Раскладка подписей — O(n²) по узлам; при перетаскивании считается с низким приоритетом и не задерживает кадры.
  const layoutPoints = useDeferredValue(points);
  const layoutPolygons = useDeferredValue(polygons);
  const layout = useMemo(
    () => computeLabelLayout({ points: layoutPoints, polygons: layoutPolygons, zoom, km, kl, pinR, showNodeLabels: settings.askNames, bounds: { w: svgWidth * zoom, h: svgHeight * zoom } }),
    [layoutPoints, layoutPolygons, zoom, km, kl, pinR, settings.askNames, svgWidth, svgHeight],
  );

  // Поиск точки по id за O(1) (раньше points.find на каждое ребро и привязку: O(рёбра × узлы) на кадр).
  const pointById = useMemo(() => new Map(points.map(p => [p.id, p])), [points]);
  // Коридоры рисуются под типизированными пинами; порядок пересчитывается только при смене points.
  const sortedPoints = useMemo(
    () => [...points].sort((a, b) => Number(a.node_type !== 'corridor') - Number(b.node_type !== 'corridor')),
    [points],
  );

  // Обработчики узлов стабильны между кадрами (читают актуальные значения через ref) — иначе NavNode не мемоизировать.
  const pointHandlers = useRef({ click: handlePointClick, down: handlePointMouseDown });
  pointHandlers.current = { click: handlePointClick, down: handlePointMouseDown };
  const onPointClick = useCallback((e: React.MouseEvent, p: Point) => pointHandlers.current.click(e, p), []);
  const onPointMouseDown = useCallback((e: React.MouseEvent, id: string) => pointHandlers.current.down(e, id), []);
  const onHoverChange = useCallback(
    (id: string, h: boolean) => setHoverNodeId((cur) => (h ? id : cur === id ? null : cur)),
    [],
  );
  const edgeHandler = useRef(handleConnectionClick);
  edgeHandler.current = handleConnectionClick;
  const onEdgeClick = useCallback(
    (e: React.MouseEvent, fromId: string, toId: string, pts: { x: number; y: number }[]) => edgeHandler.current(e, fromId, toId, pts),
    [],
  );

  const ghostType = nodeTypeToCreate;

  return (
    <svg
      ref={svgRef}
      className="cv-root"
      width={svgWidth}
      height={svgHeight}
      viewBox={`0 0 ${svgWidth} ${svgHeight}`}
      onClick={handleSVGClick}
      onMouseDown={handleSVGMouseDown}
      onMouseMove={handleSVGMouseMove}
      onMouseUp={stopDrag}
      onMouseLeave={stopDrag}
      style={{
        width: svgWidth,
        height: svgHeight,
        flexShrink: 0,
        border: '1px solid var(--color-border-strong)',
        background: 'var(--color-surface)',
        cursor: svgCursor,
        display: 'block',
        borderRadius: 'var(--radius-sm)',
        boxShadow: 'var(--shadow-1)',
        ['--cv-zoom' as string]: zoom,
      }}
      xmlns="http://www.w3.org/2000/svg"
    >
      {/* Background image */}
      {image && (
        <image
          href={image}
          x={0} y={0}
          width={svgWidth} height={svgHeight}
          preserveAspectRatio="none"
        />
      )}

      {/* Polygons */}
      {polygons.map((poly, idx) => {
        const deletable    = mode === 'delete';
        const editable     = mode === 'edit';
        const bindSelected = mode === 'bind' && bindingPolygonIndex === idx;
        const bindable     = mode === 'bind';
        const live         = deletable || editable || bindable;
        const hovered      = hoverPoly === idx;
        const stroke = deletable ? CANVAS_COLORS.DELETE
          : bindSelected ? CANVAS_COLORS.BIND_ACTIVE
          : customStroke;
        const fill = bindSelected ? CANVAS_COLORS.BIND_ACTIVE : deletable ? CANVAS_COLORS.DELETE : customFill;
        const fillOp = bindSelected ? Math.max(polyFillOpacity, 0.18)
          : deletable ? (hovered ? 0.14 : 0.05)
          : hovered ? Math.min(polyFillOpacity + 0.08, 0.3) : polyFillOpacity;
        return (
          <polygon
            key={`poly-${idx}`}
            points={poly.points.map(p => `${p.x},${p.y}`).join(' ')}
            className={live ? 'cv-poly cv-poly--live' : 'cv-poly'}
            strokeWidth={px(bindSelected ? 2.5 : hovered ? 2 : CANVAS_VIEW.POLYGON_STROKE)}
            strokeDasharray={deletable ? `${px(6)} ${px(4)}` : undefined}
            fillOpacity={fillOp}
            style={{ fill, stroke }}
            onClick={(e) => handlePolygonClick(e, idx)}
            onMouseEnter={() => setHoverPoly(idx)}
            onMouseLeave={() => setHoverPoly((cur) => (cur === idx ? null : cur))}
          />
        );
      })}

      {/* Connections */}
      {connections.map((conn) => {
        const from = pointById.get(conn.from_id);
        const to   = pointById.get(conn.to_id);
        if (!from || !to) return null;
        return (
          <EdgeShape
            key={`conn-${conn.from_id}-${conn.to_id}`}
            fromId={conn.from_id} toId={conn.to_id}
            fx={from.x} fy={from.y} tx={to.x} ty={to.y} waypoints={conn.waypoints}
            deletable={mode === 'delete'} editable={mode === 'edit'}
            zoom={zoom} lineW={lineW} customLine={customLine}
            onEdgeClick={onEdgeClick}
          />
        );
      })}

      {/* Binding lines: polygon centroid → entry nav-nodes */}
      {polygons.map((poly, idx) => {
        if (!poly.nav_node_client_ids?.length) return null;
        if (poly.points.length === 0) return null;
        const cx = poly.points.reduce((s, p) => s + p.x, 0) / poly.points.length;
        const cy = poly.points.reduce((s, p) => s + p.y, 0) / poly.points.length;
        const isSelected = mode === 'bind' && bindingPolygonIndex === idx;
        return (
          <g key={`bind-lines-${idx}`} pointerEvents="none">
            {poly.nav_node_client_ids.map(nodeId => {
              const node = pointById.get(nodeId);
              if (!node) return null;
              return (
                <line
                  key={`bind-${idx}-${nodeId}`}
                  x1={cx} y1={cy} x2={node.x} y2={node.y}
                  style={{ stroke: isSelected ? CANVAS_COLORS.BIND_ACTIVE : 'var(--cv-link)' }}
                  strokeWidth={px(isSelected ? 2 : 1.5)}
                  strokeDasharray={`${px(isSelected ? 5 : 3)} ${px(4)}`}
                  strokeLinecap="round"
                />
              );
            })}
          </g>
        );
      })}

      {/* Polygon names */}
      {polygons.map((poly, idx) => {
        const l = layout.polygons.get(idx);
        if (!poly.name || !l || (!l.visible && hoverPoly !== idx)) return null;
        return (
          <Anchored key={`poly-label-${idx}`} x={l.cx} y={l.cy} zoom={zoom} screenScale={kl} pointerEvents="none">
            <text className="cv-poly-label" textAnchor="middle" dominantBaseline="central">{poly.name}</text>
          </Anchored>
        );
      })}

      {/* Edge waypoints (edit mode) */}
      {mode === 'edit' && connections.map((conn) => (conn.waypoints ?? []).map((w, wi) => {
        const isDragging = draggingWaypointRef.current?.fromId === conn.from_id
                        && draggingWaypointRef.current?.toId   === conn.to_id
                        && draggingWaypointRef.current?.index  === wi;
        return (
          <Anchored key={`wp-${conn.from_id}-${conn.to_id}-${wi}`} x={w.x} y={w.y} zoom={zoom} screenScale={km}
            className="cv-handle-wrap" style={{ cursor: isDragging ? 'grabbing' : 'grab' }} pointerEvents="none">
            <circle className="cv-waypoint" r={isDragging ? CANVAS_VIEW.WAYPOINT_R + 1.5 : CANVAS_VIEW.WAYPOINT_R} strokeWidth={1.75}
              style={customLine ? { stroke: customLine } : undefined} />
          </Anchored>
        );
      }))}

      {/* Polygon vertex handles: hover / edit / polygon modes only */}
      {polygons.map((poly, idx) => {
        const show = mode === 'edit' || mode === 'polygon' || hoverPoly === idx || (mode === 'bind' && bindingPolygonIndex === idx);
        if (!show) return null;
        return (
          <g key={`handles-${idx}`} pointerEvents="none">
            {poly.points.map((pt, pidx) => {
              const dragged = draggingVertex?.polyIdx === idx && draggingVertex?.vtxIdx === pidx;
              return (
                <Anchored key={`vertex-${idx}-${pidx}`} x={pt.x} y={pt.y} zoom={zoom} screenScale={km} className="cv-handle-wrap">
                  <circle className="cv-handle" r={dragged ? vertexR + 1.5 : vertexR} strokeWidth={1.75}
                    style={customVertex ? { stroke: customVertex } : undefined} />
                </Anchored>
              );
            })}
          </g>
        );
      })}

      {/* Measurement segments */}
      {measurementSegments.map((seg, idx) => {
        const mx = (seg.from.x + seg.to.x) / 2;
        const my = (seg.from.y + seg.to.y) / 2;
        return (
          <g key={`measure-${idx}`} pointerEvents="none">
            <line
              x1={seg.from.x} y1={seg.from.y} x2={seg.to.x} y2={seg.to.y}
              style={{ stroke: CANVAS_COLORS.MEASURE }} strokeWidth={px(2)} strokeDasharray={`${px(6)} ${px(4)}`} strokeLinecap="round"
            />
            <MeasureEnd x={seg.from.x} y={seg.from.y} zoom={zoom} k={km} />
            <MeasureEnd x={seg.to.x} y={seg.to.y} zoom={zoom} k={km} />
            <Anchored x={mx} y={my} zoom={zoom} screenScale={kl}>
              <LabelChip cx={0} cy={0} tone="measure" text={`${pxToMeters(seg.from, seg.to)} м`} />
            </Anchored>
          </g>
        );
      })}

      {/* Measurement preview */}
      {mode === 'measure' && measureStart && previewPoint && (
        <g pointerEvents="none">
          <line
            x1={measureStart.x} y1={measureStart.y}
            x2={previewPoint.x} y2={previewPoint.y}
            style={{ stroke: CANVAS_COLORS.MEASURE }} strokeWidth={px(2)} strokeDasharray={`${px(6)} ${px(4)}`} strokeLinecap="round"
          />
          <MeasureEnd x={measureStart.x} y={measureStart.y} zoom={zoom} k={km} />
          <Anchored x={(measureStart.x + previewPoint.x) / 2} y={(measureStart.y + previewPoint.y) / 2} zoom={zoom} screenScale={kl}>
            <LabelChip cx={0} cy={0} tone="measure" text={`${pxToMeters(measureStart, previewPoint)} м`} />
          </Anchored>
        </g>
      )}

      {/* Points (nav-nodes): corridors below, typed pins above */}
      {sortedPoints.map((point) => {
        const isSelected     = mode === 'connect' && selectedPoints.includes(point.id);
        const isDraggingThis = draggingId === point.id;
        const bindNotAllowed = mode === 'bind' && (point.node_type === 'corridor' || point.node_type === 'passage');
        const nodeCursor     = bindNotAllowed ? 'not-allowed'
          : mode === 'edit' ? (isDraggingThis ? 'grabbing' : 'grab')
          : mode === 'create' || mode === 'polygon' || mode === 'measure' ? 'crosshair'
          : 'pointer';

        const isBound = mode === 'bind' && bindingPolygonIndex !== null &&
          (polygons[bindingPolygonIndex]?.nav_node_client_ids ?? []).includes(point.id);
        const isBindableRoom = mode === 'bind' && bindingPolygonIndex !== null &&
          point.node_type !== 'corridor' && point.node_type !== 'passage' && !isBound;

        return (
          <NavNode
            key={`point-${point.id}`}
            point={point} r={pinR} zoom={zoom} markerScale={km} cursor={nodeCursor}
            fallbackColor={nodeDefaultColor}
            interactive={mode !== 'create' && mode !== 'polygon' && mode !== 'measure'}
            danger={mode === 'delete'}
            selected={isSelected}
            bound={isBound}
            bindable={isBindableRoom}
            dimmed={bindNotAllowed}
            onHoverChange={onHoverChange}
            onPointClick={onPointClick}
            onPointMouseDown={onPointMouseDown}
          />
        );
      })}

      {/* Node labels */}
      {points.map((point) => {
        const l = layout.nodes.get(point.id);
        if (!l || !point.name || !l.visible || hoverNodeId === point.id) return null;
        return (
          <NodeLabel
            key={`label-${point.id}`}
            x={point.x} y={point.y} zoom={zoom} kl={kl}
            name={point.name} cx={l.cx} cy={l.cy} quiet={l.quiet} textW={l.textW}
          />
        );
      })}

      {/* Hovered node label — always on top, even if hidden by the layout */}
      {hoverNodeId && (() => {
        const point = pointById.get(hoverNodeId);
        const l = point && layout.nodes.get(hoverNodeId);
        if (!point || !point.name || !l) return null;
        return (
          <Anchored x={point.x} y={point.y} zoom={zoom} screenScale={kl} pointerEvents="none">
            <LabelChip cx={l.cx} cy={l.cy} text={point.name} />
          </Anchored>
        );
      })()}

      {/* Polygon being drawn */}
      {mode === 'polygon' && polygonPoints.length > 0 && (
        <g pointerEvents="none">
          <polygon
            points={polygonPoints.map(p => `${p.x},${p.y}`).join(' ')}
            className="cv-poly"
            style={{ fill: customFill, stroke: customStroke ?? 'var(--color-accent)' }}
            strokeWidth={px(1.75)}
            strokeDasharray={`${px(6)} ${px(4)}`}
            fillOpacity={Math.max(polyFillOpacity, 0.1)}
          />
          {previewPoint && !isNearFirst && (
            <line
              x1={polygonPoints[polygonPoints.length - 1].x} y1={polygonPoints[polygonPoints.length - 1].y}
              x2={previewPoint.x} y2={previewPoint.y}
              style={{ stroke: 'var(--color-accent)' }} strokeWidth={px(1.75)} strokeDasharray={`${px(2)} ${px(4)}`} strokeLinecap="round" opacity={0.7}
            />
          )}
          {polygonPoints.map((pt, idx) => {
            const isFirst    = idx === 0 && polygonPoints.length >= 3;
            const snapActive = isFirst && isNearFirst;
            return (
              <Anchored key={`preview-vertex-${idx}`} x={pt.x} y={pt.y} zoom={zoom} screenScale={km}>
                {isFirst && (
                  <circle className="cv-ring" r={vertexR + (snapActive ? 7 : 4.5)}
                    style={{ stroke: 'var(--color-accent)', strokeWidth: snapActive ? 2.25 : 1.5, fill: snapActive ? 'var(--color-focus-halo)' : 'none' }}
                    opacity={snapActive ? 1 : 0.6} />
                )}
                <circle className="cv-handle" r={vertexR} strokeWidth={1.75}
                  style={isFirst ? { fill: 'var(--color-accent)', stroke: 'var(--color-surface)' } : undefined} />
              </Anchored>
            );
          })}
        </g>
      )}

      {/* Ghost cursor — create (typed pin) / polygon (crosshair dot); hidden when snapping to first vertex */}
      {previewPoint && mode === 'create' && (
        <Anchored x={previewPoint.x} y={previewPoint.y} zoom={zoom} screenScale={km} opacity={0.65} pointerEvents="none">
          <GhostPin type={ghostType} r={pinR} fallback={nodeDefaultColor} />
        </Anchored>
      )}
      {previewPoint && mode === 'polygon' && !isNearFirst && (
        <Anchored x={previewPoint.x} y={previewPoint.y} zoom={zoom} screenScale={km} pointerEvents="none">
          <circle className="cv-handle" r={3.5} strokeWidth={1.75} style={{ fill: 'var(--color-accent)', stroke: 'var(--color-surface)' }} opacity={0.8} />
        </Anchored>
      )}

      {/* Ghost cursor — measure (before first click) */}
      {previewPoint && mode === 'measure' && !measureStart && (
        <g opacity={0.7}><MeasureEnd x={previewPoint.x} y={previewPoint.y} zoom={zoom} k={km} /></g>
      )}

      {/* Route preview overlay */}
      {routeOverlay && routeOverlay.polyline.length >= 2 && (() => {
        const pts = routeOverlay.polyline.map(p => `${p.x},${p.y}`).join(' ');
        const markers = routeOverlay.stepMarkers;
        return (
          <g pointerEvents="none">
            <polyline points={pts} fill="none" style={{ stroke: 'var(--color-surface)' }}
              strokeWidth={px(8)} strokeLinecap="round" strokeLinejoin="round" opacity={0.95} />
            <polyline points={pts} fill="none" style={{ stroke: CANVAS_COLORS.ROUTE }}
              strokeWidth={px(4)} strokeLinecap="round" strokeLinejoin="round" />
            {markers.map((marker, i) => {
              const isStart = i === 0 && markers.length > 1;
              const isEnd = i === markers.length - 1;
              return (
                <Anchored key={`step-${i}`} x={marker.x} y={marker.y} zoom={zoom} screenScale={km}>
                  {isEnd ? (
                    <>
                      <circle r={pinR + 6} style={{ fill: 'color-mix(in srgb, var(--canvas-route) 18%, transparent)' }} />
                      <circle r={pinR} style={{ fill: CANVAS_COLORS.ROUTE, stroke: 'var(--color-surface)', strokeWidth: 2 }} />
                      <IconCheck size={pinR * 1.2} x={-pinR * 0.6} y={-pinR * 0.6} color="var(--color-on-accent)" strokeWidth={2.4} />
                    </>
                  ) : isStart ? (
                    <>
                      <circle r={pinR - 1} style={{ fill: 'var(--color-surface)', stroke: CANVAS_COLORS.ROUTE, strokeWidth: 2.5 }} />
                      <circle r={pinR * 0.38} style={{ fill: CANVAS_COLORS.ROUTE }} />
                    </>
                  ) : (
                    <circle r={4.5} style={{ fill: 'var(--color-surface)', stroke: CANVAS_COLORS.ROUTE, strokeWidth: 2 }} />
                  )}
                </Anchored>
              );
            })}
          </g>
        );
      })()}
    </svg>
  );
};

function MeasureEnd({ x, y, zoom, k }: { x: number; y: number; zoom: number; k: number }) {
  return (
    <Anchored x={x} y={y} zoom={zoom} screenScale={k}>
      <circle r={5} style={{ fill: 'var(--color-surface)', stroke: CANVAS_COLORS.MEASURE, strokeWidth: 2 }} />
      <circle r={1.75} style={{ fill: CANVAS_COLORS.MEASURE }} />
    </Anchored>
  );
}

const noop = () => undefined;

/** Ребро: перерисовывается только при смене своих координат/режима, а не на каждый кадр перетаскивания другого узла. */
const EdgeShape = memo(function EdgeShape({
  fromId, toId, fx, fy, tx, ty, waypoints, deletable, editable, zoom, lineW, customLine, onEdgeClick,
}: {
  fromId: string; toId: string; fx: number; fy: number; tx: number; ty: number;
  waypoints?: { x: number; y: number }[]; deletable: boolean; editable: boolean;
  zoom: number; lineW: number; customLine?: string;
  onEdgeClick: (e: React.MouseEvent, fromId: string, toId: string, pts: { x: number; y: number }[]) => void;
}) {
  const px = (n: number) => n / zoom;
  const allPts = [{ x: fx, y: fy }, ...(waypoints ?? []), { x: tx, y: ty }];
  const polyStr = allPts.map(p => `${p.x},${p.y}`).join(' ');
  return (
    <g>
      {/* Wide invisible hit area: catches clicks in delete (remove edge) and edit (add waypoint) */}
      {(deletable || editable) && (
        <polyline
          points={polyStr}
          fill="none"
          className={deletable ? 'cv-edge-hit cv-edge-hit--delete' : 'cv-edge-hit'}
          style={{ stroke: 'transparent' }}
          strokeWidth={px(Math.max(lineW, CANVAS_VIEW.EDGE_HIT))}
          strokeLinecap="round"
          strokeLinejoin="round"
          cursor={deletable ? 'pointer' : 'crosshair'}
          onClick={(e) => onEdgeClick(e, fromId, toId, allPts)}
        />
      )}
      <polyline
        points={polyStr}
        className="cv-edge"
        style={deletable ? { stroke: 'color-mix(in srgb, var(--canvas-delete) 70%, transparent)' } : customLine ? { stroke: customLine } : undefined}
        strokeWidth={px(lineW)}
        strokeDasharray={deletable ? `${px(6)} ${px(4)}` : undefined}
      />
    </g>
  );
});

const NodeLabel = memo(function NodeLabel({ x, y, zoom, kl, name, cx, cy, quiet, textW }: {
  x: number; y: number; zoom: number; kl: number; name: string; cx: number; cy: number; quiet: boolean; textW: number;
}) {
  return (
    <Anchored x={x} y={y} zoom={zoom} screenScale={kl} pointerEvents="none">
      {quiet
        ? <text className="cv-label-quiet" x={cx} y={cy} textAnchor="middle" dominantBaseline="central">{name}</text>
        : <LabelChip cx={cx} cy={cy} text={name} textW={textW} />}
    </Anchored>
  );
});

function GhostPin({ type, r, fallback }: { type: Point['node_type']; r: number; fallback: string }) {
  return (
    <NavNode
      point={{ id: 'ghost', x: 0, y: 0, node_type: type }}
      r={r} zoom={1} markerScale={1} cursor="crosshair" interactive={false} fallbackColor={fallback}
      onPointClick={noop} onPointMouseDown={noop}
    />
  );
}

// ---- Раскладка подписей (экранные px; без физики: жадный выбор из 4 позиций, иначе скрыть) ----

interface Rect { x0: number; y0: number; x1: number; y1: number }
const hits = (a: Rect, b: Rect) => a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0;
const norm = (s?: string) => (s ?? '').trim().toLowerCase();

interface NodeLabelPos { cx: number; cy: number; visible: boolean; quiet: boolean; textW: number }
interface PolyLabelPos { cx: number; cy: number; visible: boolean }

function computeLabelLayout({ points, polygons, zoom, km, kl, pinR, showNodeLabels, bounds }: {
  points: Point[];
  polygons: { points: { x: number; y: number }[]; name?: string; nav_node_client_ids: string[] }[];
  zoom: number; km: number; kl: number; pinR: number; showNodeLabels: boolean; bounds: { w: number; h: number };
}) {
  const placed: Rect[] = [];
  const polyOut = new Map<number, PolyLabelPos>();
  const nodeOut = new Map<string, NodeLabelPos>();

  // 1. Названия помещений: по центру фигуры; скрываем, если шире самой фигуры
  polygons.forEach((poly, idx) => {
    if (!poly.name || poly.points.length === 0) return;
    const cx = poly.points.reduce((s, p) => s + p.x, 0) / poly.points.length;
    const cy = poly.points.reduce((s, p) => s + p.y, 0) / poly.points.length;
    const w = (textWidth(poly.name, 600) + 8) * kl, h = 20 * kl;
    const xs = poly.points.map(p => p.x * zoom), ys = poly.points.map(p => p.y * zoom);
    const bw = Math.max(...xs) - Math.min(...xs), bh = Math.max(...ys) - Math.min(...ys);
    const r: Rect = { x0: cx * zoom - w / 2, y0: cy * zoom - h / 2, x1: cx * zoom + w / 2, y1: cy * zoom + h / 2 };
    const fits = w <= bw * 1.15 && h <= bh * 0.9 && !placed.some(p => hits(p, r));
    if (fits) placed.push(r);
    polyOut.set(idx, { cx, cy, visible: fits });
  });

  // 2. Маркеры — препятствия для подписей
  const markerR = (p: Point) => (p.node_type === 'corridor' ? Math.max(4.5, pinR * 0.42) : pinR) * km;
  for (const p of points) {
    if (p.node_type === 'corridor') continue; // тихие точки подписи не блокируют
    const rr = markerR(p) + 2;
    placed.push({ x0: p.x * zoom - rr, y0: p.y * zoom - rr, x1: p.x * zoom + rr, y1: p.y * zoom + rr });
  }

  // 3. Подписи узлов: сначала типизированные, затем (при достаточном масштабе) коридорные
  const sameAsPoly = (p: Point) => polygons.some(poly => (poly.nav_node_client_ids ?? []).includes(p.id) && norm(poly.name) === norm(p.name));
  const ordered = [...points.filter(p => p.node_type !== 'corridor'), ...points.filter(p => p.node_type === 'corridor')];
  for (const p of ordered) {
    if (!p.name) continue;
    const quiet = p.node_type === 'corridor';
    const textW = textWidth(p.name, 500);
    const w = (quiet ? textW + 4 : textW + CHIP_PAD_X * 2) * kl;
    const h = (quiet ? 16 : CHIP_H) * kl;
    const off = markerR(p) + 5;
    const nx = p.x * zoom, ny = p.y * zoom;
    const cands: Rect[] = [
      { x0: nx + off, y0: ny - h / 2, x1: nx + off + w, y1: ny + h / 2 },          // справа
      { x0: nx - off - w, y0: ny - h / 2, x1: nx - off, y1: ny + h / 2 },          // слева
      { x0: nx - w / 2, y0: ny - off - h, x1: nx + w / 2, y1: ny - off },          // сверху
      { x0: nx - w / 2, y0: ny + off, x1: nx + w / 2, y1: ny + off + h },          // снизу
    ];
    const allowed = showNodeLabels && !sameAsPoly(p) && (!quiet || zoom >= CANVAS_VIEW.CORRIDOR_LABEL_ZOOM);
    const inside = (c: Rect) => c.x0 >= 0 && c.y0 >= 0 && c.x1 <= bounds.w && c.y1 <= bounds.h;
    const free = allowed ? cands.find(c => inside(c) && !placed.some(o => hits(o, c))) : undefined;
    const chosen = free ?? cands[0];
    if (free) placed.push({ x0: free.x0 - 2, y0: free.y0 - 2, x1: free.x1 + 2, y1: free.y1 + 2 });
    nodeOut.set(p.id, {
      cx: ((chosen.x0 + chosen.x1) / 2 - nx) / kl,
      cy: ((chosen.y0 + chosen.y1) / 2 - ny) / kl,
      visible: !!free, quiet, textW,
    });
  }
  return { polygons: polyOut, nodes: nodeOut };
}
