import React, { cloneElement, createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { cx, useOverlayFocus } from './utils';
import { IconClose } from './icons';
import { Alert, type AlertTone } from './Feedback';

/* ---------------- Tooltip ---------------- */

export interface TooltipProps {
  content: string;
  side?: 'top' | 'bottom';
  /** Единственный элемент-триггер (кнопка и т.п.). */
  children: React.ReactElement<Record<string, unknown>>;
}

/** Подсказка: показ по hover и по фокусу, скрытие по Esc. Связь через aria-describedby. */
export function Tooltip({ content, side = 'bottom', children }: TooltipProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const show = () => setOpen(true);
  const hide = () => setOpen(false);
  const childProps = children.props as { onKeyDown?: (e: React.KeyboardEvent) => void };
  return (
    <span className="ui-tip" onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide}>
      {cloneElement(children, {
        'aria-describedby': open ? id : undefined,
        onKeyDown: (e: React.KeyboardEvent) => { if (e.key === 'Escape') hide(); childProps.onKeyDown?.(e); },
      })}
      {open && <span id={id} role="tooltip" className={cx('ui-tip__bubble', `ui-tip__bubble--${side}`)}>{content}</span>}
    </span>
  );
}

/* ---------------- Dialog ---------------- */

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  /** sm 400 / md 560 / lg 760 px. На phone — на весь экран. */
  size?: 'sm' | 'md' | 'lg';
  /** Кнопки внизу (Button). */
  footer?: React.ReactNode;
  /** Закрывать по клику на фон. По умолчанию true. */
  dismissOnOverlay?: boolean;
  children: React.ReactNode;
}

/** Модальное окно: focus trap, Esc, aria-modal, возврат фокуса. Элемент с data-autofocus получает фокус первым. */
export function Dialog({ open, onClose, title, size = 'md', footer, dismissOnOverlay = true, children }: DialogProps) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useOverlayFocus(open, ref, onClose);
  useScrollLock(open);
  if (!open) return null;
  return createPortal(
    <div className="ui-overlay ui-overlay--dialog" onMouseDown={(e) => { if (dismissOnOverlay && e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} className={cx('ui-dialog', `ui-dialog--${size}`)}>
        <header className="ui-dialog__head">
          <h2 id={titleId} className="ui-dialog__title">{title}</h2>
          <button type="button" className="ui-btn ui-btn--icon ui-btn--ghost" aria-label="Закрыть" onClick={onClose}><IconClose /></button>
        </header>
        <div className="ui-dialog__body">{children}</div>
        {footer && <footer className="ui-dialog__foot">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

/* ---------------- Drawer ---------------- */

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  title: string;
  /** Сторона на широких экранах; на phone всегда нижний «sheet». */
  side?: 'right' | 'left';
  footer?: React.ReactNode;
  children: React.ReactNode;
}

export function Drawer({ open, onClose, title, side = 'right', footer, children }: DrawerProps) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useOverlayFocus(open, ref, onClose);
  useScrollLock(open);
  if (!open) return null;
  return createPortal(
    <div className="ui-overlay ui-overlay--drawer" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} className={cx('ui-drawer', `ui-drawer--${side}`)}>
        <header className="ui-dialog__head">
          <h2 id={titleId} className="ui-dialog__title">{title}</h2>
          <button type="button" className="ui-btn ui-btn--icon ui-btn--ghost" aria-label="Закрыть" onClick={onClose}><IconClose /></button>
        </header>
        <div className="ui-dialog__body">{children}</div>
        {footer && <footer className="ui-dialog__foot">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

function useScrollLock(open: boolean) {
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = prev; };
  }, [open]);
}

/* ---------------- Toast ---------------- */

interface ToastItem { id: number; tone: AlertTone; message: string; }
interface ToastApi { show: (message: string, tone?: AlertTone, durationMs?: number) => void; }

const ToastCtx = createContext<ToastApi | null>(null);

/** Оберните приложение: <ToastProvider>…</ToastProvider>, затем const toast = useToast(); toast.show('Сохранено', 'success'). */
export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const counter = useRef(0);
  const dismiss = useCallback((id: number) => setItems((l) => l.filter((t) => t.id !== id)), []);
  const show = useCallback((message: string, tone: AlertTone = 'info', durationMs = 6000) => {
    const id = ++counter.current;
    setItems((l) => [...l, { id, tone, message }]);
    if (durationMs > 0) window.setTimeout(() => dismiss(id), durationMs);
  }, [dismiss]);
  const api = useMemo(() => ({ show }), [show]);
  return (
    <ToastCtx.Provider value={api}>
      {children}
      {createPortal(
        <div className="ui-toasts" aria-live="polite">
          {items.map((t) => (
            <Alert key={t.id} tone={t.tone} className="ui-toast" onClose={() => dismiss(t.id)}>{t.message}</Alert>
          ))}
        </div>,
        document.body,
      )}
    </ToastCtx.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastCtx);
  if (!ctx) throw new Error('useToast: оберните приложение в <ToastProvider>');
  return ctx;
}
