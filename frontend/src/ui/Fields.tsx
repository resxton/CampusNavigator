import React, { forwardRef } from 'react';
import { cx, useFieldId } from './utils';
import { IconChevronDown, IconError } from './icons';

interface FieldShellProps {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  required?: boolean;
  children: React.ReactNode;
  className?: string;
}

function FieldShell({ id, label, hint, error, required, children, className }: FieldShellProps) {
  return (
    <div className={cx('ui-field', error && 'has-error', className)}>
      <label className="ui-field__label" htmlFor={id}>
        {label}
        {required && <span className="ui-field__req" aria-hidden="true"> *</span>}
      </label>
      {children}
      {hint && !error && <div className="ui-field__hint" id={`${id}-hint`}>{hint}</div>}
      {error && (
        <div className="ui-field__error" id={`${id}-err`} role="alert">
          <IconError size={18} /> <span>{error}</span>
        </div>
      )}
    </div>
  );
}

function describedBy(id: string, hint?: string, error?: string) {
  return error ? `${id}-err` : hint ? `${id}-hint` : undefined;
}

interface BaseFieldProps {
  /** Видимая подпись (обязательна). */
  label: string;
  hint?: string;
  error?: string;
  /** Класс на обёртке поля. */
  wrapperClassName?: string;
}

export interface TextFieldProps extends BaseFieldProps, Omit<React.InputHTMLAttributes<HTMLInputElement>, 'size'> {}

export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  { label, hint, error, wrapperClassName, id, className, required, ...rest }, ref,
) {
  const fid = useFieldId(id);
  return (
    <FieldShell id={fid} label={label} hint={hint} error={error} required={required} className={wrapperClassName}>
      <input ref={ref} id={fid} className={cx('ui-input', className)} required={required}
        aria-invalid={error ? true : undefined} aria-describedby={describedBy(fid, hint, error)} {...rest} />
    </FieldShell>
  );
});

export interface NumberFieldProps extends BaseFieldProps, Omit<React.InputHTMLAttributes<HTMLInputElement>, 'size' | 'type'> {
  /** Единица измерения, показывается справа внутри поля (например «м»). */
  unit?: string;
}

export const NumberField = forwardRef<HTMLInputElement, NumberFieldProps>(function NumberField(
  { label, hint, error, unit, wrapperClassName, id, className, required, ...rest }, ref,
) {
  const fid = useFieldId(id);
  return (
    <FieldShell id={fid} label={label} hint={hint} error={error} required={required} className={wrapperClassName}>
      <div className="ui-input-wrap">
        <input ref={ref} id={fid} type="number" inputMode="decimal" className={cx('ui-input', unit && 'ui-input--unit', className)}
          style={unit ? { paddingRight: `calc(${unit.length}ch + var(--space-6))`, ...rest.style } : rest.style}
          required={required} aria-invalid={error ? true : undefined} aria-describedby={describedBy(fid, hint, error)} {...rest} />
        {unit && <span className="ui-input__unit" aria-hidden="true">{unit}</span>}
      </div>
    </FieldShell>
  );
});

export interface SelectProps extends BaseFieldProps, Omit<React.SelectHTMLAttributes<HTMLSelectElement>, 'size'> {}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { label, hint, error, wrapperClassName, id, className, required, children, ...rest }, ref,
) {
  const fid = useFieldId(id);
  return (
    <FieldShell id={fid} label={label} hint={hint} error={error} required={required} className={wrapperClassName}>
      <div className="ui-input-wrap">
        <select ref={ref} id={fid} className={cx('ui-input', 'ui-select', className)} required={required}
          aria-invalid={error ? true : undefined} aria-describedby={describedBy(fid, hint, error)} {...rest}>
          {children}
        </select>
        <IconChevronDown className="ui-select__chev" size={18} />
      </div>
    </FieldShell>
  );
});

export interface TextareaProps extends BaseFieldProps, React.TextareaHTMLAttributes<HTMLTextAreaElement> {}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { label, hint, error, wrapperClassName, id, className, required, rows = 3, ...rest }, ref,
) {
  const fid = useFieldId(id);
  return (
    <FieldShell id={fid} label={label} hint={hint} error={error} required={required} className={wrapperClassName}>
      <textarea ref={ref} id={fid} rows={rows} className={cx('ui-input', 'ui-textarea', className)} required={required}
        aria-invalid={error ? true : undefined} aria-describedby={describedBy(fid, hint, error)} {...rest} />
    </FieldShell>
  );
});

export interface CheckboxProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type' | 'size'> {
  label: string;
  hint?: string;
}

export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { label, hint, className, id, ...rest }, ref,
) {
  const fid = useFieldId(id);
  return (
    <label className={cx('ui-check', className)} htmlFor={fid}>
      <input ref={ref} id={fid} type="checkbox" className="ui-check__input" aria-describedby={hint ? `${fid}-hint` : undefined} {...rest} />
      <span className="ui-check__box" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12.5l4.5 4.5L19 7" /></svg>
      </span>
      <span className="ui-check__text">
        {label}
        {hint && <span className="ui-field__hint" id={`${fid}-hint`}>{hint}</span>}
      </span>
    </label>
  );
});

export interface ToggleProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  /** Подпись справа от переключателя. */
  label: string;
  hint?: string;
  disabled?: boolean;
  id?: string;
  className?: string;
}

/** Переключатель-switch (role="switch"), зона нажатия не меньше --hit-min. */
export const Toggle = forwardRef<HTMLButtonElement, ToggleProps>(function Toggle(
  { checked, onChange, label, hint, disabled, id, className }, ref,
) {
  const fid = useFieldId(id);
  return (
    <div className={cx('ui-toggle', className)}>
      <button ref={ref} type="button" role="switch" id={fid} aria-checked={checked} disabled={disabled}
        aria-labelledby={`${fid}-l`} aria-describedby={hint ? `${fid}-h` : undefined}
        className="ui-toggle__btn" onClick={() => onChange(!checked)}>
        <span className="ui-toggle__track" aria-hidden="true"><span className="ui-toggle__thumb" /></span>
      </button>
      <label className="ui-toggle__text" id={`${fid}-l`} onClick={() => !disabled && onChange(!checked)}>
        {label}
        {hint && <span className="ui-field__hint" id={`${fid}-h`}>{hint}</span>}
      </label>
    </div>
  );
});

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
  icon?: React.ReactNode;
  disabled?: boolean;
}

export interface SegmentedControlProps<T extends string> {
  value: T;
  onChange: (value: T) => void;
  options: Array<SegmentedOption<T>>;
  /** Доступное имя группы. */
  ariaLabel: string;
  fullWidth?: boolean;
  className?: string;
}

/** Группа взаимоисключающих вариантов (radiogroup, стрелки переключают). */
export function SegmentedControl<T extends string>({ value, onChange, options, ariaLabel, fullWidth, className }: SegmentedControlProps<T>) {
  const enabled = options.filter((o) => !o.disabled);
  const onKey = (e: React.KeyboardEvent) => {
    const dir = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
    if (!dir) return;
    e.preventDefault();
    const i = enabled.findIndex((o) => o.value === value);
    const next = enabled[(i + dir + enabled.length) % enabled.length];
    onChange(next.value);
    (e.currentTarget.querySelector(`[data-value="${next.value}"]`) as HTMLElement | null)?.focus();
  };
  return (
    <div role="radiogroup" aria-label={ariaLabel} className={cx('ui-seg', fullWidth && 'ui-seg--full', className)} onKeyDown={onKey}>
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={o.value === value} data-value={o.value}
          tabIndex={o.value === value ? 0 : -1} disabled={o.disabled} className="ui-seg__item" onClick={() => onChange(o.value)}>
          {o.icon}
          <span>{o.label}</span>
        </button>
      ))}
    </div>
  );
}
