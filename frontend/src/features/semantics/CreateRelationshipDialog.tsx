import { useState } from 'react';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { useToast } from '../../design-system/Toast';
import { createRelationship, getDatasetColumns, type EntityNode } from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

type Cardinality = 'one_to_one' | 'many_to_one' | 'one_to_many';
interface ColumnPair {
  from: string | null;
  to: string | null;
}

const CARDINALITIES: { value: Cardinality; label: string }[] = [
  { value: 'many_to_one', label: 'n — 1 (nhiều bên nguồn, một bên đích)' },
  { value: 'one_to_many', label: '1 — n (một bên nguồn, nhiều bên đích)' },
  { value: 'one_to_one', label: '1 — 1' },
];

/** A declared join waits for review (BR-100): the compiler does not use it until someone accepts. */
export function CreateRelationshipDialog({
  entities,
  initialKey,
  onClose,
}: {
  entities: EntityNode[];
  initialKey: string;
  onClose: () => void;
}) {
  const toast = useToast();
  const joinable = entities.filter((e) => e.dataset_id);
  const [from, setFrom] = useState<string | null>(
    joinable.find((e) => e.key === initialKey)?.key ?? null,
  );
  const [to, setTo] = useState<string | null>(null);
  const [pairs, setPairs] = useState<ColumnPair[]>([{ from: null, to: null }]);
  const [cardinality, setCardinality] = useState<Cardinality>('many_to_one');
  const [invalid, setInvalid] = useState<string>();
  const datasetOf = (key: string | null) => joinable.find((e) => e.key === key)?.dataset_id ?? null;
  const fromDataset = datasetOf(from);
  const toDataset = datasetOf(to);
  const fromColumns = useV1(
    ['getDatasetColumns', fromDataset],
    fromDataset ? () => getDatasetColumns(fromDataset) : null,
    { keepPrevious: false },
  );
  const toColumns = useV1(
    ['getDatasetColumns', toDataset],
    toDataset ? () => getDatasetColumns(toDataset) : null,
    { keepPrevious: false },
  );
  const create = useV1Mutation(createRelationship, {
    invalidates: [['getEntityModel'], ['getEntity']],
    onSuccess: () => {
      toast({ tone: 'success', message: 'Đã khai báo quan hệ, đang chờ duyệt.' });
      onClose();
    },
  });

  const options = joinable.map((e) => ({ value: e.key, label: e.name }));
  const columnOptions = (state: typeof fromColumns) =>
    (state.data ?? []).map((c) => ({ value: c.name, label: c.name }));
  const setPair = (index: number, change: Partial<ColumnPair>) =>
    setPairs((all) => all.map((p, i) => (i === index ? { ...p, ...change } : p)));

  const submit = () => {
    const complete = pairs.every((p) => p.from && p.to);
    const problem =
      !fromDataset || !toDataset
        ? 'Chọn thực thể ở hai đầu.'
        : !complete
          ? 'Chọn đủ cột nguồn và cột đích cho mỗi cặp.'
          : undefined;
    setInvalid(problem);
    if (problem || !fromDataset || !toDataset) return;
    create.run({
      from_dataset_id: fromDataset,
      from_columns: pairs.map((p) => p.from as string),
      to_dataset_id: toDataset,
      to_columns: pairs.map((p) => p.to as string),
      cardinality,
    });
  };

  return (
    <Dialog
      open
      title="Tạo quan hệ"
      description="Quan hệ mới ở trạng thái chờ duyệt; trình biên dịch chỉ nối theo nó sau khi được chấp nhận."
      submitLabel="Gửi chờ duyệt"
      submitting={create.pending}
      error={invalid ?? create.error?.message}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Từ thực thể">
        <Select
          label="Từ thực thể"
          options={options}
          value={from}
          onChange={(key) => {
            setFrom(key);
            setPairs((all) => all.map((p) => ({ ...p, from: null })));
          }}
        />
      </Field>
      <Field label="Đến thực thể">
        <Select
          label="Đến thực thể"
          options={options}
          value={to}
          onChange={(key) => {
            setTo(key);
            setPairs((all) => all.map((p) => ({ ...p, to: null })));
          }}
        />
      </Field>
      {(fromColumns.error || toColumns.error) && (
        <Notice tone="error">
          Không tải được cột của bảng: {(fromColumns.error ?? toColumns.error)?.message}
        </Notice>
      )}
      {pairs.map((pair, i) => (
        <div key={i} className="grid grid-cols-[1fr_1fr_auto] items-end gap-da-sm">
          <Field label={`Cột nguồn ${i + 1}`}>
            <Select
              label={`Cột nguồn ${i + 1}`}
              options={columnOptions(fromColumns)}
              value={pair.from}
              disabled={!fromDataset}
              onChange={(name) => setPair(i, { from: name })}
            />
          </Field>
          <Field label={`Cột đích ${i + 1}`}>
            <Select
              label={`Cột đích ${i + 1}`}
              options={columnOptions(toColumns)}
              value={pair.to}
              disabled={!toDataset}
              onChange={(name) => setPair(i, { to: name })}
            />
          </Field>
          {pairs.length > 1 && (
            <Button
              kind="ghost"
              size="sm"
              aria-label={`Bỏ cặp cột ${i + 1}`}
              onClick={() => setPairs((all) => all.filter((_, j) => j !== i))}
            >
              Bỏ
            </Button>
          )}
        </div>
      ))}
      <div>
        <Button
          kind="ghost"
          size="sm"
          onClick={() => setPairs((all) => [...all, { from: null, to: null }])}
        >
          Thêm cặp cột
        </Button>
      </div>
      <Field label="Bản số">
        <Select
          label="Bản số"
          options={CARDINALITIES}
          value={cardinality}
          onChange={setCardinality}
        />
      </Field>
    </Dialog>
  );
}
