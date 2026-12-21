import { useState } from 'react';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import {
  type BusinessConditionWire,
  createBusinessCondition,
  createBusinessConditionVersion,
  getBusinessCondition,
  listBusinessConditions,
  retireBusinessCondition,
  submitBusinessConditionVersion,
  updateBusinessCondition,
} from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { cleanTree, ConditionTreeEditor, emptyLeaf, type TreeNode } from './ConditionTreeEditor';

/*
 * DF-28 pha 2B: màn quản lý hạn định nghiệp vụ — bộ lọc có tên, dùng lại qua nhiều chỉ số. Soạn định
 * nghĩa bằng ConditionTreeEditor (cây định kiểu, không SQL thô); chứng nhận ở Hộp thư (người thứ hai).
 */
const STATUS = {
  active: { label: 'Đang dùng', tone: 'success' },
  draft: { label: 'Nháp', tone: 'neutral' },
  retired: { label: 'Đã ngừng', tone: 'neutral' },
} as const;
type Status = keyof typeof STATUS;
const input =
  'h-8 w-full rounded-md border border-input bg-card px-2 text-[13px] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring';

export default function BusinessConditionsPage() {
  const toast = useToast();
  const conditions = useV1(['listBusinessConditions'], () => listBusinessConditions());
  const [picked, setPicked] = useState<string>();
  const [dialog, setDialog] = useState<'add' | 'version' | 'edit' | null>(null);
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [tree, setTree] = useState<TreeNode>(emptyLeaf());

  const items = conditions.data?.items ?? [];
  const view = useTableView(items, {
    search: (d) => `${d.code} ${d.display_name}`,
    filters: [
      { id: 'status', label: 'Trạng thái', value: (d) => STATUS[d.status as Status].label },
    ],
    sorts: [
      { id: 'code', value: (d) => d.code },
      { id: 'name', value: (d) => d.display_name },
      { id: 'status', value: (d) => STATUS[d.status as Status].label },
    ],
    pageSize: 50,
  });
  const selected = items.find((d) => d.id === picked) ?? items[0];
  const detail = useV1(
    ['businessCondition', selected?.id ?? ''],
    selected ? () => getBusinessCondition(selected.id) : null,
  );
  const latest = detail.data?.versions?.[0];

  const save = useV1Mutation(
    (vars: { key: string; kind: 'add' | 'version' | 'edit'; id?: string }): Promise<unknown> => {
      const definitionTree = cleanTree(tree) as unknown as Record<string, never>;
      if (vars.kind === 'add')
        return createBusinessCondition({
          code: code.trim(),
          display_name: name.trim(),
          description: description.trim() || null,
          definition: { tree: definitionTree },
        });
      if (vars.kind === 'version')
        return createBusinessConditionVersion(vars.id!, { tree: definitionTree });
      return updateBusinessCondition(vars.id!, {
        display_name: name.trim(),
        description: description.trim() || null,
      });
    },
    {
      invalidates: [['listBusinessConditions'], ['businessCondition']],
      onSuccess: () => {
        toast({ tone: 'success', message: 'Đã lưu hạn định' });
        setDialog(null);
      },
    },
  );
  const submitV = useV1Mutation(
    ({ id, version }: { key: string; id: string; version: number }) =>
      submitBusinessConditionVersion(id, version),
    {
      invalidates: [['listBusinessConditions'], ['businessCondition']],
      onSuccess: () => toast({ tone: 'success', message: 'Đã gửi duyệt' }),
    },
  );
  const retire = useV1Mutation(
    ({ id }: { key: string; id: string }) => retireBusinessCondition(id),
    {
      invalidates: [['listBusinessConditions'], ['businessCondition']],
      onSuccess: () => toast({ tone: 'success', message: 'Đã ngừng dùng' }),
    },
  );

  const openAdd = () => {
    save.reset();
    setCode('');
    setName('');
    setDescription('');
    setTree(emptyLeaf());
    setDialog('add');
  };
  const openVersion = () => {
    save.reset();
    setTree((detail.data?.versions?.[0]?.tree as TreeNode) ?? emptyLeaf());
    setDialog('version');
  };
  const openEdit = () => {
    save.reset();
    setName(selected?.display_name ?? '');
    setDescription(selected?.description ?? '');
    setDialog('edit');
  };

  return (
    <div className="flex min-h-full max-[1023px]:flex-col">
      <div className="flex min-w-0 flex-1 flex-col gap-da-md px-da-xl pb-da-2xl pt-da-lg">
        <PageHeader
          breadcrumb={['Dữ liệu', 'Ngữ nghĩa', 'Hạn định']}
          title={`Hạn định nghiệp vụ · ${items.length}`}
          description="Bộ lọc có tên, dùng lại qua nhiều chỉ số (ví dụ Chỉ thực tế, Loại trừ nội bộ). Soạn bằng cây điều kiện; chứng nhận ở Hộp thư."
          actions={
            <Button kind="primary" onClick={openAdd}>
              Thêm hạn định
            </Button>
          }
        />
        <AsyncRegion state={conditions} what="hạn định nghiệp vụ" skeletonRows={6}>
          {() => (
            <>
              <TableToolbar view={view} placeholder="Tìm mã, tên…" searchLabel="Tìm hạn định" />
              <table className="w-full table-fixed border-collapse overflow-hidden rounded-md border border-border da-body-small">
                <thead>
                  <tr className="border-b border-border bg-subtle text-left text-muted-foreground da-caption">
                    <SortableTh
                      view={view}
                      column="code"
                      className="w-[200px] px-da-sm py-da-sm font-normal"
                    >
                      Mã
                    </SortableTh>
                    <SortableTh view={view} column="name" className="px-da-sm py-da-sm font-normal">
                      Tên
                    </SortableTh>
                    <SortableTh
                      view={view}
                      column="status"
                      className="w-[120px] px-da-sm py-da-sm font-normal"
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
                          kind="ghost"
                          size="sm"
                          type="button"
                          onClick={() => setPicked(d.id)}
                          className="da-mono text-left hover:underline"
                        >
                          {d.code}
                        </Button>
                      </td>
                      <td className="truncate px-da-sm py-[7px]">{d.display_name}</td>
                      <td className="px-da-sm py-[7px]">
                        <StatusChip tone={STATUS[d.status as Status].tone}>
                          {STATUS[d.status as Status].label}
                        </StatusChip>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <TablePager view={view} />
            </>
          )}
        </AsyncRegion>
      </div>
      {selected && (
        <aside
          aria-label={`Hạn định ${selected.code}`}
          className="flex w-[360px] shrink-0 flex-col gap-da-md border-l border-border px-da-lg pt-da-lg max-[1023px]:w-full max-[1023px]:border-l-0"
        >
          <div className="flex items-center gap-da-sm">
            <h2 className="min-w-0 flex-1 text-foreground da-heading-2 da-mono">{selected.code}</h2>
            <StatusChip tone={STATUS[selected.status as Status].tone}>
              {STATUS[selected.status as Status].label}
            </StatusChip>
          </div>
          <p className="text-foreground da-body-small">{selected.display_name}</p>
          {selected.description && (
            <p className="text-muted-foreground da-body-small">{selected.description}</p>
          )}
          <AsyncRegion state={detail} what="phiên bản" skeletonRows={2}>
            {(d) => (
              <>
                <dl className="flex flex-col gap-da-sm da-body-small">
                  <div>
                    <dt className="text-muted-foreground da-caption">Phiên bản</dt>
                    <dd className="flex flex-col gap-1">
                      {(d.versions ?? []).map((v) => (
                        <span key={v.id} className="flex items-center gap-2">
                          v{v.version}
                          <StatusChip tone="neutral">{v.status}</StatusChip>
                        </span>
                      ))}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground da-caption">Dùng bởi</dt>
                    <dd>{(d.used_by_metric_ids ?? []).length} chỉ số</dd>
                  </div>
                </dl>
                {selected.status !== 'retired' && (
                  <div className="flex flex-wrap gap-da-sm">
                    <Button onClick={openVersion}>Sửa định nghĩa</Button>
                    <Button kind="ghost" onClick={openEdit}>
                      Sửa tên
                    </Button>
                    {latest?.status === 'draft' && (
                      <Button
                        kind="ghost"
                        loading={submitV.pending}
                        onClick={() =>
                          submitV.run({
                            key: selected.id,
                            id: selected.id,
                            version: latest.version,
                          })
                        }
                      >
                        Gửi duyệt
                      </Button>
                    )}
                    <Button
                      kind="ghost"
                      loading={retire.pending}
                      onClick={() => retire.run({ key: selected.id, id: selected.id })}
                    >
                      Ngừng dùng
                    </Button>
                  </div>
                )}
                {retire.error && (
                  <Notice tone="error">Không ngừng được: {retire.error.message}</Notice>
                )}
              </>
            )}
          </AsyncRegion>
        </aside>
      )}
      <Dialog
        open={dialog !== null}
        size="lg"
        title={
          dialog === 'add'
            ? 'Thêm hạn định'
            : dialog === 'version'
              ? `Sửa định nghĩa ${selected?.code}`
              : `Sửa tên ${selected?.code}`
        }
        submitLabel="Lưu"
        submitting={save.pending}
        error={save.error?.message}
        onClose={() => setDialog(null)}
        onSubmit={() =>
          save.run({
            key: dialog ?? 'x',
            kind: dialog as 'add' | 'version' | 'edit',
            id: selected?.id,
          })
        }
      >
        <div className="flex flex-col gap-da-md">
          {dialog === 'add' && (
            <Field label="Mã">
              <input value={code} onChange={(e) => setCode(e.target.value)} className={input} />
            </Field>
          )}
          {dialog !== 'version' && (
            <>
              <Field label="Tên">
                <input value={name} onChange={(e) => setName(e.target.value)} className={input} />
              </Field>
              <Field label="Mô tả">
                <input
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  className={input}
                />
              </Field>
            </>
          )}
          {dialog !== 'edit' && (
            <Field label="Điều kiện">
              <ConditionTreeEditor value={tree} onChange={setTree} />
            </Field>
          )}
        </div>
      </Dialog>
    </div>
  );
}
