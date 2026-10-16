import React, { forwardRef } from 'react';
import { cx } from './utils';
import { Spinner } from './Feedback';
import { Tooltip } from './Overlays';

export type ButtonVariant = 'primary' | 'secondary' | 'subtle' | 'ghost' | 'danger';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  /** md = 36px (44px на touch), lg = 44px (48px на touch). Высота — минимум: длинная подпись переносится. */
  size?: 'md' | 'lg';
  iconLeft?: React.ReactNode;
  loading?: boolean;
  fullWidth?: boolean;
  /** Только для danger: сплошная красная заливка (подтверждение удаления). */
  solid?: boolean;
}

/** Кнопка с обязательной текстовой подписью (children). */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'secondary', size = 'md', iconLeft, loading, fullWidth, solid, disabled, className, children, type = 'button', ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cx('ui-btn', `ui-btn--${variant}`, size === 'lg' && 'ui-btn--lg', fullWidth && 'ui-btn--full', solid && 'ui-btn--solid', loading && 'is-loading', className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <Spinner size={16} label="" /> : iconLeft}
      <span>{children}</span>
    </button>
  );
});

export interface IconButtonProps extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'aria-label'> {
  /** Обязателен: используется как aria-label и текст подсказки. */
  label: string;
  icon: React.ReactNode;
  variant?: 'secondary' | 'subtle' | 'ghost' | 'primary' | 'danger';
  /** Сторона показа подсказки. */
  tooltipSide?: 'top' | 'bottom';
}

/** Кнопка-иконка квадрат --control-h (36px, 44px на touch) для универсальных действий (закрыть, зум). */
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
