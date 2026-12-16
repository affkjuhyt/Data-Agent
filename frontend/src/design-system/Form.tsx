import { zodResolver } from '@hookform/resolvers/zod';
import { useId, type ReactNode } from 'react';
import { useForm, type DefaultValues, type FieldValues } from 'react-hook-form';
import type { z } from 'zod';

/*
 * Forms are react-hook-form with a zod schema (shadcn's form pattern, without Radix). The schema
 * follows the api's request body (lib/v1/schema.ts): no field the api does not take, none it needs
 * left out. A failed submit focuses the first invalid field.
 */
export function useSchemaForm<S extends z.ZodType<FieldValues, FieldValues>>(
  schema: S,
  defaultValues: DefaultValues<z.input<S>>,
) {
  return useForm<z.input<S>, unknown, z.output<S>>({
    resolver: zodResolver(schema),
    defaultValues,
    mode: 'onTouched',
  });
}

/** One field of a dialog form: the label on the left, the control and its error on the right. */
export function FormRow({
  label,
  error,
  hint,
  children,
}: {
  label: string;
  error?: string;
  hint?: string;
  /** Renders the control with `field` spread on it: its id, description and invalid state. */
  children: (field: {
    id: string;
    'aria-describedby'?: string;
    'aria-invalid': boolean;
  }) => ReactNode;
}) {
  const id = useId();
  const messageId = useId();
  const message = error ?? hint;
  return (
    <div className="grid grid-cols-[160px_minmax(0,1fr)] items-start gap-x-4 gap-y-1 max-[639px]:grid-cols-1">
      <label htmlFor={id} className="pt-1.5 text-[13px] leading-5 text-foreground">
        {label}
      </label>
      <div className="flex min-w-0 flex-col gap-1">
        {children({
          id,
          'aria-describedby': message ? messageId : undefined,
          'aria-invalid': Boolean(error),
        })}
        {message && (
          <p
            id={messageId}
            className={error ? 'text-[12px] text-destructive' : 'text-[12px] text-muted-foreground'}
          >
            {message}
          </p>
        )}
      </div>
    </div>
  );
}
