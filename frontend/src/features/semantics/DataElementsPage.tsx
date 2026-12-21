import { useState } from 'react';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { Notice } from '../../design-system/Notice';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import {
  createDataElement,
  type DataElementWire,
  listDataElements,
  retireDataElement,
  updateDataElement,
} from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { Table } from '../../design-system/Table';

/*
 * DF-36: chuẩn kiểu dữ liệu nghiệp vụ dùng lại ("data element") — khai một chỗ miền giá trị (kiểu,
 * đơn vị, số lẻ, khoảng, mẫu, ví dụ) mà dimension, measure và từ điển cùng trỏ tới; agent đọc làm
 * từ vựng. Tạo là "active" ngay (viết như đọc); không ngừng được khi còn measure/dimension trỏ tới.
 */
const BASE_TYPES = ['text', 'integer', 'decimal', 'boolean', 'date', 'timestamp', 'enum'] as const;
const STATUS = {
  active: { label: 'Đang dùng', tone: 'success' },
  draft: { label: 'Nháp', tone: 'neutral' },
  retired: { label: 'Đã ngừng', tone: 'neutral' },
} as const;

type Status = keyof typeof STATUS;

interface Form {
  code: string;
  name: string;
  base_type: (typeof BASE_TYPES)[number];
  description: string;
  unit: string;
  decimals: string;
  min_value: string;
  max_value: string;
  validation_pattern: string;
  allowed_values: string;
  example_value: string;
}

const EMPTY: Form = {
  code: '',
  name: '',
  base_type: 'decimal',
  description: '',
  unit: '',
  decimals: '',
  min_value: '',
  max_value: '',
  validation_pattern: '',
  allowed_values: '',
  example_value: '',
};

function toForm(d: DataElementWire): Form {
  return {
    code: d.code,
    name: d.name,
    base_type: d.base_type as Form['base_type'],
    description: d.description ?? '',
    unit: d.unit ?? '',
    decimals: d.decimals == null ? '' : String(d.decimals),
    min_value: d.min_value == null ? '' : String(d.min_value),
    max_value: d.max_value == null ? '' : String(d.max_value),
    validation_pattern: d.validation_pattern ?? '',
    allowed_values: (d.allowed_values ?? []).join(', '),
    example_value: d.example_value ?? '',
  };
}

function toBody(f: Form) {
  const num = (s: string) => (s.trim() === '' ? undefined : Number(s));
  const text = (s: string) => (s.trim() === '' ? undefined : s.trim());
  return {
    name: f.name.trim(),
    base_type: f.base_type,
    description: text(f.description),
    unit: text(f.unit),
    decimals: num(f.decimals),
    min_value: num(f.min_value),
    max_value: num(f.max_value),
    validation_pattern: text(f.validation_pattern),
    allowed_values: f.allowed_values
      .split(',')
      .map((v) => v.trim())
      .filter(Boolean),
    example_value: text(f.example_value),
  };
}

function domainText(d: DataElementWire): string {
  const parts: string[] = [];
  if (d.unit) parts.push(d.unit);
  if (d.decimals != null) parts.push(`${d.decimals} chữ số lẻ`);
  if (d.min_value != null || d.max_value != null)
    parts.push(`${d.min_value ?? '−∞'}…${d.max_value ?? '+∞'}`);
  if (d.allowed_values && d.allowed_values.length) parts.push(d.allowed_values.join(', '));
  if (d.validation_pattern) parts.push(d.validation_pattern);
  return parts.join(' · ');
}

export default function DataElementsPage() {
  const toast = useToast();
  const elements = useV1(['listDataElements'], () => listDataElements());
  const [picked, setPicked] = useState<string>();
  const [dialog, setDialog] = useState<'add' | 'edit' | null>(null);
  const [form, setForm] = useState<Form>(EMPTY);
  const items = elements.data?.items ?? [];
  const view = useTableView(items, {
    search: (d) => `${d.code} ${d.name} ${d.unit ?? ''}`,
    filters: [
      { id: 'type', label: 'Kiểu', value: (d) => d.base_type },
      { id: 'status', label: 'Trạng thái', value: (d) => STATUS[d.status as Status].label },
    ],
    sorts: [
      { id: 'code', value: (d) => d.code },
      { id: 'name', value: (d) => d.name },
      { id: 'type', value: (d) => d.base_type },
      { id: 'status', value: (d) => STATUS[d.status as Status].label },
    ],
    pageSize: 50,
  });
  const selected = items.find((d) => d.id === picked) ?? items[0];

  const save = useV1Mutation(
    ({ id, body }: { key: string; id?: string; body: ReturnType<typeof toBody> }) =>
      id ? updateDataElement(id, body) : createDataElement({ code: form.code.trim(), ...body }),
    {
      invalidates: [['listDataElements']],
      onSuccess: (d) => {
        toast({ tone: 'success', message: `Đã lưu “${d.code}”` });
        setDialog(null);
        setPicked(d.id);
      },
    },
  );
  const retire = useV1Mutation(({ id }: { key: string; id: string }) => retireDataElement(id), {
    invalidates: [['listDataElements']],
    onSuccess: (d) => toast({ tone: 'success', message: `Đã ngừng “${d.code}”` }),
  });
  const error = save.error?.message;

  const openAdd = () => {
    save.reset();
    setForm(EMPTY);
    setDialog('add');
  };
  const openEdit = (d: DataElementWire) => {
    save.reset();
    setForm(toForm(d));
    setDialog('edit');
  };
  const submit = () =>
    save.run({
      key: dialog === 'edit' ? (selected?.id ?? 'edit') : 'new',
      id: dialog === 'edit' ? selected?.id : undefined,
      body: toBody(form),
    });

  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));

  return (
    <div className="flex min-h-full max-[1023px]:flex-col">
      <div className="flex min-w-0 flex-1 flex-col gap-da-md px-da-xl pb-da-2xl pt-da-lg">
        <PageHeader
          breadcrumb={['Dữ liệu', 'Ngữ nghĩa', 'Chuẩn kiểu dữ liệu']}
          title={`Chuẩn kiểu dữ liệu · ${items.length}`}
          description="Khai một chỗ miền giá trị của một đại lượng nghiệp vụ (kiểu, đơn vị, số lẻ, khoảng, mẫu, ví dụ) để dimension, measure và từ điển cùng dùng; agent đọc làm từ vựng."
          actions={
            <Button kind="primary" onClick={openAdd}>
              Thêm chuẩn
            </Button>
          }
        />
        <AsyncRegion state={elements} what="chuẩn kiểu dữ liệu" skeletonRows={6}>
          {() => (
            <>
              <TableToolbar view={view} placeholder="Tìm mã, tên…" searchLabel="Tìm chuẩn kiểu" />
              <Table className="w-full border-collapse overflow-hidden rounded-md border border-border da-body-small">
                <thead>
                  <tr className="border-b border-border bg-subtle text-left text-muted-foreground da-caption">
                    <SortableTh
                      view={view}
                      column="code"
                      className="w-[160px] px-da-sm py-da-sm font-normal"
                    >
                      Mã
                    </SortableTh>
                    <SortableTh view={view} column="name" className="px-da-sm py-da-sm font-normal">
                      Tên · Miền giá trị
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="type"
                      className="w-[110px] px-da-sm py-da-sm font-normal"
                    >
                      Kiểu
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="status"
                      className="w-[118px] px-da-sm py-da-sm font-normal"
                    >
                      Trạng thái
                    </SortableTh>
                  </tr>
                </thead>
                <tbody>
                  {view.rows.map((d) => (
                    <tr
                      key={d.id}
                      className={cn(
                        'border-b border-border text-foreground last:border-b-0',
                        selected?.id === d.id && 'bg-accent',
                      )}
                    >
                      <td className="px-da-sm py-[7px]">
                        <Button
                          wrap
                          kind="ghost"
                          size="sm"
                          type="button"
                          onClick={() => setPicked(d.id)}
                          className="da-mono text-left hover:underline"
                        >
                          {d.code}
                        </Button>
                      </td>
                      <td className="truncate px-da-sm py-[7px]">
                        {d.name} <span className="text-muted-foreground">{domainText(d)}</span>
                      </td>
                      <td className="px-da-sm py-[7px] da-mono">{d.base_type}</td>
                      <td className="px-da-sm py-[7px]">
                        <StatusChip tone={STATUS[d.status as Status].tone}>
                          {STATUS[d.status as Status].label}
                        </StatusChip>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <TablePager view={view} />
            </>
          )}
        </AsyncRegion>
      </div>
      {selected && (
        <aside
          aria-label={`Chuẩn kiểu ${selected.code}`}
          className="flex w-[340px] shrink-0 flex-col gap-da-md border-l border-border px-da-lg pt-da-lg max-[1023px]:w-full max-[1023px]:border-l-0"
        >
          <div className="flex items-center gap-da-sm">
            <h2 className="min-w-0 flex-1 text-foreground da-heading-2 da-mono">{selected.code}</h2>
            <StatusChip tone={STATUS[selected.status as Status].tone}>
              {STATUS[selected.status as Status].label}
            </StatusChip>
          </div>
          <p className="text-foreground da-body-small">{selected.name}</p>
          {selected.description && (
            <p className="text-muted-foreground da-body-small">{selected.description}</p>
          )}
          <dl className="flex flex-col gap-da-sm da-body-small">
            <Pair label="Kiểu">
              <span className="da-mono">{selected.base_type}</span>
            </Pair>
            {domainText(selected) && <Pair label="Miền">{domainText(selected)}</Pair>}
            {selected.example_value && <Pair label="Ví dụ">{selected.example_value}</Pair>}
          </dl>
          {selected.status !== 'retired' && (
            <div className="flex gap-da-sm">
              <Button onClick={() => openEdit(selected)}>Sửa</Button>
              <Button
                kind="ghost"
                loading={retire.pending}
                onClick={() => retire.run({ key: selected.id, id: selected.id })}
              >
                Ngừng dùng
              </Button>
            </div>
          )}
          {retire.error && <Notice tone="error">Không ngừng được: {retire.error.message}</Notice>}
        </aside>
      )}
      <Dialog
        open={dialog !== null}
        size="md"
        title={dialog === 'edit' ? `Sửa ${form.code}` : 'Thêm chuẩn kiểu dữ liệu'}
        submitLabel="Lưu"
        submitting={save.pending}
        error={error}
        onClose={() => setDialog(null)}
        onSubmit={submit}
      >
        <div className="flex flex-col gap-da-md">
          <div className="flex gap-da-md">
            <Field label="Mã" className="flex-1">
              <input
                value={form.code}
                disabled={dialog === 'edit'}
                onChange={(e) => set({ code: e.target.value })}
                className={input}
              />
            </Field>
            <Field label="Kiểu" className="w-[150px]">
              <select
                value={form.base_type}
                onChange={(e) => set({ base_type: e.target.value as Form['base_type'] })}
                className={input}
              >
                {BASE_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <Field label="Tên">
            <input
              value={form.name}
              onChange={(e) => set({ name: e.target.value })}
              className={input}
            />
          </Field>
          <Field label="Mô tả">
            <input
              value={form.description}
              onChange={(e) => set({ description: e.target.value })}
              className={input}
            />
          </Field>
          <div className="flex gap-da-md">
            <Field label="Đơn vị" className="flex-1">
              <input
                value={form.unit}
                onChange={(e) => set({ unit: e.target.value })}
                className={input}
              />
            </Field>
            <Field label="Số lẻ" className="w-[110px]">
              <input
                value={form.decimals}
                inputMode="numeric"
                onChange={(e) => set({ decimals: e.target.value })}
                className={input}
              />
            </Field>
          </div>
          <div className="flex gap-da-md">
            <Field label="Nhỏ nhất" className="flex-1">
              <input
                value={form.min_value}
                inputMode="decimal"
                onChange={(e) => set({ min_value: e.target.value })}
                className={input}
              />
            </Field>
            <Field label="Lớn nhất" className="flex-1">
              <input
                value={form.max_value}
                inputMode="decimal"
                onChange={(e) => set({ max_value: e.target.value })}
                className={input}
              />
            </Field>
          </div>
          {form.base_type === 'enum' && (
            <Field label="Giá trị cho phép (phẩy ngăn)">
              <input
                value={form.allowed_values}
                onChange={(e) => set({ allowed_values: e.target.value })}
                className={input}
              />
            </Field>
          )}
          <Field label="Mẫu (regex)">
            <input
              value={form.validation_pattern}
              onChange={(e) => set({ validation_pattern: e.target.value })}
              className={input}
            />
          </Field>
          <Field label="Ví dụ">
            <input
              value={form.example_value}
              onChange={(e) => set({ example_value: e.target.value })}
              className={input}
            />
          </Field>
        </div>
      </Dialog>
    </div>
  );
}

const input =
  'h-9 w-full rounded-md border border-border-strong bg-card px-da-md text-foreground da-body-small';

function Field({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <label className={cn('flex flex-col gap-da-xs', className)}>
      <span className="text-foreground da-label">{label}</span>
      {children}
    </label>
  );
}

function Pair({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-da-md">
      <dt className="w-[96px] shrink-0 text-muted-foreground da-caption">{label}</dt>
      <dd className="min-w-0 text-foreground">{children}</dd>
    </div>
  );
}
