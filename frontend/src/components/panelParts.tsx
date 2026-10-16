import React, { useEffect, useId, useRef } from 'react';
import { IconButton, IconClose } from '../ui';
import './panels.css';

/** Выбор цвета: крупное поле + видимый код цвета. */
export function ColorField({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const id = useId();
  return (
    <div className="pn-color">
      <label className="ui-field__label" htmlFor={id}>{label}</label>
      <div className="pn-color__row">
        <input id={id} type="color" className="pn-color__input" value={value} onChange={(e) => onChange(e.target.value)} />
        <code className="pn-color__code">{value.toUpperCase()}</code>
      </div>
    </div>
  );
}

interface FloatPanelProps {
  title: string;
  onClose: () => void;
  footer?: React.ReactNode;
  children: React.ReactNode;
}

/**
 * Немодальная панель поверх плана (справа; на телефоне — нижний лист).
 * Холст остаётся доступным. Положение настраивается переменными --pn-float-top / --pn-float-right.
 */
export function FloatPanel({ title, onClose, footer, children }: FloatPanelProps) {
  const ref = useRef<HTMLElement>(null);
  const titleId = useId();
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus({ preventScroll: true });
    return () => { prev?.focus?.({ preventScroll: true }); };
  }, []);
  return (
    <section
      ref={ref}
      tabIndex={-1}
      role="region"
      aria-labelledby={titleId}
      className="pn-float"
      onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } }}
    >
      <header className="pn-float__head">
        <h2 id={titleId} className="pn-float__title">{title}</h2>
        <IconButton label="Закрыть" icon={<IconClose />} onClick={onClose} />
      </header>
      <div className="pn-float__body">{children}</div>
      {footer && <footer className="pn-float__foot">{footer}</footer>}
    </section>
  );
}

/** Подпись узла для списков: «Лестница «А»» или «Лестница (x, y)». */
export function nodeTitle(typeLabel: string, name?: string | null, x?: number, y?: number): string {
  if (name && name.trim()) return `${typeLabel} «${name.trim()}»`;
  return x != null && y != null ? `${typeLabel} (${Math.round(x)}, ${Math.round(y)})` : typeLabel;
}
