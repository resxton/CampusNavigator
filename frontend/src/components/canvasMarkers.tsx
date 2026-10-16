import React from 'react';

/** Масштабы контр-компенсации: экранный размер маркеров/подписей слабо зависит от zoom (как на картах). */
export function markerScale(zoom: number): number {
  return Math.min(1.3, Math.max(0.72, 0.62 + 0.38 * zoom));
}
export function labelScale(zoom: number): number {
  return Math.min(1.15, Math.max(0.92, 0.88 + 0.12 * zoom));
}

/** Группа в мировой точке (x, y); внутри 1 единица = 1 экранный px × screenScale. */
export function Anchored({ x, y, zoom, screenScale, className, children, style, ...rest }: {
  x: number; y: number; zoom: number; screenScale: number;
  className?: string; children: React.ReactNode;
} & Omit<React.SVGProps<SVGGElement>, 'x' | 'y' | 'children'>) {
  return (
    <g className={className} style={{ transform: `translate(${x}px, ${y}px) scale(${screenScale / zoom})`, ...style }} {...rest}>
      {children}
    </g>
  );
}

// ---- Измерение текста подписей (кэш) ----
let ctx2d: CanvasRenderingContext2D | null | undefined;
const widthCache = new Map<string, number>();
export function textWidth(text: string, weight = 500, size = 13): number {
  const key = `${weight}|${size}|${text}`;
  const hit = widthCache.get(key);
  if (hit !== undefined) return hit;
  if (ctx2d === undefined) {
    try { ctx2d = document.createElement('canvas').getContext('2d'); } catch { ctx2d = null; }
  }
  let w: number;
  if (ctx2d) {
    ctx2d.font = `${weight} ${size}px Inter, "SF Pro Text", system-ui, sans-serif`;
    w = ctx2d.measureText(text).width;
  } else {
    w = text.length * size * 0.56;
  }
  widthCache.set(key, w);
  return w;
}

export const CHIP_H = 22;
export const CHIP_PAD_X = 8;

/** Плашка с текстом; (cx, cy) — центр, единицы локальные. */
export function LabelChip({ cx, cy, text, tone = 'chip', textW }: {
  cx: number; cy: number; text: string; tone?: 'chip' | 'measure'; textW?: number;
}) {
  const w = (textW ?? textWidth(text, tone === 'measure' ? 600 : 500)) + CHIP_PAD_X * 2;
  return (
    <g className={tone === 'measure' ? 'cv-chip--measure' : undefined} pointerEvents="none">
      <rect className="cv-chip-bg" x={cx - w / 2} y={cy - CHIP_H / 2} width={w} height={CHIP_H} rx={6} />
      <text className="cv-chip-text" x={cx} y={cy} textAnchor="middle" dominantBaseline="central">{text}</text>
    </g>
  );
}
