import { create } from 'zustand';
import {
  EditorState, EditorMode, Point, Polygon, Connection,
  EditorSettings, PlanGraphData, SavePayload, DbObject,
  NodeType, PendingPolygon, ExitZone,
} from '../types';
import {
  getObjectTypes, createObjectType, createObject, getShafts, getPlansTree, findBreadcrumb,
  Shaft, ShaftKind, GRAPH_SAVED_EVENT,
} from '../api';
import { notify } from '../components/shaftNotify';
import { CANVAS_DEFAULTS, AUTO_CONNECT_NEAREST } from '../constants';

const DEFAULT_SETTINGS: EditorSettings = {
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

// Fields captured in undo/redo snapshots.
// Image is intentionally excluded — it can be several MB and would bloat memory.
interface HistorySnapshot {
  points: EditorState['points'];
  connections: EditorState['connections'];
  polygons: EditorState['polygons'];
  measurementSegments: EditorState['measurementSegments'];
  polygonPoints: EditorState['polygonPoints'];
  settings: EditorSettings;
  realWidth: number;
  realHeight: number;
  resolution: number;
}

const FLOOR_ID_FROM_URL = Number(new URLSearchParams(window.location.search).get('floor_id')) || null;

const isShaftKind = (t: string): t is ShaftKind => t === 'stairs' || t === 'elevator';
const KIND_LABEL: Record<ShaftKind, string> = { stairs: 'лестницы', elevator: 'лифта' };

/** Шахта того же типа и с тем же названием (без учёта регистра и пробелов по краям). */
export function findShaftByName(shafts: Shaft[] | null, kind: string, name?: string): Shaft | undefined {
  const n = name?.trim().toLowerCase();
  if (!shafts || !n || !isShaftKind(kind)) return undefined;
  return shafts.find(sh => sh.kind === kind && sh.name.trim().toLowerCase() === n);
}

interface EditorStore extends EditorState {
  // Контекст структуры и шахты (не сбрасываются при loadFromServer/clear)
  structureId: number | null;
  floorId: number | null;
  shafts: Shaft[] | null;          // null — ещё не загружены (или API недоступно)
  initShaftContext: () => Promise<void>;
  refreshShafts: () => Promise<void>;
  setShafts: (shafts: Shaft[]) => void;
  /** Шахта удалена на сервере: отвязать от неё точки текущего плана (без записи в историю). */
  detachShaftLocally: (shaftId: number) => void;
  /** Шахта переименована на сервере: узлы шахты на текущем плане получают то же название (без записи в историю). */
  renameShaftLocally: (shaftId: number, name: string) => void;
  /** Принять новую ревизию графа (после серверной правки узлов, о которой редактор знает сам). */
  setGraphRevision: (revision: number) => void;

  /** Версия графа, известная редактору: обновляется только ответами GET/PUT графа. */
  graphRevision: number | null;
  graphUpdatedAt: string | null;
  graphUpdatedBy: string | null;

  setMode: (mode: EditorMode) => void;

  // Points
  addPoint: (point: Omit<Point, 'id'>) => void;
  movePoint: (id: string, coords: { x: number; y: number }) => void;
  removePoint: (id: string) => void;
  renamePoint: (id: string, name: string) => void;
  updateNode: (id: string, updates: Partial<Pick<Point, 'name' | 'lat' | 'lon' | 'shaft_id' | 'exit_zone'>>) => void;

  // Connections
  addConnection: (from_id: string, to_id: string, weight?: number) => void;
  removeConnection: (from_id: string, to_id: string) => void;
  addWaypoint: (from_id: string, to_id: string, index: number, point: { x: number; y: number }) => void;
  moveWaypoint: (from_id: string, to_id: string, index: number, point: { x: number; y: number }) => void;
  removeWaypoint: (from_id: string, to_id: string, index: number) => void;

  // Polygons
  addPolygon: (polygon: Polygon) => void;
  removePolygon: (index: number) => void;
  renamePolygon: (index: number, name: string) => void;
  updatePolygon: (index: number, updates: Partial<Polygon>) => void;
  movePolygonVertex: (polyIndex: number, vertexIndex: number, coords: { x: number; y: number }) => void;

  // Polygon edit dialog
  setEditingPolygonIndex: (index: number | null) => void;

  // Bind mode
  setBindingPolygonIndex: (index: number | null) => void;
  toggleEntryNode: (polygonIndex: number, nodeId: string) => void;

  // In-progress polygon drawing
  addPolygonPoint: (point: { x: number; y: number }) => void;
  clearPolygonPoints: () => void;

  // Canvas interaction
  setPreviewPoint: (point: { x: number; y: number } | null) => void;
  setSelectedPoints: (ids: string[]) => void;

  // Measurements (local only, never sent to server)
  addMeasurementSegment: (from: { x: number; y: number }, to: { x: number; y: number }) => void;
  clearMeasurements: () => void;

  // Canvas / image config
  setImage: (url: string | null) => void;
  setRealDimensions: (width: number, height: number) => void;
  setResolution: (resolution: number) => void;
  /** Меняет размер/точность плана и масштабирует все координаты вместе с холстом (подложка растягивается на него). */
  setPlanScale: (realWidth: number, realHeight: number, resolution: number) => void;
  updateSettings: (settings: Partial<EditorSettings>) => void;

  // DB object list
  setDbObjects: (objects: DbObject[]) => void;

  // Plan id
  setPlanId: (id: number) => void;

  // Floor name (for suggestNodeName)
  setFloorName: (name: string) => void;

  // Node type selector (create mode)
  setNodeTypeToCreate: (type: NodeType) => void;

  // Pending polygon binding dialog
  setPendingPolygon: (data: PendingPolygon | null) => void;
  setAutoBindOnMatch: (v: boolean) => void;
  setAutoConnectCorridor: (v: boolean) => void;
  setAutoLinkCorridorToNonCorridor: (v: boolean) => void;
  setLastCorridorNodeId: (id: string | null) => void;

  // Finalize drawn polygon → opens binding dialog
  finishPolygon: (points: Array<{ x: number; y: number }>, name: string) => void;

  // Auto-connect
  autoConnectRoomsToCorridor: () => void;

  // History
  saveHistory: () => void;
  undo: () => void;
  redo: () => void;
  clear: () => void;

  // Server integration
  loadFromServer: (data: PlanGraphData) => void;
  exportForServer: () => SavePayload;
}

/** Точка stairs/elevator без шахты: если в структуре есть шахта того же типа и названия — привязать. */
function applyAutoShaft(p: Point, shafts: Shaft[] | null) {
  if (!isShaftKind(p.node_type) || p.shaft_id != null) return;
  const shaft = findShaftByName(shafts, p.node_type, p.name);
  if (!shaft) return;
  p.shaft_id = shaft.id;
  notify(`Точка «${p.name}» привязана к существующей шахте ${KIND_LABEL[shaft.kind]} «${shaft.name}». Отвязать можно в свойствах точки.`, 'info');
}

/** Сколько шагов отмены хранится (старейшие отбрасываются). */
const HISTORY_LIMIT = 100;

const withObject = (ids: number[], id: number | undefined): number[] =>
  id == null || ids.includes(id) ? ids : [...ids, id];

const createInitialState = (): EditorState => ({
  points: [],
  connections: [],
  polygons: [],
  measurementSegments: [],
  polygonPoints: [],
  previewPoint: null,
  selectedPoints: [],
  dbObjects: [],
  seenObjectIds: [],
  planId: null,
  nodeTypeToCreate: 'room',
  autoBindOnMatch: true,
  autoConnectCorridor: true,
  autoLinkCorridorToNonCorridor: false,
  lastCorridorNodeId: null,
  pendingPolygon: null,
  bindingPolygonIndex: null,
  editingPolygonIndex: null,
  floorName: '',
  mode: 'create',
  settings: DEFAULT_SETTINGS,
  history: [],
  historyIndex: -1,
  image: null,
  realWidth:  CANVAS_DEFAULTS.REAL_WIDTH,
  realHeight: CANVAS_DEFAULTS.REAL_HEIGHT,
  resolution: CANVAS_DEFAULTS.RESOLUTION,
});

export const useEditorStore = create<EditorStore>((set, get) => ({
  ...createInitialState(),
  structureId: null,
  floorId: FLOOR_ID_FROM_URL,
  shafts: null,

  initShaftContext: async () => {
    try {
      if (get().structureId == null && FLOOR_ID_FROM_URL != null) {
        const crumbs = findBreadcrumb(await getPlansTree(), FLOOR_ID_FROM_URL);
        const structure = crumbs?.find(c => c.level === 'structure');
        if (structure) set({ structureId: structure.id });
      }
      await get().refreshShafts();
    } catch { /* без шахт редактор работает как раньше */ }
  },

  refreshShafts: async () => {
    const { structureId } = get();
    if (structureId == null) return;
    try { set({ shafts: await getShafts(structureId) }); } catch { /* оставляем прежний список */ }
  },

  setShafts: (shafts) => set({ shafts }),

  detachShaftLocally: (shaftId) => {
    const { points, shafts } = get();
    set({
      shafts: shafts ? shafts.filter(sh => sh.id !== shaftId) : shafts,
      points: points.map(p => p.shaft_id === shaftId ? { ...p, shaft_id: null } : p),
    });
  },

  renameShaftLocally: (shaftId, name) => {
    set({ points: get().points.map(p => (p.shaft_id === shaftId && p.name !== name ? { ...p, name } : p)) });
  },

  setGraphRevision: (revision) => set({ graphRevision: revision }),

  setMode: (mode) => set({ mode, lastCorridorNodeId: null }),

  addPoint: (point) => {
    const { points } = get();
    const newPoint: Point = { ...point, id: crypto.randomUUID() };
    if (newPoint.node_type === 'exit' && !newPoint.exit_zone) newPoint.exit_zone = 'outside';
    applyAutoShaft(newPoint, get().shafts);
    set({ points: [...points, newPoint] });
    get().saveHistory();
  },

  // No saveHistory here — called on mouseup after drag via stopDrag
  movePoint: (id, coords) => {
    const { points } = get();
    set({ points: points.map(p => p.id === id ? { ...p, ...coords } : p) });
  },

  removePoint: (id) => {
    const state = get();
    const points = state.points.filter(p => p.id !== id);
    const connections = state.connections.filter(
      c => c.from_id !== id && c.to_id !== id
    );
    set({ points, connections });
    get().saveHistory();
  },

  renamePoint: (id, name) => {
    const { points, shafts } = get();
    set({ points: points.map(p => {
      if (p.id !== id) return p;
      const next = { ...p, name };
      applyAutoShaft(next, shafts);
      return next;
    }) });
    get().saveHistory();
  },

  updateNode: (id, updates) => {
    const { points, shafts } = get();
    set({ points: points.map(p => {
      if (p.id !== id) return p;
      const next = { ...p, ...updates };
      // Автопривязка по названию — только если шахту не меняли явно в этом же обновлении.
      if (!('shaft_id' in updates)) applyAutoShaft(next, shafts);
      return next;
    }) });
    get().saveHistory();
  },

  addConnection: (from_id, to_id, weight = 1.0) => {
    const { connections } = get();
    const duplicate = connections.some(
      c => (c.from_id === from_id && c.to_id === to_id) ||
           (c.from_id === to_id   && c.to_id === from_id)
    );
    if (!duplicate) {
      set({ connections: [...connections, { from_id, to_id, weight }] });
      get().saveHistory();
    }
  },

  removeConnection: (from_id, to_id) => {
    const { connections } = get();
    set({
      connections: connections.filter(
        c => !(c.from_id === from_id && c.to_id === to_id) &&
             !(c.from_id === to_id   && c.to_id === from_id)
      ),
    });
    get().saveHistory();
  },

  addWaypoint: (from_id, to_id, index, point) => {
    const { connections } = get();
    set({
      connections: connections.map(c => {
        // Match in either stored direction. If stored as to→from, insert in reversed order.
        if (c.from_id === from_id && c.to_id === to_id) {
          const wps = c.waypoints ? [...c.waypoints] : [];
          wps.splice(index, 0, point);
          return { ...c, waypoints: wps };
        }
        if (c.from_id === to_id && c.to_id === from_id) {
          const wps = c.waypoints ? [...c.waypoints] : [];
          // index is in the from→to direction; convert to stored direction
          const storedIndex = wps.length - index;
          wps.splice(storedIndex, 0, point);
          return { ...c, waypoints: wps };
        }
        return c;
      }),
    });
    get().saveHistory();
  },

  moveWaypoint: (from_id, to_id, index, point) => {
    const { connections } = get();
    set({
      connections: connections.map(c => {
        if (c.from_id === from_id && c.to_id === to_id && c.waypoints) {
          const wps = [...c.waypoints];
          wps[index] = point;
          return { ...c, waypoints: wps };
        }
        if (c.from_id === to_id && c.to_id === from_id && c.waypoints) {
          const wps = [...c.waypoints];
          const storedIndex = wps.length - 1 - index;
          wps[storedIndex] = point;
          return { ...c, waypoints: wps };
        }
        return c;
      }),
    });
    // No saveHistory here — called on mouseup via stopDrag
  },

  removeWaypoint: (from_id, to_id, index) => {
    const { connections } = get();
    set({
      connections: connections.map(c => {
        if (c.from_id === from_id && c.to_id === to_id && c.waypoints) {
          const wps = c.waypoints.filter((_, i) => i !== index);
          return { ...c, waypoints: wps.length > 0 ? wps : undefined };
        }
        if (c.from_id === to_id && c.to_id === from_id && c.waypoints) {
          const storedIndex = c.waypoints.length - 1 - index;
          const wps = c.waypoints.filter((_, i) => i !== storedIndex);
          return { ...c, waypoints: wps.length > 0 ? wps : undefined };
        }
        return c;
      }),
    });
    get().saveHistory();
  },

  addPolygon: (polygon) => {
    const { polygons } = get();
    set({ polygons: [...polygons, polygon], seenObjectIds: withObject(get().seenObjectIds, polygon.object_id) });
    get().saveHistory();
  },

  removePolygon: (index) => {
    const { polygons } = get();
    set({ polygons: polygons.filter((_, i) => i !== index) });
    get().saveHistory();
  },

  renamePolygon: (index, name) => {
    const { polygons } = get();
    const updated = [...polygons];
    updated[index] = { ...updated[index], name };
    set({ polygons: updated });
    get().saveHistory();
  },

  updatePolygon: (index, updates) => {
    const { polygons } = get();
    const updated = [...polygons];
    updated[index] = { ...updated[index], ...updates };
    set({ polygons: updated, seenObjectIds: withObject(get().seenObjectIds, updated[index].object_id) });
    get().saveHistory();
  },

  movePolygonVertex: (polyIndex, vertexIndex, coords) => {
    const { polygons } = get();
    const updated = [...polygons];
    const pts = [...updated[polyIndex].points];
    pts[vertexIndex] = coords;
    updated[polyIndex] = { ...updated[polyIndex], points: pts };
    set({ polygons: updated });
  },

  addPolygonPoint: (point) => {
    const { polygonPoints } = get();
    set({ polygonPoints: [...polygonPoints, point] });
  },

  clearPolygonPoints: () => set({ polygonPoints: [] }),

  setPreviewPoint: (point) => set({ previewPoint: point }),

  setSelectedPoints: (ids) => set({ selectedPoints: ids }),

  setImage: (url) => set({ image: url }),

  setRealDimensions: (width, height) => {
    set({ realWidth: width, realHeight: height });
    get().saveHistory();
  },

  setResolution: (resolution) => {
    set({ resolution });
    get().saveHistory();
  },

  setPlanScale: (realWidth, realHeight, resolution) => {
    const s = get();
    const valid = [realWidth, realHeight, resolution].every(v => Number.isFinite(v) && v > 0);
    if (!valid) return;   // пустой/нулевой ввод не должен схлопывать все точки
    const sx = (realWidth * resolution) / (s.realWidth * s.resolution);
    const sy = (realHeight * resolution) / (s.realHeight * s.resolution);
    const mv = <T extends { x: number; y: number }>(p: T): T => ({ ...p, x: p.x * sx, y: p.y * sy });
    set({
      realWidth, realHeight, resolution,
      points: s.points.map(mv),
      connections: s.connections.map(c => (c.waypoints ? { ...c, waypoints: c.waypoints.map(mv) } : c)),
      polygons: s.polygons.map(pg => ({ ...pg, points: pg.points.map(mv) })),
    });
    get().saveHistory();
  },

  updateSettings: (newSettings) => {
    const { settings } = get();
    set({ settings: { ...settings, ...newSettings } });
    get().saveHistory();
  },

  addMeasurementSegment: (from, to) => {
    const { measurementSegments } = get();
    set({ measurementSegments: [...measurementSegments, { from, to }] });
    get().saveHistory();
  },

  clearMeasurements: () => {
    set({ measurementSegments: [] });
    get().saveHistory();
  },

  setDbObjects: (objects) => set({ dbObjects: objects }),

  setPlanId: (id) => set({ planId: id }),

  setFloorName: (name) => set({ floorName: name }),

  setNodeTypeToCreate: (type) => set({ nodeTypeToCreate: type, lastCorridorNodeId: null }),

  setPendingPolygon: (data) => set({ pendingPolygon: data }),
  setAutoBindOnMatch: (v) => set({ autoBindOnMatch: v }),
  setAutoConnectCorridor: (v) => set({ autoConnectCorridor: v }),
  setAutoLinkCorridorToNonCorridor: (v) => set({ autoLinkCorridorToNonCorridor: v }),
  setLastCorridorNodeId: (id) => set({ lastCorridorNodeId: id }),
  setBindingPolygonIndex: (index) => set({ bindingPolygonIndex: index }),
  toggleEntryNode: (polygonIndex, nodeId) => {
    const { polygons } = get();
    const poly = polygons[polygonIndex];
    const ids = poly.nav_node_client_ids ?? [];
    const newIds = ids.includes(nodeId)
      ? ids.filter(id => id !== nodeId)
      : [...ids, nodeId];
    const updated = [...polygons];
    updated[polygonIndex] = { ...poly, nav_node_client_ids: newIds };
    set({ polygons: updated });
    get().saveHistory();
  },

  setEditingPolygonIndex: (index) => set({ editingPolygonIndex: index }),

  // Finalising a drawn polygon just opens the binding dialog.
  // Actual object creation happens in PolygonBindDialog.
  finishPolygon: (points, name) => {
    get().clearPolygonPoints();
    set({ pendingPolygon: { points, suggestedName: name } });
  },

  autoConnectRoomsToCorridor: () => {
    const { points, connections } = get();
    const corridors = points.filter(p => p.node_type === 'corridor');
    const rooms     = points.filter(p => p.node_type === 'room');
    if (corridors.length < 1) return;

    const updated = [...connections];
    for (const room of rooms) {
      const nearest = corridors
        .map(c => ({ id: c.id, dist: Math.hypot(c.x - room.x, c.y - room.y) }))
        .sort((a, b) => a.dist - b.dist)
        .slice(0, AUTO_CONNECT_NEAREST);
      for (const { id: cid } of nearest) {
        const exists = updated.some(
          c => (c.from_id === room.id && c.to_id === cid) ||
               (c.from_id === cid     && c.to_id === room.id)
        );
        if (!exists) updated.push({ from_id: room.id, to_id: cid, weight: 1.0 });
      }
    }
    set({ connections: updated });
    get().saveHistory();
  },

  saveHistory: () => {
    const state = get();
    const snapshot: HistorySnapshot = {
      points: state.points,
      connections: state.connections,
      polygons: state.polygons,
      measurementSegments: state.measurementSegments,
      polygonPoints: state.polygonPoints,
      settings: state.settings,
      realWidth: state.realWidth,
      realHeight: state.realHeight,
      resolution: state.resolution,
    };
    const newHistory = state.history.slice(0, state.historyIndex + 1);
    newHistory.push(JSON.stringify(snapshot));
    // Каждый снимок — полный JSON состояния: без предела память росла бы на длинной сессии правок.
    if (newHistory.length > HISTORY_LIMIT) newHistory.splice(0, newHistory.length - HISTORY_LIMIT);
    set({ history: newHistory, historyIndex: newHistory.length - 1 });
  },

  undo: () => {
    const { history, historyIndex } = get();
    if (historyIndex > 0) {
      const newIndex = historyIndex - 1;
      const snap: HistorySnapshot = JSON.parse(history[newIndex]);
      set({ ...snap, historyIndex: newIndex });
    }
  },

  redo: () => {
    const { history, historyIndex } = get();
    if (historyIndex < history.length - 1) {
      const newIndex = historyIndex + 1;
      const snap: HistorySnapshot = JSON.parse(history[newIndex]);
      set({ ...snap, historyIndex: newIndex });
    }
  },

  clear: () => set({ ...createInitialState(), seenObjectIds: get().seenObjectIds }),   // «очистить» = убрать и объекты

  graphRevision: null,
  graphUpdatedAt: null,
  graphUpdatedBy: null,

  loadFromServer: (data) => {
    const initial = createInitialState();

    const points: Point[] = data.nav_nodes.map(n => ({
      id: String(n.id),
      x: n.x,
      y: n.y,
      name: n.name ?? undefined,
      node_type: (n.node_type as NodeType) ?? 'room',
      lat: n.lat ?? undefined,
      lon: n.lon ?? undefined,
      shaft_id: n.shaft_id ?? null,
      ...(n.node_type === 'exit' ? { exit_zone: (n.exit_zone ?? 'outside') as ExitZone } : {}),
    }));

    const connections: Connection[] = data.nav_edges.map(e => ({
      from_id: String(e.from_node_id),
      to_id:   String(e.to_node_id),
      weight:  e.weight,
      waypoints: e.waypoints ?? undefined,
    }));

    const polygons: Polygon[] = data.objects
      .filter(o => o.polygon_points && o.polygon_points.length >= 3)
      .map(o => ({
        object_id: o.id,
        points: o.polygon_points!,
        name: o.name,
        description: o.description,
        nav_node_client_ids: o.nav_node_ids.map(String),
      }));

    const ui = get();
    set({
      ...initial,
      floorName:  ui.floorName,   // App задаёт его до загрузки графа; сбрасывать нельзя
      // Выбранный инструмент и настройки автосоединения — состояние интерфейса, а не данных плана: после «Сохранить»
      // редактор не должен переключать инструмент обратно на «Точки».
      mode: ui.mode,
      nodeTypeToCreate: ui.nodeTypeToCreate,
      autoBindOnMatch: ui.autoBindOnMatch,
      autoConnectCorridor: ui.autoConnectCorridor,
      autoLinkCorridorToNonCorridor: ui.autoLinkCorridorToNonCorridor,
      points,
      connections,
      polygons,
      dbObjects:  data.objects,
      seenObjectIds: polygons.flatMap(p => (p.object_id != null ? [p.object_id] : [])),
      planId:     data.plan_id,
      realWidth:  data.real_width  ?? initial.realWidth,
      realHeight: data.real_height ?? initial.realHeight,
      resolution: data.resolution  ?? initial.resolution,
      settings:   data.editor_settings ?? initial.settings,
      image:      data.image_url,
      graphRevision:  data.revision ?? null,
      graphUpdatedAt: data.updated_at ?? null,
      graphUpdatedBy: data.updated_by ?? null,
    });
    get().saveHistory();
    // Список шахт нужен диалогу точки, автопривязке и проверке; ошибки API не мешают работе.
    void get().initShaftContext();
  },

  exportForServer: () => {
    const s = get();

    // Шахту, удалённую на сервере (id нет в загруженном списке), не отправляем: сервер ответил бы 422.
    const knownShafts = s.shafts ? new Set(s.shafts.map(sh => sh.id)) : null;
    const nav_nodes = s.points.map(p => ({
      client_id: p.id,
      x: p.x,
      y: p.y,
      name: p.name ?? null,
      node_type: p.node_type,
      lat: p.lat ?? null,
      lon: p.lon ?? null,
      shaft_id: isShaftKind(p.node_type) && p.shaft_id != null && (!knownShafts || knownShafts.has(p.shaft_id))
        ? p.shaft_id : null,
      ...(p.node_type === 'exit' ? { exit_zone: p.exit_zone ?? ('outside' as ExitZone) } : {}),
    }));

    const nav_edges = s.connections.map(c => ({
      from_client_id: c.from_id,
      to_client_id:   c.to_id,
      weight:         c.weight,
      waypoints:      c.waypoints && c.waypoints.length > 0 ? c.waypoints : undefined,
    }));

    const object_polygons = s.polygons
      .filter(p => p.object_id != null && (p.points.length >= 3 || p.nav_node_client_ids.length > 0))
      .map(p => ({
        object_id:           p.object_id!,
        ...(p.description !== undefined ? { description: p.description } : {}),
        polygon_points:      p.points,
        nav_node_client_ids: p.nav_node_client_ids ?? [],
      }));

    // Удаляем на сервере только то, что редактор видел привязанным к полигону и убрал; остальное не трогаем.
    const kept = new Set(object_polygons.map(p => p.object_id));
    const deleted_object_ids = s.seenObjectIds.filter(id => !kept.has(id));

    return {
      real_width:      s.realWidth,
      real_height:     s.realHeight,
      resolution:      s.resolution,
      editor_settings: s.settings,
      nav_nodes,
      nav_edges,
      object_polygons,
      deleted_object_ids,
    };
  },
}));

// После сохранения плана состав узлов шахт на сервере изменился — обновляем список.
window.addEventListener(GRAPH_SAVED_EVENT, () => { void useEditorStore.getState().refreshShafts(); });
