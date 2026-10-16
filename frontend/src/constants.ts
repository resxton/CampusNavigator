import { NodeType } from './types';

// Цвета — ссылки на CSS-переменные из styles/tokens.css. Использовать только в style={{ fill, stroke }}
// или в CSS (var() в SVG-атрибутах не везде поддерживается).
export const NODE_TYPE_COLOR: Record<NodeType, string> = {
  room:     'var(--node-room)',
  toilet:   'var(--node-toilet)',
  stairs:   'var(--node-stairs)',
  elevator: 'var(--node-elevator)',
  exit:     'var(--node-exit)',
  corridor: 'var(--node-corridor)',
  passage:  'var(--node-passage)',
};

export const CANVAS_COLORS = {
  MEASURE:       'var(--canvas-measure)',        // measurement tool: lines, dots, labels
  ROUTE:         'var(--canvas-route)',          // route preview overlay
  DELETE:        'var(--canvas-delete)',         // delete-mode highlight
  SELECT:        'var(--canvas-select)',         // connect-mode selection / hover
  BIND_ACTIVE:   'var(--canvas-bind-active)',    // bind-mode: active/selected polygon or bound entry node
  BIND_HINT:     'var(--canvas-bind-hint)',      // bind-mode: available-to-bind hint ring
  BIND_INACTIVE: 'var(--canvas-bind-inactive)',  // bind-mode: inactive binding lines
  SURFACE:       'var(--color-surface)',         // halo / contrast fill
  TEXT:          'var(--color-text-primary)',    // labels on the plan
} as const;

// Значения по умолчанию из настроек до редизайна. Если в настройках осталось именно оно
// (пользователь ничего не менял), на холсте используется токен; иначе — выбор пользователя.
const LEGACY_SETTINGS_DEFAULTS = {
  pointColor:         '#007AFF',
  pointStrokeColor:   '#FFFFFF',
  lineColor:          '#4A90E2',
  polygonVertexColor: '#8E8E93',
  polygonFillColor:   '#F2F2F2',
  polygonStrokeColor: '#BDBDBD',
} as const;

const THEMED_SETTINGS: Record<keyof typeof LEGACY_SETTINGS_DEFAULTS, string> = {
  pointColor:         'var(--node-room)',
  pointStrokeColor:   'var(--color-surface)',
  lineColor:          'var(--color-accent)',
  polygonVertexColor: 'var(--color-text-secondary)',
  polygonFillColor:   'var(--color-accent)',
  polygonStrokeColor: 'color-mix(in srgb, var(--color-accent) 55%, var(--color-surface))', // мягче рёбер: контур — фон, связи — главное
};

export function themedSetting(key: keyof typeof LEGACY_SETTINGS_DEFAULTS, value: string): string {
  return value.toUpperCase() === LEGACY_SETTINGS_DEFAULTS[key].toUpperCase() ? THEMED_SETTINGS[key] : value;
}

// Размеры холста в ЭКРАННЫХ px: маркеры и подписи компенсируют zoom (см. canvasMarkers.markerScale).
export const CANVAS_VIEW = {
  PIN_RADIUS:    11,   // минимальный радиус пина узла
  VERTEX_RADIUS: 4.5,  // ручка вершины полигона
  WAYPOINT_R:    4,    // точка излома ребра
  HIT:           16,   // радиус зоны попадания (вершины, точки излома) в экранных px
  EDGE_HIT:      14,   // ширина прозрачной зоны ребра
  EDGE_WIDTH:    2,    // толщина ребра по умолчанию
  POLYGON_STROKE: 1.5,
  CORRIDOR_LABEL_ZOOM: 1.25, // подписи коридоров показываются, начиная с этого масштаба
} as const;

/** Непрозрачность заливки полигона: токенный акцент — лёгкая (~8%), цвет пользователя — как в настройке. */
export function polygonFillOpacity(isThemed: boolean, polygonOpacity: number): number {
  return isThemed ? 0.02 + polygonOpacity * 0.09 : polygonOpacity;
}

// Default floor-plan canvas dimensions (used when server returns no data)
export const CANVAS_DEFAULTS = {
  REAL_WIDTH:  55,  // metres — horizontal span
  REAL_HEIGHT: 26,  // metres — vertical span
  RESOLUTION:  30,  // pixels per metre
} as const;

// Max nearest corridors to auto-connect per room in autoConnectRoomsToCorridor
export const AUTO_CONNECT_NEAREST = 2;

// Pixel height of the app header — used to position floating panels below it
export const HEADER_HEIGHT = 48;
