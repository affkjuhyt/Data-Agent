import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { Checkbox } from '../../design-system/Checkbox';
import { Dialog } from '../../design-system/Dialog';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import { Textarea } from '../../design-system/Textarea';
import { nameCode } from '../../lib/nameCode';
import {
  createCollection,
  getCollectionView,
  MEDIA_LABEL,
  PII_LABEL,
  updateCollection,
  type CollectionView,
  type MediaKind,
  type PiiPolicy,
} from '../../lib/v1/library';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

const MEDIA = Object.keys(MEDIA_LABEL) as MediaKind[];
const PII = Object.entries(PII_LABEL).map(([value, label]) => ({ value, label }));
const LOCKED_HINT = 'Bộ đã có tài liệu nên giữ nguyên. Cần khác thì tạo bộ sưu tập mới.';
const INVALIDATES = [['listLibraryCollections'], ['getCollectionView']];

/* CollectionCreate and CollectionPatch, less the code (said from the name) and the reading profile. */
const fields = z.object({
  name: z.string().trim().min(1, 'Đặt tên bộ sưu tập.').max(200, 'Tối đa 200 ký tự.'),
  purpose: z.string().trim().min(1, 'Ghi mục đích sử dụng.').max(500, 'Tối đa 500 ký tự.'),
  media_kinds: z.array(z.enum(MEDIA as [MediaKind, ...MediaKind[]])).max(6, 'Chọn tối đa 6 loại.'),
  pii_policy: z.enum(['mask', 'keep_for_authorized', 'reject']),
  retention_days: z.coerce
    .number({ error: 'Nhập số ngày.' })
    .int('Số ngày là số nguyên.')
    .min(1, 'Ít nhất 1 ngày.')
    .max(36500, 'Tối đa 36.500 ngày.')
    .nullable(),
});
type Fields = z.output<typeof fields>;

const EMPTY: Fields = {
  name: '',
  purpose: '',
  media_kinds: [],
  pii_policy: 'mask',
  retention_days: null,
};

/** A new collection (no `collection`), or the one named, read fresh so its edit sends the ETag. */
export function CollectionDialog({
  collection,
  holdsDocuments = false,
  onClose,
  onSaved,
}: {
  collection?: { id: string; name: string };
  /** Purpose and personal-data policy then stay: the stored text was scoped under them (409). */
  holdsDocuments?: boolean;
  onClose: () => void;
  onSaved?: (saved: CollectionView) => void;
}) {
  const current = useV1(
    ['getCollectionView', collection?.id],
    collection ? () => getCollectionView(collection.id) : null,
  );
  if (!collection) return <CollectionForm initial={EMPTY} onClose={onClose} onSaved={onSaved} />;
  const now = current.data;
  if (!now)
    return (
      <Dialog
        open
        title={`Sửa ${collection.name}`}
        onClose={onClose}
        error={current.error ? `Không đọc được bộ sưu tập. ${current.error.message}` : undefined}
      >
        {!current.error && <p className="text-[13px] text-muted-foreground">Đang đọc…</p>}
      </Dialog>
    );
  return (
    <CollectionForm
      existing={now}
      locked={holdsDocuments}
      initial={{
        name: now.name,
        purpose: now.purpose,
        media_kinds: now.media_kinds as MediaKind[],
        pii_policy: now.pii_policy as PiiPolicy,
        retention_days: now.retention_days,
      }}
      onClose={onClose}
      onSaved={onSaved}
    />
  );
}

function CollectionForm({
  existing,
  locked = false,
  initial,
  onClose,
  onSaved,
}: {
  existing?: CollectionView;
  locked?: boolean;
  initial: Fields;
  onClose: () => void;
  onSaved?: (saved: CollectionView) => void;
}) {
  const form = useSchemaForm(fields, initial);
  const save = useV1Mutation(
    (values: Fields) => {
      if (!existing)
        return createCollection({
          code: nameCode(values.name, 'collection'),
          name: values.name,
          purpose: values.purpose,
          pii_policy: values.pii_policy,
          ...(values.media_kinds.length > 0 && { media_kinds: values.media_kinds }),
          ...(values.retention_days !== null && { retention_days: values.retention_days }),
        });
      // Only what changed: a field someone else edited meanwhile is not written back blind.
      const dirty = form.formState.dirtyFields;
      const changed = (Object.keys(values) as (keyof Fields)[]).filter((key) => dirty[key]);
      return updateCollection(
        existing.id,
        Object.fromEntries(changed.map((key) => [key, values[key]])),
      );
    },
    {
      invalidates: INVALIDATES,
      onSuccess: (saved) => {
        onSaved?.(saved);
        onClose();
      },
    },
  );
  const errors = form.formState.errors;
  const name = form.watch('name');

  return (
    <Dialog
      open
      title={existing ? `Sửa ${existing.name}` : 'Tạo bộ sưu tập'}
      description={
        existing
          ? 'Mã, chỉ mục và mô hình embedding giữ nguyên.'
          : 'Tài liệu trong bộ kế thừa mục đích và chính sách dữ liệu cá nhân của bộ.'
      }
      onClose={onClose}
      onSubmit={form.handleSubmit((values) => save.run(values))}
      submitLabel={existing ? 'Lưu' : 'Tạo'}
      submitting={save.pending}
      canSubmit={!existing || form.formState.isDirty}
      error={save.error?.message}
    >
      <FormRow
        label="Tên"
        error={errors.name?.message}
        hint={!existing && name.trim() ? `Mã: ${nameCode(name, 'collection')}` : undefined}
      >
        {(field) => <Input {...field} autoComplete="off" {...form.register('name')} />}
      </FormRow>
      <FormRow
        label="Mục đích sử dụng"
        error={errors.purpose?.message}
        hint={
          locked ? LOCKED_HINT : 'Lượt hỏi có mục đích khác không đọc được tài liệu của bộ này.'
        }
      >
        {(field) => (
          <Textarea {...field} rows={2} disabled={locked} {...form.register('purpose')} />
        )}
      </FormRow>
      <FormRow
        label="Loại tệp"
        error={errors.media_kinds?.message}
        hint="Không chọn loại nào: nhận mọi loại."
      >
        {(field) => (
          <Controller
            control={form.control}
            name="media_kinds"
            render={({ field: kinds }) => (
              <div
                role="group"
                aria-labelledby={field.id}
                className="grid grid-cols-2 gap-x-4 gap-y-1.5 pt-1.5"
              >
                {MEDIA.map((kind) => (
                  <Checkbox
                    key={kind}
                    checked={kinds.value.includes(kind)}
                    onChange={(on) =>
                      kinds.onChange(
                        on ? [...kinds.value, kind] : kinds.value.filter((k) => k !== kind),
                      )
                    }
                  >
                    {MEDIA_LABEL[kind]}
                  </Checkbox>
                ))}
              </div>
            )}
          />
        )}
      </FormRow>
      <FormRow label="Dữ liệu cá nhân" hint={locked ? LOCKED_HINT : undefined}>
        {() => (
          <Controller
            control={form.control}
            name="pii_policy"
            render={({ field }) => (
              <Select
                label="Dữ liệu cá nhân"
                disabled={locked}
                value={field.value}
                onChange={field.onChange}
                options={PII}
              />
            )}
          />
        )}
      </FormRow>
      <FormRow
        label="Thời hạn lưu (ngày)"
        error={errors.retention_days?.message}
        hint="Để trống: giữ không thời hạn."
      >
        {(field) => (
          <Input
            {...field}
            type="number"
            inputMode="numeric"
            {...form.register('retention_days', { setValueAs: (v) => (v === '' ? null : v) })}
          />
        )}
      </FormRow>
    </Dialog>
  );
}
