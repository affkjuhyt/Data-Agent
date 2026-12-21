import React from 'react';
import { cva } from 'class-variance-authority';
import { cn } from '../lib/utils';
import { Icon, type IconName } from './Icon';

/*
 * shadcn's Button with the product API (kind / size / loading / icon). At most one primary per
 * region; danger only behind ConfirmDialog. An inactive button stays focusable (aria-disabled,
 * never native disabled) so a tooltip can still say why.
 */
export type ButtonKind = 'primary' | 'secondary' | 'ghost' | 'danger';

const variants = cva(
  'inline-flex shrink-0 cursor-pointer items-center justify-center gap-1.5 whitespace-nowrap rounded-md font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring aria-disabled:cursor-not-allowed aria-disabled:opacity-55 [&_svg]:size-4 [&_svg]:shrink-0',
  {
    variants: {
      kind: {
        primary: 'bg-primary text-primary-foreground hover:bg-primary-hover',
        secondary: 'border border-input bg-card text-foreground hover:bg-accent',
        ghost: 'text-foreground hover:bg-accent',
        danger: 'bg-destructive text-primary-foreground hover:bg-destructive/90',
      },
      size: { md: 'h-8 px-3 text-[13px]', sm: 'h-7 px-2 text-[12px]' },
    },
  },
);

/** The look of a Button, for an element that must be something else (a link: LinkButton). */
export const buttonClass = ({
  kind = 'secondary',
  size = 'md',
  disabled = false,
  loading = false,
  className,
}: {
  kind?: ButtonKind;
  size?: 'md' | 'sm';
  disabled?: boolean;
  loading?: boolean;
  className?: string;
}) =>
  cn(variants({ kind, size }), (disabled || loading) && 'cursor-not-allowed opacity-55', className);

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  kind?: ButtonKind;
  size?: 'md' | 'sm';
  icon?: IconName;
  loading?: boolean;
  /** Text that may be long (a name, a question): wraps and grows instead of running out. */
  wrap?: boolean;
}

const WRAPS = 'h-auto shrink justify-start whitespace-normal py-1 text-left';

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      kind = 'secondary',
      size = 'md',
      icon,
      loading = false,
      wrap = false,
      disabled,
      className,
      children,
      type = 'button',
      onClick,
      'aria-busy': ariaBusy,
      ...rest
    },
    ref,
  ) => {
    const inactive = Boolean(disabled || loading);
    // A page can mark busy without the spinner (SqlPage keeps its label still).
    const busy = Boolean(loading || ariaBusy);
    return (
      <button
        ref={ref}
        type={type}
        aria-disabled={inactive || undefined}
        data-pending={loading || undefined}
        data-busy={busy || undefined}
        aria-busy={busy || undefined}
        onClick={inactive ? (event) => event.preventDefault() : onClick}
        className={cn(
          variants({ kind, size }),
          wrap && WRAPS,
          wrap && (size === 'sm' ? 'min-h-7' : 'min-h-8'),
          className,
        )}
        {...rest}
      >
        {loading ? (
          <Icon name="refresh" className="animate-spin" />
        ) : icon ? (
          <Icon name={icon} />
        ) : null}
        {children}
      </button>
    );
  },
);
Button.displayName = 'Button';
