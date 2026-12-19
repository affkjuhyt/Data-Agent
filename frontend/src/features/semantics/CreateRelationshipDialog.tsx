import { useEffect, useState } from 'react';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import { useToast } from '../../design-system/Toast';
import { createRelationship, type EntityNode } from '../../lib/v1/semanticLayer';
import { useV1Mutation } from '../../lib/v1/useV1';

type Cardinality = 'one_to_one' | 'many_to_one' | 'one_to_many';

const CARDINALITIES: { value: Cardinality; label: string }[] = [
  { value: 'many_to_one', label: 'n — 1 (nhiều bên nguồn, một bên đích)' },
  { value: 'one_to_many', label: '1 — n (một bên nguồn, nhiều bên đích)' },
  { value: 'one_to_one', label: '1 — 1' },
];

const columnsOf = (text: string) =>
  text
    .split(',')
    .map((c) => c.trim())
    .filter(Boolean);

/** A declared join waits for review (BR-100): the compiler does not use it until someone accepts. */
export function CreateRelationshipDialog({
  open,
  entities,
  initialKey,
  onClose,
}: {
  open: boolean;
  entities: EntityNode[];
  initialKey: string;
  onClose: () => void;
}) {
  const toast = useToast();
  const joinable = entities.filter((e) => e.dataset_id);
  const [from, setFrom] = useState<string | null>(null);
  const [to, setTo] = useState<string | null>(null);
  const [fromColumns, setFromColumns] = useState('');
  const [toColumns, setToColumns] = useState('');
  const [cardinality, setCardinality] = useState<Cardinality>('many_to_one');
  const [invalid, setInvalid] = useState<string>();
  const create = useV1Mutation(createRelationship, {
    invalidates: [['getEntityModel'], ['getEntity']],
    onSuccess: () => {
      toast({ tone: 'success', message: 'Đã khai báo quan hệ, đang chờ duyệt.' });
      onClose();
    },
  });

  useEffect(() => {
    if (!open) return;
    setFrom(joinable.find((e) => e.key === initialKey)?.key ?? null);
    setTo(null);
    setFromColumns('');
    setToColumns('');
    setCardinality('many_to_one');
    setInvalid(undefined);
    create.reset();
  }, [open]);

  const options = joinable.map((e) => ({ value: e.key, label: e.name }));
  const datasetOf = (key: string | null) => joinable.find((e) => e.key === key)?.dataset_id;

  const submit = () => {
    const left = columnsOf(fromColumns);
    const right = columnsOf(toColumns);
    const fromDataset = datasetOf(from);
    const toDataset = datasetOf(to);
    const problem =
      !fromDataset || !toDataset
        ? 'Chọn thực thể ở hai đầu.'
        : left.length === 0 || left.length !== right.length
          ? 'Mỗi cột nguồn ghép với một cột đích: nhập cùng số cột, cách nhau bằng dấu phẩy.'
          : undefined;
    setInvalid(problem);
    if (problem || !fromDataset || !toDataset) return;
    create.run({
      from_dataset_id: fromDataset,
      from_columns: left,
      to_dataset_id: toDataset,
      to_columns: right,
      cardinality,
    });
  };

  return (
    <Dialog
      open={open}
      title="Tạo quan hệ"
      description="Quan hệ mới ở trạng thái chờ duyệt; trình biên dịch chỉ nối theo nó sau khi được chấp nhận."
      submitLabel="Gửi chờ duyệt"
      submitting={create.pending}
      error={invalid ?? create.error?.message}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Từ thực thể">
        <Select label="Từ thực thể" options={options} value={from} onChange={setFrom} />
      </Field>
      <Field label="Cột nguồn" hint="Nhiều cột thì cách nhau bằng dấu phẩy.">
        <Input
          value={fromColumns}
          placeholder="customer_id"
          onChange={(e) => setFromColumns(e.target.value)}
          className="w-full"
        />
      </Field>
      <Field label="Đến thực thể">
        <Select label="Đến thực thể" options={options} value={to} onChange={setTo} />
      </Field>
      <Field label="Cột đích">
        <Input
          value={toColumns}
          placeholder="id"
          onChange={(e) => setToColumns(e.target.value)}
          className="w-full"
        />
      </Field>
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
