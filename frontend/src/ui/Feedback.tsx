import React from 'react';
import { cx } from './utils';
import { IconCheckCircle, IconError, IconInfo, IconWarning, IconClose } from './icons';

export type Tone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger';

export interface BadgeProps {
  tone?: Tone;
  /** Иконка слева — не полагайтесь только на цвет. */
  icon?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

/** Небольшая метка статуса. */
export function Badge({ tone = 'neutral', icon, children, className }: BadgeProps) {
  return <span className={cx('ui-badge', `ui-badge--${tone}`, className)}>{icon}{children}</span>;
}

export interface ChipProps {
  children: React.ReactNode;
  icon?: React.ReactNode;
  selected?: boolean;
  /** Если задан onClick — чип интерактивный (зона не меньше --control-h). */
  onClick?: () => void;
  /** Если задан — рядом показывается кнопка удаления. */
  onRemove?: () => void;
  removeLabel?: string;
  disabled?: boolean;
}

export function Chip({ children, icon, selected, onClick, onRemove, removeLabel = 'Удалить', disabled }: ChipProps) {
  const body = <>{icon}<span>{children}</span></>;
  return (
    <span className={cx('ui-chip', selected && 'is-selected')}>
      {onClick ? (
        <button type="button" className="ui-chip__main" aria-pressed={selected} onClick={onClick} disabled={disabled}>{body}</button>
      ) : (
        <span className="ui-chip__main ui-chip__main--static">{body}</span>
      )}
      {onRemove && (
        <button type="button" className="ui-chip__remove" aria-label={`${removeLabel}: ${typeof children === 'string' ? children : ''}`} onClick={onRemove} disabled={disabled}>
          <IconClose size={18} />
        </button>
      )}
    </span>
  );
}

export type AlertTone = 'info' | 'success' | 'warning' | 'danger';
const ALERT_ICON: Record<AlertTone, React.ReactNode> = {
  info: <IconInfo size={22} />,
  success: <IconCheckCircle size={22} />,
  warning: <IconWarning size={22} />,
  danger: <IconError size={22} />,
};

export interface AlertProps {
  tone?: AlertTone;
  title?: string;
  children?: React.ReactNode;
  /** Кнопки/ссылки действий под текстом. */
  actions?: React.ReactNode;
  onClose?: () => void;
  className?: string;
}

/** Встроенное сообщение: иконка + текст (смысл не только цветом). danger/warning читаются как alert. */
export function Alert({ tone = 'info', title, children, actions, onClose, className }: AlertProps) {
  return (
    <div className={cx('ui-alert', `ui-alert--${tone}`, className)} role={tone === 'danger' || tone === 'warning' ? 'alert' : 'status'}>
      <span className="ui-alert__icon">{ALERT_ICON[tone]}</span>
      <div className="ui-alert__body">
        {title && <div className="ui-alert__title">{title}</div>}
        {children && <div className="ui-alert__text">{children}</div>}
        {actions && <div className="ui-alert__actions">{actions}</div>}
      </div>
      {onClose && (
        <button type="button" className="ui-alert__close" aria-label="Закрыть сообщение" onClick={onClose}><IconClose size={18} /></button>
      )}
    </div>
  );
}
/** Синоним для Alert. */
export const InlineMessage = Alert;

export function Spinner({ size = 24, label = 'Загрузка…' }: { size?: number; label?: string }) {
  return (
    <span className="ui-spinner" style={{ width: size, height: size }} role={label ? 'status' : undefined} aria-label={label || undefined}
      aria-hidden={label ? undefined : true} />
  );
}

export function Skeleton({ width, height = 16, radius, className }: { width?: number | string; height?: number | string; radius?: number | string; className?: string }) {
  return <span className={cx('ui-skeleton', className)} style={{ width, height, borderRadius: radius }} aria-hidden="true" />;
}

/** Горячая клавиша: <Kbd>Ctrl</Kbd>+<Kbd>Z</Kbd> */
export function Kbd({ children }: { children: React.ReactNode }) {
  return <kbd className="ui-kbd">{children}</kbd>;
}
