import React from 'react';
import { Button as HeroButton, buttonVariants } from '@heroui/react';
import { cn } from '../lib/utils';
import { Icon, type IconName } from './Icon';

/*
 * Product Button API (kind / size / loading / icon) on HeroUI 3.2.9.
 * At most one Primary per region; Danger only behind ConfirmDialog.
 * Inactive stays focusable (aria-disabled / isPending) so a tooltip can explain why.
 */
export type ButtonKind = 'primary' | 'secondary' | 'ghost' | 'danger';

const VARIANT: Record<ButtonKind, 'primary' | 'secondary' | 'ghost' | 'danger'> = {
  primary: 'primary',
  secondary: 'secondary',
  ghost: 'ghost',
  danger: 'danger',
};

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
  cn(
    buttonVariants({ variant: VARIANT[kind], size }),
    (disabled || loading) && 'cursor-not-allowed opacity-85',
    className,
  );

interface ButtonProps extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'onClick'> {
  kind?: ButtonKind;
  size?: 'md' | 'sm';
  icon?: IconName;
  loading?: boolean;
  onClick?: React.MouseEventHandler<HTMLButtonElement>;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      kind = 'secondary',
      size = 'md',
      icon,
      loading = false,
      disabled,
      className,
      children,
      type = 'button',
      onClick,
      ...rest
    },
    ref,
  ) => {
    const inactive = Boolean(disabled || loading);
    const { 'aria-busy': ariaBusy, ...heroRest } = rest;
    // SqlPage keeps the label still and marks busy without HeroUI isPending's spinner.
    const busy = Boolean(loading || ariaBusy);
    return (
      <HeroButton
        ref={ref}
        type={type}
        variant={VARIANT[kind]}
        size={size}
        // isPending marks data-pending + aria-disabled and keeps the button focusable.
        // Do not pass isDisabled: that sets native disabled and drops the reason tooltip.
        isPending={loading || undefined}
        aria-disabled={!loading && disabled ? true : undefined}
        onClick={inactive ? (event) => event.preventDefault() : onClick}
        className={cn(className)}
        {...heroRest}
        // HeroUI 3.2 drops aria-busy on the root; data-busy keeps SqlPage's still-label busy state.
        data-busy={busy || undefined}
        aria-busy={busy || undefined}
      >
        {loading ? <Icon name="refresh" className="animate-spin" /> : icon ? <Icon name={icon} /> : null}
        {children}
      </HeroButton>
    );
  },
);
Button.displayName = 'Button';
