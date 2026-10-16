import React, { forwardRef } from 'react';
import { cx } from './utils';
import { Spinner } from './Feedback';
import { Tooltip } from './Overlays';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  /** md = 44px, lg = 52px */
  size?: 'md' | 'lg';
  iconLeft?: React.ReactNode;
  loading?: boolean;
  fullWidth?: boolean;
}

/** Кнопка с обязательной текстовой подписью (children). */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'secondary', size = 'md', iconLeft, loading, fullWidth, disabled, className, children, type = 'button', ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cx('ui-btn', `ui-btn--${variant}`, size === 'lg' && 'ui-btn--lg', fullWidth && 'ui-btn--full', loading && 'is-loading', className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <Spinner size={20} label="" /> : iconLeft}
      <span>{children}</span>
    </button>
  );
});

export interface IconButtonProps extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'aria-label'> {
  /** Обязателен: используется как aria-label и текст подсказки. */
  label: string;
  icon: React.ReactNode;
  variant?: 'secondary' | 'ghost' | 'primary' | 'danger';
  /** Сторона показа подсказки. */
  tooltipSide?: 'top' | 'bottom';
}

/** Кнопка-иконка 44×44 для универсальных действий (закрыть, зум). */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, icon, variant = 'ghost', tooltipSide = 'bottom', className, type = 'button', ...rest },
  ref,
) {
  return (
    <Tooltip content={label} side={tooltipSide}>
      <button
        ref={ref}
        type={type}
        aria-label={label}
        className={cx('ui-btn', 'ui-btn--icon', `ui-btn--${variant}`, className)}
        {...rest}
      >
        {icon}
      </button>
    </Tooltip>
  );
});
