import React from 'react';
import { Point } from '../types';
import { NodeTypeIcon, NodeTypeKey } from '../ui/icons';
import { NODE_TYPE_COLOR, CANVAS_COLORS } from '../constants';
import { Anchored } from './canvasMarkers';

interface NavNodeProps {
  point: Point;
  /** Радиус пина в экранных px (при масштабе маркеров 1). */
  r: number;
  /** Текущий zoom и масштаб маркера — для контр-масштаба. */
  zoom: number;
  markerScale: number;
  cursor: string;
  /** Обработчики принимают точку/id, а не замыкают их: тогда они стабильны между кадрами и NavNode можно мемоизировать. */
  onPointClick: (e: React.MouseEvent, point: Point) => void;
  onPointMouseDown: (e: React.MouseEvent, id: string) => void;
  onHoverChange?: (id: string, hovered: boolean) => void;
  /** Hover-гало и зона попадания включены (интерактивные режимы). */
  interactive?: boolean;
  /** Режим удаления: hover-обводка danger. */
  danger?: boolean;
  /** Выбран для соединения. */
  selected?: boolean;
  /** Привязан к выбранному полигону (режим «Входы»). */
  bound?: boolean;
  /** Можно привязать (режим «Входы»). */
  bindable?: boolean;
  /** Недоступен в текущем режиме. */
  dimmed?: boolean;
  /** Цвет по умолчанию для неизвестного типа. */
  fallbackColor?: string;
}

// Единый маркер: коридор — тихая точка; остальные типы — круглый пин с глифом из набора иконок типов.
export const NavNode = React.memo(function NavNode({
  point, r, zoom, markerScale, cursor, onPointClick, onPointMouseDown, onHoverChange,
  interactive = true, danger = false, selected = false, bound = false, bindable = false, dimmed = false, fallbackColor,
}: NavNodeProps) {
  const type = point.node_type as NodeTypeKey;
  const color = NODE_TYPE_COLOR[point.node_type] || fallbackColor || 'var(--node-room)';
  const isCorridor = type === 'corridor';
  const body = isCorridor ? Math.max(4.5, r * 0.42) : r;
  const hit = Math.max(r + 7, 16);
  const glyph = Math.round(r * 1.3);
  const cls = ['cv-node', danger && 'cv-node--danger', selected && 'cv-node--selected', dimmed && 'cv-node--dim'].filter(Boolean).join(' ');

  return (
    <Anchored
      x={point.x} y={point.y} zoom={zoom} screenScale={markerScale}
      className={cls} style={{ cursor }}
      onClick={(e) => onPointClick(e, point)} onMouseDown={(e) => onPointMouseDown(e, point.id)}
      onMouseEnter={() => onHoverChange?.(point.id, true)} onMouseLeave={() => onHoverChange?.(point.id, false)}
    >
      <circle r={hit} fill="transparent" />
      {interactive && <circle className="cv-node-halo" r={body + 7} style={selected ? { fill: 'var(--color-focus-halo)' } : undefined} />}
      {selected && <circle className="cv-ring" r={body + 4} style={{ stroke: 'var(--color-accent)', strokeWidth: 2.25 }} />}
      {bound && <circle className="cv-ring" r={body + 4.5} style={{ stroke: CANVAS_COLORS.BIND_ACTIVE, strokeWidth: 2.5 }} />}
      {bindable && <circle className="cv-ring" r={body + 4.5} style={{ stroke: CANVAS_COLORS.BIND_HINT, strokeWidth: 1.75, strokeDasharray: '3 3' }} />}
      <g className="cv-pin">
        {isCorridor ? (
          <circle className="cv-dot" r={body} style={{ fill: selected ? 'var(--color-accent)' : color }} />
        ) : (
          <>
            <circle className="cv-pin-casing" r={body + 2} />
            <circle className="cv-pin-body" r={body} style={{ stroke: selected ? 'var(--color-accent)' : color }} />
            {NODE_TYPE_KNOWN.has(type)
              ? <NodeTypeIcon type={type} size={glyph} x={-glyph / 2} y={-glyph / 2} color={color} strokeWidth={2.1} pointerEvents="none" />
              : <circle r={body * 0.35} style={{ fill: color }} />}
          </>
        )}
      </g>
      {bound && (
        <g pointerEvents="none" transform={`translate(${body * 0.78} ${-body * 0.78})`}>
          <circle className="cv-badge" r={5.5} />
          <path d="M-2.4 0.1 L-0.7 1.9 L2.5 -1.8" fill="none" stroke="var(--color-on-accent)" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" />
        </g>
      )}
    </Anchored>
  );
});

const NODE_TYPE_KNOWN = new Set<string>(['room', 'corridor', 'stairs', 'elevator', 'exit', 'toilet', 'passage']);
