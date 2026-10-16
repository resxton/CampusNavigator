import React, { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Button, IconButton, IconCheck, IconChevronDown, cx } from '../ui';

const CloseContext = createContext<() => void>(() => undefined);

interface PopoverMenuProps {
  /** Подпись кнопки-триггера (видимый текст). */
  label: React.ReactNode;
  /** Доступное имя меню (aria-label у списка). */
  menuLabel: string;
  icon?: React.ReactNode;
  variant?: 'secondary' | 'subtle' | 'ghost';
  triggerClassName?: string;
  align?: 'start' | 'end';
  /** Показывать шеврон справа от подписи. */
  chevron?: boolean;
  /** Кнопка-иконка без видимой подписи (label остаётся доступным именем и подсказкой). */
  iconOnly?: boolean;
  /** Панель с произвольным содержимым (переключатели и т.п.): role=dialog вместо role=menu. */
  panel?: boolean;
  children: React.ReactNode;
}

/** Выпадающее меню: Esc закрывает, стрелки вверх/вниз перемещают фокус, клик вне — закрывает. */
export function PopoverMenu({
  label, menuLabel, icon, variant = 'secondary', triggerClassName, align = 'start', chevron = true, iconOnly, panel, children,
}: PopoverMenuProps) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const [pos, setPos] = useState<React.CSSProperties>({});

  // Меню рисуется порталом в body с position: fixed — иначе его обрезают предки с overflow
  // (например, строка действий с горизонтальной прокруткой).
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const rect = triggerRef.current?.getBoundingClientRect();
      if (!rect) return;
      const margin = 16;
      const style: React.CSSProperties = {
        top: rect.bottom + 4,
        maxHeight: Math.max(160, window.innerHeight - rect.bottom - margin - 4),
      };
      if (align === 'end') style.right = Math.max(margin, window.innerWidth - rect.right);
      else style.left = Math.max(margin, Math.min(rect.left, window.innerWidth - 260 - margin));
      setPos(style);
    };
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); };
  }, [open, align]);

  const close = (restoreFocus = true) => {
    setOpen(false);
    if (restoreFocus) triggerRef.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    const first = menuRef.current?.querySelector<HTMLElement>(panel ? 'button:not(:disabled), [role="switch"]' : '[role^="menuitem"]:not(:disabled)');
    first?.focus();
  }, [open]);

  const onMenuKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { e.stopPropagation(); close(); return; }
    if (panel) return;
    if (e.key === 'Tab') { setOpen(false); return; }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'Home' && e.key !== 'End') return;
    e.preventDefault();
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]:not(:disabled)') ?? []);
    if (!items.length) return;
    const idx = items.indexOf(document.activeElement as HTMLElement);
    let next = idx;
    if (e.key === 'ArrowDown') next = (idx + 1) % items.length;
    if (e.key === 'ArrowUp') next = (idx - 1 + items.length) % items.length;
    if (e.key === 'Home') next = 0;
    if (e.key === 'End') next = items.length - 1;
    items[next].focus();
  };

  return (
    <span className="pm">
      {iconOnly ? (
        <IconButton
          ref={triggerRef}
          label={menuLabel}
          icon={icon}
          variant={variant}
          className={triggerClassName}
          aria-haspopup={panel ? 'dialog' : 'menu'}
          aria-expanded={open}
          aria-controls={open ? menuId : undefined}
          onClick={() => setOpen(v => !v)}
        />
      ) : (
        <Button
          ref={triggerRef}
          variant={variant}
          className={triggerClassName}
          iconLeft={icon}
          aria-haspopup={panel ? 'dialog' : 'menu'}
          aria-expanded={open}
          aria-controls={open ? menuId : undefined}
          onClick={() => setOpen(v => !v)}
        >
          {label}
          {chevron && <IconChevronDown size={18} />}
        </Button>
      )}
      {open && createPortal(
        <>
          <div className="pm__scrim" onMouseDown={() => close(false)} />
          <div
            id={menuId}
            ref={menuRef}
            role={panel ? 'dialog' : 'menu'}
            aria-label={menuLabel}
            className={cx('pm__menu', panel && 'pm__menu--panel')}
            style={pos}
            onKeyDown={onMenuKeyDown}
          >
            <CloseContext.Provider value={() => close()}>{children}</CloseContext.Provider>
          </div>
        </>,
        document.body,
      )}
    </span>
  );
}

interface MenuItemProps {
  children: React.ReactNode;
  onSelect: () => void;
  icon?: React.ReactNode;
  /** Для списка вариантов: отмечает текущий. */
  selected?: boolean;
  danger?: boolean;
  disabled?: boolean;
  /** Дополнительный текст справа (например, число проблем). */
  trailing?: React.ReactNode;
}

export function MenuItem({ children, onSelect, icon, selected, danger, disabled, trailing }: MenuItemProps) {
  const close = useContext(CloseContext);
  return (
    <button
      type="button"
      role={selected === undefined ? 'menuitem' : 'menuitemradio'}
      aria-checked={selected === undefined ? undefined : selected}
      disabled={disabled}
      className={cx('pm__item', selected && 'is-selected', danger && 'pm__item--danger')}
      onClick={() => { close(); onSelect(); }}
    >
      {icon && <span className="pm__item-icon">{icon}</span>}
      <span className="pm__item-text">{children}</span>
      {trailing}
      {selected && <IconCheck size={20} />}
    </button>
  );
}

export function MenuSeparator() {
  return <div role="separator" className="pm__sep" />;
}

export function MenuHeading({ children }: { children: React.ReactNode }) {
  return <div className="pm__heading">{children}</div>;
}
