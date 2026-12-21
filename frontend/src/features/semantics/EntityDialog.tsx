import { useState } from 'react';
import { Checkbox } from '../../design-system/Checkbox';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { listDatasets } from '../../lib/v1/api';
import type { components } from '../../lib/v1/schema';
import {
  createEntity,
  getDatasetColumns,
  updateEntity,
  type EntityDetail,
  type EntityReview,
} from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

const CODE = /^[A-Za-z][A-Za-z0-9_]{1,63}$/;
const MAX_KEYS = 8;

/** Only what differs from the entity as stored; a cleared description is sent as null. */
function changesOf(
  entity: EntityDetail & EntityReview,
  form: { name: string; description: string; dataset: string | null; keys: string[] },
): components['schemas']['EntityPatch'] {
  const patch: components['schemas']['EntityPatch'] = {};
  if (form.name !== entity.name) patch.name = form.name;
  if (form.description !== (entity.stored_description ?? '').trim())
    patch.description = form.description || null;
  if (form.dataset !== entity.dataset_id) patch.primary_dataset_id = form.dataset;
  if (form.keys.join('\0') !== entity.key_columns.join('\0')) patch.key_columns = form.keys;
  return patch;
}

/*
 * A new entity, or a change to one; both wait for review. A new one is a draft until its key
 * check passes and someone accepts it. A change to an active entity leaves it as it is until
 * then. Table and key cannot change while dimensions, measures or metrics use the entity.
 */
export function EntityDialog({
  mode,
  entity,
  onClose,
  onCreated,
}: {
  mode: 'create' | 'edit';
  entity?: EntityDetail & EntityReview;
  onClose: () => void;
  onCreated?: (key: string) => void;
}) {
  const toast = useToast();
  const locked = mode === 'edit' ? (entity?.in_use ?? null) : null;
  const [code, setCode] = useState('');
  const [name, setName] = useState(entity?.name ?? '');
  const [description, setDescription] = useState(entity?.stored_description ?? '');
  const [dataset, setDataset] = useState<string | null>(entity?.dataset_id ?? null);
  const [keys, setKeys] = useState<string[]>(entity?.key_columns ?? []);
  const [invalid, setInvalid] = useState<string>();
  const datasets = useV1(['listDatasets'], listDatasets);
  const columns = useV1(
    ['getDatasetColumns', dataset],
    dataset ? () => getDatasetColumns(dataset) : null,
    { keepPrevious: false },
  );
  const done = (message: string) => {
    toast({ tone: 'success', message });
    onClose();
  };
  const invalidates = [['getEntityModel'], ['getEntity']];
  const create = useV1Mutation(createEntity, {
    invalidates,
    onSuccess: (created) => {
      onCreated?.(created.key);
      done('Đã tạo bản nháp thực thể; khoá được kiểm rồi gửi duyệt.');
    },
  });
  const update = useV1Mutation(
    (patch: components['schemas']['EntityPatch']) => updateEntity(entity?.key ?? '', patch),
    {
      invalidates,
      onSuccess: () =>
        done(
          entity?.status === 'draft'
            ? 'Đã sửa bản nháp; khoá được kiểm lại rồi gửi duyệt.'
            : 'Đã gửi thay đổi, đang chờ duyệt.',
        ),
    },
  );
  const saving = mode === 'create' ? create : update;

  const toggleKey = (column: string, on: boolean) =>
    setKeys((all) => (on ? [...all, column] : all.filter((k) => k !== column)));

  const submit = () => {
    const form = { name: name.trim(), description: description.trim(), dataset, keys };
    const problem =
      mode === 'create' && !CODE.test(code.trim())
        ? 'Mã bắt đầu bằng chữ cái, 2–64 ký tự chữ, số hoặc gạch dưới.'
        : !form.name
          ? 'Nhập tên thực thể.'
          : !form.dataset
            ? 'Chọn bảng.'
            : keys.length === 0
              ? 'Chọn ít nhất một cột khoá.'
              : undefined;
    setInvalid(problem);
    if (problem || !form.dataset) return;
    if (mode === 'create' || !entity) {
      create.run({
        code: code.trim(),
        name: form.name,
        description: form.description || null,
        primary_dataset_id: form.dataset,
        key_columns: keys,
      });
      return;
    }
    const patch = changesOf(entity, form);
    if (Object.keys(patch).length === 0) {
      setInvalid('Chưa có gì thay đổi.');
      return;
    }
    update.run(patch);
  };

  const tableOptions = (datasets.data?.items ?? []).map((d) => ({
    value: d.id,
    label: `${d.schema_name}.${d.table_name}`,
  }));

  return (
    <Dialog
      open
      title={mode === 'create' ? 'Tạo thực thể' : `Sửa thực thể ${entity?.name ?? ''}`}
      description={
        mode === 'create'
          ? 'Thực thể mới là bản nháp: hệ thống kiểm cột khoá không lặp rồi gửi duyệt; agent chỉ dùng nó sau khi được chấp nhận.'
          : entity?.status === 'draft'
            ? 'Bản nháp được sửa ngay rồi kiểm khoá và gửi duyệt lại.'
            : 'Thay đổi chờ duyệt; thực thể giữ nguyên cho tới khi được chấp nhận.'
      }
      submitLabel="Gửi chờ duyệt"
      submitting={saving.pending}
      error={invalid ?? saving.error?.message}
      onSubmit={submit}
      onClose={onClose}
    >
      {mode === 'create' && (
        <Field label="Mã" hint="Không đổi được sau khi tạo, và không dùng lại được.">
          <Input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
      )}
      <Field label="Tên">
        <Input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Mô tả">
        <Textarea value={description} rows={2} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      {locked && <Notice tone="info">{locked}</Notice>}
      <Field label="Bảng">
        <Select
          label="Bảng"
          options={tableOptions}
          value={dataset}
          disabled={Boolean(locked)}
          onChange={(id) => {
            setDataset(id);
            setKeys([]);
          }}
        />
      </Field>
      {columns.error && (
        <Notice tone="error">Không tải được cột của bảng: {columns.error.message}</Notice>
      )}
      <fieldset className="flex flex-col gap-da-xs">
        <legend className="mb-da-xs text-foreground da-label">Cột khoá</legend>
        {!dataset && <span className="text-muted-foreground da-caption">Chọn bảng trước.</span>}
        {(columns.data ?? []).map((column) => (
          <Checkbox
            key={column.name}
            checked={keys.includes(column.name)}
            disabled={Boolean(locked) || (!keys.includes(column.name) && keys.length >= MAX_KEYS)}
            onChange={(on) => toggleKey(column.name, on)}
          >
            {column.name}
          </Checkbox>
        ))}
      </fieldset>
    </Dialog>
  );
}
