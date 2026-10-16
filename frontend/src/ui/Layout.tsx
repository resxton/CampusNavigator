import React from 'react';
import { cx } from './utils';

export interface CardProps extends Omit<React.HTMLAttributes<HTMLElement>, 'title'> {
  title?: React.ReactNode;
  /** Кнопки справа от заголовка. */
  actions?: React.ReactNode;
  /** Убрать внутренние отступы тела. */
  flush?: boolean;
  as?: 'section' | 'div' | 'article' | 'aside';
}

/** Карточка: рамка, радиус 12, заголовок + действия. */
export function Card({ title, actions, flush, as: Tag = 'section', className, children, ...rest }: CardProps) {
  return (
    <Tag className={cx('ui-card', className)} {...rest}>
      {(title || actions) && (
        <header className="ui-card__head">
          {title && <h3 className="ui-card__title">{title}</h3>}
          {actions && <div className="ui-card__actions">{actions}</div>}
        </header>
      )}
      <div className={cx('ui-card__body', flush && 'ui-card__body--flush')}>{children}</div>
    </Tag>
  );
}

export interface SectionProps extends Omit<React.HTMLAttributes<HTMLElement>, 'title'> {
  title: React.ReactNode;
  actions?: React.ReactNode;
}

/** Секция без рамки (внутри панелей): заголовок-подпись и содержимое. */
export function Section({ title, actions, className, children, ...rest }: SectionProps) {
  return (
    <section className={cx('ui-section', className)} {...rest}>
      <div className="ui-section__head">
        <h4 className="ui-section__title">{title}</h4>
        {actions && <div className="ui-card__actions">{actions}</div>}
      </div>
      <div className="ui-section__body">{children}</div>
    </section>
  );
}

export interface PanelProps extends Omit<React.HTMLAttributes<HTMLElement>, 'title'> {
  title?: React.ReactNode;
  actions?: React.ReactNode;
  /** Нижняя фиксированная область (кнопки «Сохранить/Отмена»). */
  footer?: React.ReactNode;
}

/** Панель-колонка: фиксированный заголовок, прокручиваемое тело, футер. */
export function Panel({ title, actions, footer, className, children, ...rest }: PanelProps) {
  return (
    <aside className={cx('ui-panel', className)} {...rest}>
      {(title || actions) && (
        <header className="ui-panel__head">
          {title && <h2 className="ui-panel__title">{title}</h2>}
          {actions && <div className="ui-card__actions">{actions}</div>}
        </header>
      )}
      <div className="ui-panel__body">{children}</div>
      {footer && <footer className="ui-panel__foot">{footer}</footer>}
    </aside>
  );
}

export function Divider({ vertical, className }: { vertical?: boolean; className?: string }) {
  return <div role="separator" aria-orientation={vertical ? 'vertical' : 'horizontal'} className={cx('ui-divider', vertical && 'ui-divider--v', className)} />;
}

export function VisuallyHidden({ children, as: Tag = 'span' }: { children: React.ReactNode; as?: 'span' | 'div' }) {
  return <Tag className="ui-vh">{children}</Tag>;
}

export interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  /** Основное действие (Button). */
  action?: React.ReactNode;
}

export function EmptyState({ icon, title, description, action }: EmptyStateProps) {
  return (
    <div className="ui-empty">
      {icon && <div className="ui-empty__icon">{icon}</div>}
      <div className="ui-empty__title">{title}</div>
      {description && <div className="ui-empty__desc">{description}</div>}
      {action}
    </div>
  );
}
