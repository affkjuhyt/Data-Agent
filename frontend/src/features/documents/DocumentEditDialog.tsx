import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { DateField } from '../../design-system/DateField';
import { Dialog } from '../../design-system/Dialog';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { useToast } from '../../design-system/Toast';
import { updateDocument } from '../../lib/v1/documents';
import { useV1Mutation } from '../../lib/v1/useV1';

/* DocumentPatch less the page text, which is edited on its page in the viewer. */
const fields = z
  .object({
    title: z.string().trim().min(1, 'Nhập tiêu đề.').max(500, 'Tối đa 500 ký tự.'),
    doc_no: z.string().trim().max(200, 'Tối đa 200 ký tự.'),
    issued_on: z.string(),
    effective_from: z.string(),
    effective_to: z.string(),
  })
  .refine((v) => !v.effective_from || !v.effective_to || v.effective_from <= v.effective_to, {
    path: ['effective_to'],
    message: 'Ngày hết hiệu lực phải sau ngày có hiệu lực.',
  });
type Fields = z.output<typeof fields>;
const DATES = ['issued_on', 'effective_from', 'effective_to'] as const;
const VALIDITY = new Set<keyof Fields>(['effective_from', 'effective_to']);

interface EditableDocument {
  id: string;
  title: string;
  doc_no: string | null;
  issued_on: string | null;
  effective_from: string | null;
  effective_to: string | null;
}

/** Title and number change at once; a new validity goes to review (UC-05-05), as the toast says. */
export function DocumentEditDialog({
  document,
  onClose,
}: {
  document: EditableDocument;
  onClose: () => void;
}) {
  const toast = useToast();
  const form = useSchemaForm(fields, {
    title: document.title,
    doc_no: document.doc_no ?? '',
    issued_on: document.issued_on ?? '',
    effective_from: document.effective_from ?? '',
    effective_to: document.effective_to ?? '',
  });
  const dirty = form.formState.dirtyFields;
  const save = useV1Mutation(
    (values: Fields) => {
      const changed = (Object.keys(values) as (keyof Fields)[]).filter((key) => dirty[key]);
      return updateDocument(
        document.id,
        Object.fromEntries(changed.map((key) => [key, values[key] || null])),
      );
    },
    {
      invalidates: [['listLibraryDocuments'], ['getDocumentView']],
      onSuccess: (saved) => {
        toast({
          tone: 'success',
          message: saved.proposed_validity
            ? 'Đã lưu. Hiệu lực mới chờ người duyệt.'
            : 'Đã lưu thông tin tài liệu.',
        });
        onClose();
      },
    },
  );
  const errors = form.formState.errors;
  const validityChanged = [...VALIDITY].some((key) => dirty[key]);
  const labels: Record<(typeof DATES)[number], string> = {
    issued_on: 'Ngày ban hành',
    effective_from: 'Có hiệu lực từ',
    effective_to: 'Hết hiệu lực',
  };

  return (
    <Dialog
      open
      title="Sửa thông tin tài liệu"
      description={
        validityChanged
          ? 'Hiệu lực thay đổi được gửi duyệt trước khi áp dụng.'
          : 'Tệp gốc giữ nguyên; văn bản từng trang sửa ở trình xem.'
      }
      onClose={onClose}
      onSubmit={form.handleSubmit((values) => save.run(values))}
      submitLabel="Lưu"
      submitting={save.pending}
      canSubmit={form.formState.isDirty}
      error={save.error?.message}
    >
      <FormRow label="Tiêu đề" error={errors.title?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('title')} />}
      </FormRow>
      <FormRow label="Số hiệu" error={errors.doc_no?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('doc_no')} />}
      </FormRow>
      {DATES.map((name) => (
        <FormRow key={name} label={labels[name]} error={errors[name]?.message}>
          {() => (
            <Controller
              control={form.control}
              name={name}
              render={({ field }) => (
                <DateField
                  label={labels[name]}
                  value={field.value}
                  onChange={field.onChange}
                  clearable
                />
              )}
            />
          )}
        </FormRow>
      ))}
    </Dialog>
  );
}
