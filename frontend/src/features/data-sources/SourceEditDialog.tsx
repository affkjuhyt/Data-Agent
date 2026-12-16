import { useEffect } from 'react';
import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { Dialog } from '../../design-system/Dialog';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import {
  durationSeconds,
  getSourceSettings,
  patchSource,
  type SourceRow,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

/*
 * The settings SourcePatch takes that a person edits here. Host, database and the account are
 * the connect flow's (they are tested before anything is read); status is the row's own actions.
 */
const AUTHORITY = [
  { value: 'level_1', label: 'Cấp 1, nguồn gốc' },
  { value: 'level_2', label: 'Cấp 2, đối chiếu được' },
  { value: 'level_3', label: 'Cấp 3, tham khảo nội bộ' },
  { value: 'reference', label: 'Tham chiếu ngoài' },
] as const;

const settings = z.object({
  name: z.string().trim().min(1, 'Nhập tên nguồn.').max(200, 'Tối đa 200 ký tự.'),
  authority_level: z.enum(['level_1', 'level_2', 'level_3', 'reference']).nullable(),
  freshness_hours: z.coerce
    .number({ error: 'Nhập số giờ.' })
    .int('Số giờ là số nguyên.')
    .min(1, 'Ít nhất 1 giờ.')
    .max(24 * 31, 'Tối đa 744 giờ.')
    .nullable(),
  query_timeout_s: z.coerce.number().int().min(5, 'Ít nhất 5 giây.').max(3600, 'Tối đa 3600 giây.'),
  max_concurrency: z.coerce.number().int().min(1, 'Ít nhất 1.').max(64, 'Tối đa 64.'),
});

export function SourceEditDialog({ source, onClose }: { source: SourceRow; onClose: () => void }) {
  const current = useV1(['getSourceSettings', source.id], () => getSourceSettings(source.id));
  const form = useSchemaForm(settings, {
    name: source.name,
    authority_level: null,
    freshness_hours: null,
    query_timeout_s: 60,
    max_concurrency: 4,
  });
  const { reset } = form;
  useEffect(() => {
    const now = current.data;
    if (!now) return;
    const sla = durationSeconds(now.freshness_sla);
    reset({
      name: now.name,
      authority_level: (now.authority_level ?? null) as z.input<typeof settings>['authority_level'],
      freshness_hours: sla === null ? null : Math.round(sla / 3600),
      query_timeout_s: now.query_timeout_s,
      max_concurrency: now.max_concurrency,
    });
  }, [current.data, reset]);

  const save = useV1Mutation(
    (values: z.output<typeof settings>) =>
      patchSource(source.id, {
        name: values.name,
        authority_level: values.authority_level,
        freshness_sla: values.freshness_hours === null ? null : `PT${values.freshness_hours}H`,
        query_timeout_s: values.query_timeout_s,
        max_concurrency: values.max_concurrency,
      }),
    { invalidates: [['listSourceRows'], ['getSource'], ['getSourceSettings']], onSuccess: onClose },
  );
  const errors = form.formState.errors;

  return (
    <Dialog
      open
      title={`Sửa ${source.name}`}
      description="Máy chủ, cơ sở dữ liệu và tài khoản đổi ở trang kết nối, vì phải kiểm tra lại."
      onClose={onClose}
      onSubmit={form.handleSubmit((values) => save.run(values))}
      submitLabel="Lưu"
      submitting={save.pending}
      error={save.error?.message ?? current.error?.message}
    >
      <FormRow label="Tên" error={errors.name?.message}>
        {(ids) => (
          <Input
            id={ids.id}
            aria-describedby={ids.describedBy}
            aria-invalid={ids.invalid}
            autoComplete="off"
            {...form.register('name')}
          />
        )}
      </FormRow>
      <FormRow label="Thẩm quyền" hint="Nguồn cấp cao hơn thắng khi hai nguồn lệch số.">
        {() => (
          <Controller
            control={form.control}
            name="authority_level"
            render={({ field }) => (
              <Select
                label="Thẩm quyền"
                placeholder="Chưa xếp"
                value={field.value ?? null}
                onChange={field.onChange}
                options={AUTHORITY.map((option) => ({ ...option }))}
              />
            )}
          />
        )}
      </FormRow>
      <FormRow
        label="Hạn làm mới (giờ)"
        error={errors.freshness_hours?.message}
        hint="Quá hạn này, số liệu từ nguồn được ghi là cũ. Để trống: không hạn."
      >
        {(ids) => (
          <Input
            id={ids.id}
            type="number"
            inputMode="numeric"
            aria-describedby={ids.describedBy}
            aria-invalid={ids.invalid}
            {...form.register('freshness_hours', { setValueAs: (v) => (v === '' ? null : v) })}
          />
        )}
      </FormRow>
      <FormRow label="Giới hạn truy vấn (giây)" error={errors.query_timeout_s?.message}>
        {(ids) => (
          <Input
            id={ids.id}
            type="number"
            inputMode="numeric"
            aria-describedby={ids.describedBy}
            aria-invalid={ids.invalid}
            {...form.register('query_timeout_s')}
          />
        )}
      </FormRow>
      <FormRow label="Truy vấn song song" error={errors.max_concurrency?.message}>
        {(ids) => (
          <Input
            id={ids.id}
            type="number"
            inputMode="numeric"
            aria-describedby={ids.describedBy}
            aria-invalid={ids.invalid}
            {...form.register('max_concurrency')}
          />
        )}
      </FormRow>
    </Dialog>
  );
}
