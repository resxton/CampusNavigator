import React from 'react';
import { Point } from '../types';
import { CANVAS_MIN, NODE_RING_OFFSET } from '../constants';

interface NavNodeProps {
  point: Point;
  r: number;
  fill: string;
  stroke: string;
  cursor: string;
  onClick: (e: React.MouseEvent) => void;
  onMouseDown: (e: React.MouseEvent) => void;
  /** Hover-кольцо и hit-зона включены (интерактивные режимы). */
  interactive?: boolean;
  /** Режим удаления: hover-кольцо штриховое и цвета danger. */
  danger?: boolean;
}

// Renders a nav-node icon whose shape matches the ModeSelector toolbar icon for the same type.
// fill   = type colour (or SELECT colour when selected)
// stroke = contrast colour (white by default, white when selected)
export function NavNode({ point, r, fill, stroke, cursor, onClick, onMouseDown, interactive = true, danger = false }: NavNodeProps) {
  const { x, y } = point;
  const g = {
    className: danger ? 'cv-node cv-node--danger' : 'cv-node',
    style: { cursor },
    onClick,
    onMouseDown,
  } as React.SVGProps<SVGGElement>;
  const f = { fill };
  const sk = { stroke };
  const hit = Math.max(r + 8, CANVAS_MIN.HIT_RADIUS);
  const ring = r + NODE_RING_OFFSET.HOVER;
  const sw = 2;
  // Прозрачная зона попадания + hover-кольцо (кольцо видно только по :hover, см. CSS в SVGCanvas)
  const base = (
    <>
      <circle cx={x} cy={y} r={hit} style={{ fill: 'transparent' }} />
      {interactive && <circle className="cv-node-ring" cx={x} cy={y} r={ring} />}
    </>
  );

  const stroked = { fill, stroke, strokeWidth: sw };
  const line = { stroke, fill: 'none', strokeLinecap: 'round', strokeLinejoin: 'round' } as const;

  switch (point.node_type) {

    case 'room': {
      // Rounded square with door gap at bottom
      return (
        <g {...g}>
          {base}
          <rect x={x - r} y={y - r} width={2 * r} height={2 * r} rx={r * 0.3} style={stroked} />
          <line x1={x - r * 0.38} y1={y + r} x2={x + r * 0.38} y2={y + r}
            style={{ stroke }} strokeWidth={r * 0.45} />
        </g>
      );
    }

    case 'corridor': {
      // Dashed ring + centre dot — waypoint / path node
      return (
        <g {...g}>
          {base}
          <circle cx={x} cy={y} r={r} style={{ fill: 'var(--color-surface)', stroke: fill, strokeWidth: sw + 0.5, strokeDasharray: `${r * 0.6} ${r * 0.45}` }} />
          <circle cx={x} cy={y} r={r * 0.34} style={f} />
        </g>
      );
    }

    case 'toilet': {
      // Top-down view: tank rectangle + bowl ellipse + water hole
      return (
        <g {...g}>
          {base}
          <rect x={x - r * 0.5} y={y - r * 1.1} width={r} height={r * 0.65}
            rx={r * 0.15} style={{ ...f, stroke: 'var(--color-surface)', strokeWidth: 1.5 }} />
          <ellipse cx={x} cy={y + r * 0.2} rx={r * 0.9} ry={r * 0.8}
            style={{ ...f, stroke: 'var(--color-surface)', strokeWidth: 1.5 }} />
          <ellipse cx={x} cy={y + r * 0.25} rx={r * 0.55} ry={r * 0.5} style={{ fill: stroke }} />
        </g>
      );
    }

    case 'stairs': {
      // 3-step staircase, bottom-left → top-right, on a surface plate for contrast over the plan
      const step = (2 * r) / 3;
      const d = `M${x - r} ${y + r} h${step} v${-step} h${step} v${-step} h${step} v${-step}`;
      return (
        <g {...g}>
          {base}
          <rect x={x - r * 1.15} y={y - r * 1.15} width={2.3 * r} height={2.3 * r} rx={r * 0.3}
            style={{ fill: 'var(--color-surface)', stroke: fill, strokeWidth: 1.5 }} />
          <path d={d} style={{ stroke: fill, fill: 'none', strokeLinecap: 'round', strokeLinejoin: 'round' }}
            strokeWidth={r * 0.35} />
        </g>
      );
    }

    case 'elevator': {
      // Filled square + up/down chevrons
      return (
        <g {...g}>
          {base}
          <rect x={x - r} y={y - r} width={2 * r} height={2 * r} rx={r * 0.2} style={stroked} />
          <path d={`M${x - r * 0.35} ${y - r * 0.08} l${r * 0.35} ${-r * 0.44} l${r * 0.35} ${r * 0.44}`}
            style={line} strokeWidth={r * 0.3} />
          <path d={`M${x - r * 0.35} ${y + r * 0.08} l${r * 0.35} ${r * 0.44} l${r * 0.35} ${-r * 0.44}`}
            style={line} strokeWidth={r * 0.3} />
        </g>
      );
    }

    case 'exit': {
      // Circle + right-pointing arrow
      return (
        <g {...g}>
          {base}
          <circle cx={x} cy={y} r={r} style={stroked} />
          <path d={`M${x - r * 0.42} ${y} h${r * 0.78}`} style={line} strokeWidth={r * 0.28} />
          <path d={`M${x + r * 0.18} ${y - r * 0.36} L${x + r * 0.52} ${y} L${x + r * 0.18} ${y + r * 0.36}`}
            style={line} strokeWidth={r * 0.28} />
        </g>
      );
    }

    case 'passage': {
      // Hexagon + dashed centre line
      const pts = Array.from({ length: 6 }, (_, i) => {
        const a = (Math.PI / 3) * i - Math.PI / 6;
        return `${x + r * 1.1 * Math.cos(a)},${y + r * 1.1 * Math.sin(a)}`;
      }).join(' ');
      return (
        <g {...g}>
          {base}
          <polygon points={pts} style={stroked} />
          <path d={`M${x - r * 0.48} ${y} h${r * 0.96}`}
            style={{ ...sk, strokeLinecap: 'round', strokeDasharray: `${r * 0.32} ${r * 0.26}` }}
            strokeWidth={r * 0.22} />
        </g>
      );
    }

    default:
      return (
        <g {...g}>
          {base}
          <circle cx={x} cy={y} r={r} style={stroked} />
        </g>
      );
  }
}
