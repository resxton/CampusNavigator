import { useEffect, useState } from 'react';

/** Брейкпоинты. Те же значения используются в @media в CSS (tokens.css). */
export const BREAKPOINTS = {
  /** >= 1280 */ desktop: 1280,
  /** 1024–1279 */ compact: 1024,
  /** 768–1023 */ tablet: 768,
  /** < 768 */ phone: 0,
} as const;

export type Breakpoint = 'desktop' | 'compact' | 'tablet' | 'phone';

export function breakpointForWidth(width: number): Breakpoint {
  if (width >= BREAKPOINTS.desktop) return 'desktop';
  if (width >= BREAKPOINTS.compact) return 'compact';
  if (width >= BREAKPOINTS.tablet) return 'tablet';
  return 'phone';
}

/** Текущий брейкпоинт; обновляется при изменении размера окна. */
export function useBreakpoint(): Breakpoint {
  const [bp, setBp] = useState<Breakpoint>(() => breakpointForWidth(window.innerWidth));
  useEffect(() => {
    const onResize = () => setBp(breakpointForWidth(window.innerWidth));
    window.addEventListener('resize', onResize);
    onResize();
    return () => window.removeEventListener('resize', onResize);
  }, []);
  return bp;
}

/** true для phone и tablet (панели превращаются в drawer/sheet). */
export function isNarrow(bp: Breakpoint): boolean {
  return bp === 'phone' || bp === 'tablet';
}
