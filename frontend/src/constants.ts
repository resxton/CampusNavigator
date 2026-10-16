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

// Radial pixel offset of decorative rings drawn outside the node radius
export const NODE_RING_OFFSET = {
  SELECT: 7,  // connect-mode selection ring
  BOUND:  7,  // bind-mode: already-bound entry node ring
  HINT:   6,  // bind-mode: available-to-bind hint ring
  HOVER:  5,  // hover ring (all interactive modes)
} as const;

// Минимальные размеры в мировых координатах (при zoom 100% = экранные px).
export const CANVAS_MIN = {
  NODE_RADIUS:   11,  // радиус узла
  HIT_RADIUS:    20,  // радиус прозрачной зоны попадания узла
  VERTEX_RADIUS: 6,   // вершина полигона
  WAYPOINT_R:    8,   // точка излома ребра
  WAYPOINT_HIT:  16,  // зона попадания точки излома (логика hit-test в SVGCanvas)
  LINE_WIDTH:    3,   // ребро
  EDGE_HIT:      28,  // ширина прозрачной зоны ребра
  POLYGON_STROKE: 2.5,
} as const;

export const LABEL_FONT_SIZE = {
  POLYGON: 18,
  NODE:    16,
  MEASURE: 16,
} as const;

// Ширина «гало» подписей (paint-order: stroke) — читаемость поверх плана
export const LABEL_HALO_WIDTH = 5;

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
