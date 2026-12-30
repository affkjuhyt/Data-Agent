import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Textarea } from '../../design-system/Textarea';
import { EmptyState } from '../../design-system/EmptyState';
import { Menu } from '../../design-system/Menu';
import { StatusChip } from '../../design-system/StatusChip';
import { RecordTable, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { Button } from '../../design-system/Button';
import { disablePolicy, listAccessPolicies, type AccessPolicy } from '../../lib/v1/adminAccess';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import PolicyDetail from './PolicyDetail';
import { POLICY_KIND, POLICY_STATUS } from './policyLabels';

/*
 * Rail item "Chính sách dữ liệu" (UC-11-02). With an id it is "P11 · Chính sách dữ liệu"
 * (2305:19617, PolicyDetail). Without one it lists the policies in the P11 table idiom (Figma
 * has no list frame); an active policy can be turned off through "Xác nhận · policyOff".
 */
export default function PoliciesPage() {
  const { routeId } = useAppState();
  return routeId ? <PolicyDetail id={routeId} /> : <PolicyList />;
}

function PolicyList() {
  const { navigate } = useAppState();
  const toast = useToast();
  const policies = useV1(['listAccessPolicies'], listAccessPolicies);
  const [turningOff, setTurningOff] = useState<AccessPolicy | null>(null);
  const [reason, setReason] = useState('');
  const [invalid, setInvalid] = useState<string>();

  const items = policies.data?.items ?? [];
  const active = items.filter((p) => p.status === 'active').length;
  const view = useTableView(items, {
    search: (p) =>
      `${p.name} ${p.code} ${p.data_space_name} ${POLICY_KIND[p.kind]} ${POLICY_STATUS[p.status].label}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (p) => POLICY_STATUS[p.status].label }],
    sorts: [
      { id: 'name', value: (p) => p.name },
      { id: 'space', value: (p) => p.data_space_name },
      { id: 'kind', value: (p) => POLICY_KIND[p.kind] },
      { id: 'status', value: (p) => POLICY_STATUS[p.status].label },
    ],
    pageSize: 50,
  });

  const turnOff = useV1Mutation((p: AccessPolicy) => disablePolicy(p.id, reason.trim()), {
    invalidates: [['listAccessPolicies']],
    onSuccess: (_, p) => {
      toast({ tone: 'success', message: `Đã tắt ${p.code || p.name}` });
      setTurningOff(null);
      setReason('');
    },
  });

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        bordered
        breadcrumb={['Quản trị', 'Chính sách dữ liệu']}
        title="Chính sách dữ liệu"
        description={
          policies.data
            ? `${items.length} chính sách · ${active} đang bật · áp ở tầng truy vấn cho người, agent và mọi kênh`
            : undefined
        }
      />
      <div className="flex min-h-0 flex-1 flex-col px-da-3xl pt-da-xl pb-da-xl">
        <AsyncRegion
          state={policies}
          what="chính sách"
          skeletonRows={5}
          isEmpty={(p) => p.items.length === 0}
          empty={
            <EmptyState
              icon="shield"
              title="Chưa có chính sách dữ liệu"
              description="Chính sách giới hạn dòng, ẩn cột hoặc che giá trị theo vai trò và thuộc tính của người hỏi."
            />
          }
        >
          {() => (
            <div className="flex min-h-0 flex-1 flex-col gap-da-lg">
              <TableToolbar
                view={view}
                placeholder="Tìm chính sách…"
                searchLabel="Tìm chính sách"
              />
              <RecordTable
                fill
                view={view}
                className="w-full border-collapse"
                rowClassName="border-b border-border align-middle hover:bg-subtle"
                rowKey={(policy) => policy.id}
                columns={[
                  {
                    id: 'name',
                    header: 'Chính sách',
                    cell: (policy) => (
                      <Button
                        wrap
                        kind="ghost"
                        size="sm"
                        type="button"
                        className="flex min-w-0 flex-col gap-[2px]"
                        onClick={() => navigate('admin', 'POLICIES', policy.id)}
                      >
                        <span className="truncate text-foreground da-body-strong">
                          {policy.name}
                        </span>
                        <span className="text-muted-foreground da-mono">
                          {policy.code || `phiên bản ${policy.version}`}
                        </span>
                      </Button>
                    ),
                  },
                  {
                    id: 'space',
                    header: 'Data Space',
                    headerClassName: 'w-[200px]',
                    className: 'text-foreground da-body-small',
                    cell: (policy) =>
                      policy.inherited ? `Đặt ở ${policy.data_space_name}` : policy.data_space_name,
                  },
                  {
                    id: 'kind',
                    header: 'Loại',
                    headerClassName: 'w-[180px]',
                    className: 'text-muted-foreground da-body-small',
                    cell: (policy) => POLICY_KIND[policy.kind],
                  },
                  {
                    id: 'status',
                    header: 'Trạng thái',
                    headerClassName: 'w-[120px]',
                    cell: (policy) => (
                      <StatusChip tone={POLICY_STATUS[policy.status].tone}>
                        {POLICY_STATUS[policy.status].label}
                      </StatusChip>
                    ),
                  },
                  {
                    header: <span className="sr-only">Thao tác</span>,
                    headerClassName: 'w-[40px]',
                    className: 'px-da-xs text-right',
                    cell: (policy) => (
                      <Menu
                        label={`Thao tác với ${policy.code || policy.name}`}
                        items={[
                          {
                            label: 'Mở',
                            icon: 'external-link',
                            onSelect: () => navigate('admin', 'POLICIES', policy.id),
                          },
                          ...(policy.status === 'active' && !policy.inherited
                            ? [
                                {
                                  label: 'Tắt chính sách',
                                  danger: true,
                                  onSelect: () => setTurningOff(policy),
                                },
                              ]
                            : []),
                        ]}
                      />
                    ),
                  },
                ]}
              />
            </div>
          )}
        </AsyncRegion>
      </div>
      <ConfirmDialog
        open={turningOff !== null}
        title="Tắt chính sách này?"
        confirmLabel="Tắt chính sách"
        loading={turnOff.pending}
        error={invalid ?? turnOff.error?.message}
        onCancel={() => {
          setTurningOff(null);
          setInvalid(undefined);
          turnOff.reset();
          setReason('');
        }}
        onConfirm={() => {
          if (!reason.trim()) {
            turnOff.reset();
            setInvalid('Ghi lý do tắt chính sách.');
          } else if (turningOff) {
            setInvalid(undefined);
            turnOff.run(turningOff);
          }
        }}
      >
        <span className="flex flex-col gap-da-sm">
          {typeof turningOff?.applied_this_week === 'number'
            ? `${turningOff.applied_this_week} yêu cầu tuần này được tự xử lý nhờ quy tắc. `
            : ''}
          Sau khi tắt, quy tắc này không còn giới hạn dữ liệu của Data Space.
          <Textarea
            aria-label="Lý do tắt"
            placeholder="Lý do tắt (bắt buộc)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
          />
        </span>
      </ConfirmDialog>
    </div>
  );
}
