import { z } from 'zod';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import { Textarea } from '../../design-system/Textarea';
import { listDatasets } from '../../lib/v1/api';
import { createPipeline, type Pipeline } from '../../lib/v1/dataPrep';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

export const NEW_PIPELINE = 'Pipeline mới';
const MAX_INPUTS = 50;

/* What PipelineCreate takes from a person: steps are the agent's, from the instruction. */
const newPipeline = z.object({
  name: z.string().trim().min(1, 'Đặt tên pipeline.').max(200, 'Tối đa 200 ký tự.'),
  inputs: z
    .array(z.string())
    .transform((ids) => ids.filter(Boolean))
    .pipe(
      z
        .array(z.string())
        .min(1, 'Chọn ít nhất một bảng đầu vào.')
        .max(MAX_INPUTS, `Tối đa ${MAX_INPUTS} bảng.`),
    ),
  instruction: z.string().max(4000, 'Tối đa 4000 ký tự.'),
  scope: z.enum(['personal', 'data_space']),
});

export function NewPipelineDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (p: Pipeline) => void;
}) {
  const datasets = useV1(['listDatasets'], listDatasets);
  const form = useSchemaForm(newPipeline, {
    name: '',
    inputs: [''],
    instruction: '',
    scope: 'personal',
  });
  const inputs = form.watch('inputs');
  const options = (datasets.data?.items ?? []).map((d) => ({
    value: d.id,
    label: `${d.schema_name}.${d.table_name}`,
  }));
  const create = useV1Mutation(
    (values: z.output<typeof newPipeline>) =>
      createPipeline(
        {
          name: values.name,
          input_dataset_ids: values.inputs,
          instruction: values.instruction.trim() || null,
          scope: values.scope,
        },
        new Map(options.map((o) => [o.value, o.label])),
      ),
    { invalidates: [['listPipelines']], onSuccess: onCreated },
  );
  const errors = form.formState.errors;

  return (
    <Dialog
      open
      title={NEW_PIPELINE}
      description="Agent Chuẩn bị dữ liệu dựng các bước từ mô tả; agent chỉ đọc bảng đầu vào, không ghi vào nguồn."
      onClose={onClose}
      onSubmit={form.handleSubmit((values) => create.run(values))}
      submitLabel="Tạo và mô tả bước"
      submitting={create.pending}
      error={create.error?.message ?? datasets.error?.message}
    >
      <FormRow label="Tên" error={errors.name?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('name')} />}
      </FormRow>
      <FormRow label="Bảng đầu vào" error={errors.inputs?.message ?? errors.inputs?.root?.message}>
        {() => (
          <div className="flex flex-col gap-2">
            {inputs.map((value, index) => (
              <div key={index} className="flex items-center gap-2">
                <Select
                  className="min-w-0 flex-1"
                  label={`Bảng đầu vào ${index + 1}`}
                  placeholder={datasets.data ? 'Chọn bảng…' : 'Đang tải bảng…'}
                  value={value || null}
                  options={options}
                  onChange={(id) =>
                    form.setValue(
                      'inputs',
                      inputs.map((old, at) => (at === index ? id : old)),
                      { shouldDirty: true, shouldValidate: true },
                    )
                  }
                />
                {inputs.length > 1 && (
                  <Button
                    kind="ghost"
                    size="sm"
                    aria-label={`Bỏ bảng đầu vào ${index + 1}`}
                    onClick={() =>
                      form.setValue(
                        'inputs',
                        inputs.filter((_, at) => at !== index),
                        { shouldDirty: true },
                      )
                    }
                  >
                    Bỏ
                  </Button>
                )}
              </div>
            ))}
            {inputs.length < MAX_INPUTS && (
              <Button
                kind="ghost"
                size="sm"
                className="self-start"
                onClick={() => form.setValue('inputs', [...inputs, ''])}
              >
                Thêm bảng đầu vào
              </Button>
            )}
          </div>
        )}
      </FormRow>
      <FormRow
        label="Việc cần làm"
        error={errors.instruction?.message}
        hint="Không bắt buộc. Ví dụ: bỏ khoản vay trùng, quy dư nợ về triệu đồng."
      >
        {(field) => <Textarea {...field} rows={3} {...form.register('instruction')} />}
      </FormRow>
      <FormRow label="Ai thấy">
        {() => (
          <Select
            label="Ai thấy"
            value={form.watch('scope')}
            onChange={(scope) => form.setValue('scope', scope, { shouldDirty: true })}
            options={[
              { value: 'personal', label: 'Chỉ mình tôi' },
              { value: 'data_space', label: 'Cả Data Space' },
            ]}
          />
        )}
      </FormRow>
    </Dialog>
  );
}
