import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { Dialog } from '../../design-system/Dialog';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { RadioGroup, RadioOption } from '../../design-system/Radio';
import { Select } from '../../design-system/Select';
import { parseNumber } from '../../lib/formatVN';
import { listDatasets } from '../../lib/v1/api';
import {
  createQualityRule,
  RULE_KIND,
  RULE_SEVERITY,
  type RuleSeverity,
} from '../../lib/v1/dataProducts';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

/*
 * What QualityRuleCreate takes. Only the checks whose parameters this form asks for are offered;
 * the others (a list, a sum, freshness, SQL) need their own and are added by the data-quality agent.
 */
const KINDS = ['not_null', 'unique', 'range'] as const;
const BOUNDS_MISSING = 'Nhập giá trị nhỏ nhất và lớn nhất.';

const newRule = z
  .object({
    dataset_id: z.string().min(1, 'Chọn bảng.'),
    column_name: z.string().trim().min(1, 'Nhập cột.'),
    kind: z.enum(KINDS),
    min: z.string(),
    max: z.string(),
    severity: z.enum(['block', 'warn']),
  })
  .superRefine((rule, ctx) => {
    if (rule.kind !== 'range') return;
    const missing = (['min', 'max'] as const).find((end) => parseNumber(rule[end]) === null);
    if (missing) ctx.addIssue({ code: 'custom', path: [missing], message: BOUNDS_MISSING });
  })
  .transform(({ min, max, ...rule }) => ({
    ...rule,
    ...(rule.kind === 'range' && { params: { min: parseNumber(min), max: parseNumber(max) } }),
  }));

export function AddRuleDialog({
  onClose,
  onAdded,
}: {
  onClose: () => void;
  onAdded: (name: string) => void;
}) {
  const datasets = useV1(['listDatasets'], listDatasets);
  const form = useSchemaForm(newRule, {
    dataset_id: '',
    column_name: '',
    kind: 'not_null',
    min: '',
    max: '',
    severity: 'block',
  });
  const create = useV1Mutation(createQualityRule, {
    invalidates: [['listQualityRules']],
    onSuccess: (_, rule) => {
      const table = datasets.data?.items.find((d) => d.id === rule.dataset_id)?.display_name;
      onAdded(`${RULE_KIND[rule.kind]} (${table}.${rule.column_name})`);
    },
  });
  const errors = form.formState.errors;
  const kind = form.watch('kind');

  return (
    <Dialog
      open
      title="Thêm quy tắc"
      description="Quy tắc chạy sau mỗi lần nạp và mỗi lần pipeline chạy."
      submitLabel="Thêm quy tắc"
      submitting={create.pending}
      error={create.error?.message}
      onSubmit={form.handleSubmit((rule) => create.run(rule))}
      onClose={onClose}
    >
      <FormRow label="Bảng" error={errors.dataset_id?.message}>
        {() => (
          <Controller
            control={form.control}
            name="dataset_id"
            render={({ field }) => (
              <Select
                label="Bảng"
                value={field.value || null}
                placeholder="Chọn bảng"
                onChange={field.onChange}
                options={(datasets.data?.items ?? []).map((d) => ({
                  value: d.id,
                  label: d.display_name,
                }))}
              />
            )}
          />
        )}
      </FormRow>
      <FormRow label="Cột" error={errors.column_name?.message}>
        {(field) => (
          <Input {...field} placeholder="outstanding_amt" {...form.register('column_name')} />
        )}
      </FormRow>
      <FormRow label="Kiểm tra">
        {() => (
          <Controller
            control={form.control}
            name="kind"
            render={({ field }) => (
              <Select
                label="Kiểm tra"
                value={field.value}
                onChange={field.onChange}
                options={KINDS.map((k) => ({ value: k, label: RULE_KIND[k] }))}
              />
            )}
          />
        )}
      </FormRow>
      {kind === 'range' && (
        <>
          <FormRow label="Nhỏ nhất" error={errors.min?.message}>
            {(field) => <Input {...field} placeholder="0" {...form.register('min')} />}
          </FormRow>
          <FormRow label="Lớn nhất" error={errors.max?.message}>
            {(field) => <Input {...field} placeholder="100" {...form.register('max')} />}
          </FormRow>
        </>
      )}
      <FormRow label="Mức">
        {() => (
          <Controller
            control={form.control}
            name="severity"
            render={({ field }) => (
              <RadioGroup<RuleSeverity>
                label="Mức"
                orientation="horizontal"
                value={field.value}
                onChange={field.onChange}
                className="pt-1.5"
              >
                <RadioOption value="block">{RULE_SEVERITY.block}</RadioOption>
                <RadioOption value="warn">{RULE_SEVERITY.warn}</RadioOption>
              </RadioGroup>
            )}
          />
        )}
      </FormRow>
    </Dialog>
  );
}
