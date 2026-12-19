import { useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Input } from '../../design-system/Input';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { formatDateTime } from '../../lib/formatVN';
import { listConfigs, type ConfigStatus } from '../../lib/v1/agentBuilder';
import { listDeployments, rollbackDeployment } from '../../lib/v1/agentControl';
import type { components } from '../../lib/v1/schema';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

/*
 * "Phiên bản": the config history with each version's change note, the deployments (the one
 * serving now first, badged Đang triển khai) and the rollback of a deployment that is rolling
 * or completed. Rolling back returns to the version the deployment replaced.
 */
type Deployment = components['schemas']['DeploymentView'];

const CONFIG_STATUS: Record<
  ConfigStatus,
  { label: string; tone: 'idle' | 'info' | 'success' | 'neutral' }
> = {
  draft: { label: 'Nháp', tone: 'idle' },
  testing: { label: 'Đang thử', tone: 'info' },
  passed: { label: 'Đạt bộ đánh giá', tone: 'success' },
  deployed: { label: 'Đang chạy', tone: 'success' },
  superseded: { label: 'Đã thay', tone: 'neutral' },
};
const DEPLOYMENT_STATUS: Record<string, string> = {
  pending_approval: 'Chờ duyệt',
  rolling: 'Đang triển khai',
  completed: 'Hoàn tất',
  rolled_back: 'Đã quay lui',
  cancelled: 'Đã huỷ',
};
const DEFAULT_REASON = 'Quay lui theo yêu cầu của người dùng.';
/** The deployment serving now: the one rolling, else the latest completed. */
const servingOf = (items: Deployment[]) => {
  const newest = [...items].sort((a, b) => b.created_at.localeCompare(a.created_at));
  return newest.find((d) => d.status === 'rolling') ?? newest.find((d) => d.status === 'completed');
};
const canRollBack = (d: Deployment) =>
  (d.status === 'rolling' || d.status === 'completed') && d.previous_version !== null;

export function VersionsTab({ agentId, canManage }: { agentId: string; canManage: boolean }) {
  const toast = useToast();
  const configs = useV1(['listAgentConfigs', agentId], () => listConfigs(agentId));
  const deployments = useV1(['listDeployments', agentId], () => listDeployments(agentId));
  const [rolling, setRolling] = useState<Deployment | null>(null);
  const [reason, setReason] = useState(DEFAULT_REASON);
  const rollback = useV1Mutation(
    (d: Deployment) => rollbackDeployment(d.id, reason.trim() || DEFAULT_REASON),
    {
      invalidates: [['listDeployments'], ['listAgentConfigs'], ['getAgent']],
      onSuccess: (_, d) => {
        setRolling(null);
        setReason(DEFAULT_REASON);
        toast({ tone: 'success', message: `Đã quay lui về v${d.previous_version}` });
      },
    },
  );
  const close = () => {
    setRolling(null);
    setReason(DEFAULT_REASON);
    rollback.reset();
  };

  return (
    <div className="flex flex-col gap-da-xl px-da-3xl pt-da-xl">
      <section className="flex flex-col gap-da-md">
        <h2 className="text-foreground da-heading-3">Triển khai</h2>
        <AsyncRegion
          state={deployments}
          what="triển khai"
          skeletonRows={2}
          isEmpty={(page) => page.items.length === 0}
          empty={
            <EmptyState
              icon="clock"
              title="Chưa triển khai phiên bản nào"
              description="Kích hoạt một phiên bản đã qua bộ đánh giá để nó chạy thật."
            />
          }
        >
          {(page) => (
            <table className="w-full border-collapse da-body-small">
              <thead>
                <tr className="border-b border-border text-left text-muted-foreground da-caption">
                  <th className="px-da-lg py-da-md font-normal">Phiên bản</th>
                  <th className="px-da-lg py-da-md font-normal">Tỷ lệ lượt</th>
                  <th className="px-da-lg py-da-md font-normal">Trạng thái</th>
                  <th className="px-da-lg py-da-md font-normal">Bắt đầu</th>
                  <th className="w-[140px]" />
                </tr>
              </thead>
              <tbody>
                {(() => {
                  const serving = servingOf(page.items);
                  return [...page.items]
                    .sort(
                      (a, b) =>
                        Number(b === serving) - Number(a === serving) ||
                        b.created_at.localeCompare(a.created_at),
                    )
                    .map((d) => (
                      <tr key={d.id} className="border-b border-border align-middle">
                        <td className="px-da-lg py-[9px] text-foreground da-body-strong">
                          v{d.config_version}
                          {d === serving && (
                            <StatusChip tone="success" className="ml-da-md">
                              Đang triển khai
                            </StatusChip>
                          )}
                        </td>
                        <td className="px-da-lg py-[9px]">{d.traffic_pct}%</td>
                        <td className="px-da-lg py-[9px]">
                          {DEPLOYMENT_STATUS[d.status] ?? d.status}
                          {d.rollback_reason && (
                            <span className="block text-muted-foreground da-caption">
                              {d.rollback_reason}
                            </span>
                          )}
                        </td>
                        <td className="px-da-lg py-[9px] text-muted-foreground">
                          {formatDateTime(d.started_at ?? d.created_at)}
                        </td>
                        <td className="px-da-lg py-[9px] text-right">
                          {canManage && canRollBack(d) && (
                            <Button size="sm" onClick={() => setRolling(d)}>
                              {`Quay lui về v${d.previous_version}`}
                            </Button>
                          )}
                        </td>
                      </tr>
                    ));
                })()}
              </tbody>
            </table>
          )}
        </AsyncRegion>
      </section>
      <section className="flex flex-col gap-da-md">
        <h2 className="text-foreground da-heading-3">Lịch sử cấu hình</h2>
        <AsyncRegion
          state={configs}
          what="phiên bản cấu hình"
          skeletonRows={3}
          isEmpty={(page) => page.items.length === 0}
          empty={
            <EmptyState
              title="Agent chưa có phiên bản cấu hình"
              description="Lưu cấu hình để tạo phiên bản đầu tiên."
            />
          }
        >
          {(page) => (
            <ul className="flex flex-col">
              {[...page.items]
                .sort((a, b) => b.version - a.version)
                .map((c) => (
                  <li
                    key={c.id}
                    className="flex items-center gap-da-lg border-b border-border py-[9px] da-body-small"
                  >
                    <span className="w-[48px] text-foreground da-body-strong">v{c.version}</span>
                    <span className="min-w-0 flex-1 text-foreground">
                      {c.change_note ?? (
                        <span className="text-muted-foreground">Không ghi chú</span>
                      )}
                    </span>
                    <span className="text-muted-foreground">{formatDateTime(c.created_at)}</span>
                    <StatusChip tone={CONFIG_STATUS[c.status].tone}>
                      {CONFIG_STATUS[c.status].label}
                    </StatusChip>
                  </li>
                ))}
            </ul>
          )}
        </AsyncRegion>
      </section>
      <ConfirmDialog
        open={rolling !== null}
        title={`Quay lui về v${rolling?.previous_version}?`}
        confirmLabel="Quay lui"
        loading={rollback.pending}
        error={rollback.error?.message}
        onCancel={close}
        onConfirm={() => rolling && rollback.run(rolling)}
      >
        Mọi lượt mới chạy bằng v{rolling?.previous_version}; lượt đã bắt đầu giữ phiên bản của nó.
        <Input
          className="mt-da-md"
          aria-label="Lý do quay lui"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </ConfirmDialog>
    </div>
  );
}
