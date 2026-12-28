import { useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Card } from '../../design-system/Card';
import { Checkbox } from '../../design-system/Checkbox';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { Table } from '../../design-system/Table';
import { useToast } from '../../design-system/Toast';
import { formatNumber } from '../../lib/formatVN';
import {
  assignModelRole,
  endpointHost,
  getAiPolicy,
  listModelRoles,
  listProviderModels,
  listProviders,
  revertModelRole,
  saveAiPolicy,
  taskLabel,
  type AiPolicy,
  type AiProvider,
  type ModelRole,
} from '../../lib/v1/adminPlatform';
import { useV1, useV1Mutation, type V1State } from '../../lib/v1/useV1';
import { ModelNameInput } from './ProviderSetup';

/*
 * "Vai trò & model" (D117): which model serves each role of the agent. LiteLLM's own deployments
 * are the local models; pointing a role at a provider's model adds a deployment LiteLLM serves
 * first, "Về tại chỗ" removes it. A model outside the organisation receives the role's whole
 * context, internal data included, so the dialog says so and asks for it to be accepted.
 */

const TH = 'px-da-lg py-da-md text-left font-normal text-muted-foreground da-caption';
const TD = 'px-da-lg py-[10px] align-top';

const windowText = (tokens: number | null | undefined) =>
  tokens ? `${formatNumber(tokens)} token` : 'cửa sổ chưa khai báo';

function servingText(role: ModelRole) {
  const a = role.assignment;
  if (a && role.serving?.source === 'assigned')
    return {
      main: `${a.provider_name ?? 'Provider'} · ${a.model_name}`,
      sub: windowText(role.serving.max_input_tokens),
    };
  const local = role.serving ?? role.local;
  if (!local) return { main: 'Không có model', sub: 'LiteLLM không phục vụ vai trò này' };
  return {
    main: `Tại chỗ · ${local.profile ?? local.model}`,
    sub: [windowText(local.max_input_tokens), local.host].filter(Boolean).join(' · '),
  };
}

function statusOf(role: ModelRole): {
  tone: 'success' | 'info' | 'warning' | 'neutral';
  label: string;
} {
  if (role.drift) return { tone: 'warning', label: 'Cổng mô hình chưa khớp' };
  if (role.served_externally ?? role.assignment?.provider_kind === 'frontier')
    return { tone: 'info', label: 'Model bên ngoài' };
  if (role.assignment) return { tone: 'success', label: 'Provider tại chỗ' };
  return { tone: 'neutral', label: 'Mặc định tại chỗ' };
}

export function RolesTab({ policy }: { policy: V1State<AiPolicy> }) {
  const toast = useToast();
  const roles = useV1(['listModelRoles'], listModelRoles);
  const [editing, setEditing] = useState<ModelRole | null>(null);
  const [reverting, setReverting] = useState<ModelRole | null>(null);
  const revert = useV1Mutation((role: ModelRole) => revertModelRole(role.role), {
    invalidates: [['listModelRoles']],
    onSuccess: (_, role) => {
      setReverting(null);
      toast({ tone: 'success', message: `“${role.label}” đã về mô hình tại chỗ.` });
    },
  });

  return (
    <div className="flex flex-col gap-da-xl px-da-3xl pt-da-xl pb-da-3xl">
      <AsyncRegion state={roles} what="vai trò của agent" skeletonRows={6}>
        {(data) => (
          <>
            {data.gateway === 'no_data' && (
              <Notice tone="error">
                Không đọc được cổng mô hình LiteLLM: {data.gateway_error}
              </Notice>
            )}
            {data.assign_blocked_reason && (
              <Notice tone="info">{data.assign_blocked_reason}</Notice>
            )}
            <LocalModels roles={data.roles} />
            <Card size="sm" title={`Vai trò của agent · ${data.roles.length}`}>
              <div className="overflow-x-auto rounded-md border border-border">
                <Table className="w-full border-collapse">
                  <thead>
                    <tr className="border-b border-border bg-subtle">
                      <th className={TH}>Vai trò</th>
                      <th className={TH}>Tác vụ</th>
                      <th className={TH}>Đang phục vụ</th>
                      <th className={TH}>Trạng thái</th>
                      <th className={TH}>
                        <span className="sr-only">Thao tác</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.roles.map((role) => {
                      const serving = servingText(role);
                      const status = statusOf(role);
                      return (
                        <tr key={role.role} className="border-b border-border last:border-b-0">
                          <td className={TD}>
                            <div className="flex flex-col gap-[2px]">
                              <span className="text-foreground da-body-strong">{role.label}</span>
                              <span className="text-muted-foreground da-caption">
                                <span className="da-mono">{role.role}</span> · {role.description}
                              </span>
                            </div>
                          </td>
                          <td className={`${TD} text-foreground da-body-small`}>
                            {taskLabel(role.task)}
                            {role.local_only && (
                              <div>
                                <StatusChip tone="neutral">Chỉ tại chỗ</StatusChip>
                              </div>
                            )}
                          </td>
                          <td className={TD}>
                            <div className="flex flex-col gap-[2px]">
                              <span className="text-foreground da-body-small">{serving.main}</span>
                              <span className="text-muted-foreground da-caption">
                                {serving.sub}
                              </span>
                            </div>
                          </td>
                          <td className={TD}>
                            <StatusChip tone={status.tone}>{status.label}</StatusChip>
                          </td>
                          <td className={`${TD} text-right`}>
                            <div className="flex justify-end gap-da-sm">
                              {(role.assignment || role.drift) && (
                                <Button
                                  disabled={!data.can_assign && !role.assignment}
                                  onClick={() => {
                                    revert.reset();
                                    setReverting(role);
                                  }}
                                >
                                  Về tại chỗ
                                </Button>
                              )}
                              <Button
                                disabled={!data.can_assign || role.fixed_reason !== null}
                                aria-label={`Đổi model cho ${role.label}`}
                                title={role.fixed_reason ?? undefined}
                                onClick={() => setEditing(role)}
                              >
                                Đổi model
                              </Button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </Table>
              </div>
            </Card>
          </>
        )}
      </AsyncRegion>

      {editing && policy.data && (
        <AssignDialog
          role={editing}
          policy={policy.data}
          onClose={() => setEditing(null)}
          onDone={(message) => {
            setEditing(null);
            toast({ tone: 'success', message });
          }}
        />
      )}
      <ConfirmDialog
        open={reverting !== null}
        tone="primary"
        title={`Đưa “${reverting?.label ?? ''}” về mô hình tại chỗ?`}
        confirmLabel="Về tại chỗ"
        loading={revert.pending}
        error={revert.error?.message}
        onConfirm={() => reverting && revert.run(reverting)}
        onCancel={() => setReverting(null)}
      >
        Từ lời gọi tiếp theo vai trò này chạy trên model tại chỗ của cổng LiteLLM.
      </ConfirmDialog>
    </div>
  );
}

/** The on-site models LiteLLM serves, once each, with the roles they serve. */
function LocalModels({ roles }: { roles: ModelRole[] }) {
  const byModel = new Map<string, { text: string; sub: string; roles: string[] }>();
  for (const role of roles) {
    if (!role.local) continue;
    const key = `${role.local.model}|${role.local.host ?? ''}`;
    const entry = byModel.get(key) ?? {
      text: role.local.profile ?? role.local.model,
      sub: [role.local.model, windowText(role.local.max_input_tokens), role.local.host]
        .filter(Boolean)
        .join(' · '),
      roles: [],
    };
    entry.roles.push(role.label);
    byModel.set(key, entry);
  }
  return (
    <Card size="sm" title={`Mô hình tại chỗ · ${byModel.size}`}>
      {byModel.size === 0 ? (
        <p className="text-muted-foreground da-body-small">
          Cổng mô hình chưa báo model tại chỗ nào.
        </p>
      ) : (
        <ul className="flex flex-col gap-da-md">
          {[...byModel.values()].map((m) => (
            <li key={m.sub} className="flex flex-col gap-[2px]">
              <span className="text-foreground da-body-strong">{m.text}</span>
              <span className="text-muted-foreground da-caption">{m.sub}</span>
              <span className="text-muted-foreground da-caption">
                Phục vụ: {m.roles.join(', ')}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function AssignDialog({
  role,
  policy,
  onClose,
  onDone,
}: {
  role: ModelRole;
  policy: AiPolicy;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const providers = useV1(['listProviders'], listProviders);
  const usable = (providers.data?.items ?? []).filter(
    (p) => p.enabled && (p.kind === 'local' || !role.local_only),
  );
  const [providerId, setProviderId] = useState<string | null>(role.assignment?.provider_id ?? null);
  const provider: AiProvider | undefined = usable.find((p) => p.id === providerId);
  const models = useV1(
    ['listProviderModels', providerId],
    providerId ? () => listProviderModels(providerId) : null,
  );
  const [model, setModelName] = useState(role.assignment?.model_name ?? '');
  // What was accepted was this provider and this model: another choice asks again.
  const [accepted, setAccepted] = useState(false);
  const [allowTask, setAllowTask] = useState(false);
  const setModel = (next: string) => {
    setModelName(next);
    setAccepted(false);
  };
  const frontier = provider?.kind === 'frontier';
  const taskAllowed = policy.frontier_allowed && policy.frontier.tasks.includes(role.task);
  // Turning frontier on for the organisation also lets out the tasks it allowed before.
  const alsoEnabled = policy.frontier_allowed
    ? []
    : policy.frontier.tasks.filter((t) => t !== role.task);

  const assign = useV1Mutation(
    async () => {
      if (frontier && !taskAllowed) {
        const current = await getAiPolicy();
        if (current.frontier_version !== policy.frontier_version)
          throw new Error(
            'Chính sách AI vừa được người khác đổi: đóng hộp thoại, xem lại rồi thử lại.',
          );
        await saveAiPolicy({
          ...current,
          frontier_allowed: true,
          frontier: {
            ...current.frontier,
            tasks: [...new Set([...current.frontier.tasks, role.task])],
          },
        });
      }
      return assignModelRole(role.role, {
        provider_id: providerId ?? '',
        model_name: model.trim(),
        accept_data_exposure: frontier && accepted,
      });
    },
    {
      invalidates: [['listModelRoles'], ['getAiPolicy']],
      onSuccess: () =>
        onDone(`“${role.label}” đang chạy trên ${provider?.name} · ${model.trim()}.`),
    },
  );

  const ready =
    provider !== undefined &&
    model.trim() !== '' &&
    (!frontier || (accepted && (taskAllowed || allowTask)));

  return (
    <Dialog
      size="md"
      open
      title={`Đổi model · ${role.label}`}
      description={role.description}
      submitLabel="Áp dụng"
      submitting={assign.pending}
      canSubmit={ready}
      error={assign.error?.message ?? providers.error?.message}
      onSubmit={() => assign.run()}
      onClose={onClose}
    >
      <Field
        label="Provider"
        hint={
          role.local_only
            ? 'Vai trò này chỉ chạy tại chỗ: chỉ provider tại chỗ được chọn.'
            : 'Chỉ provider đang bật; provider bên ngoài phải được AC06 duyệt trước khi bật.'
        }
      >
        <Select
          label="Provider"
          placeholder={usable.length ? 'Chọn provider' : 'Chưa có provider nào đang bật'}
          options={usable.map((p) => ({
            value: p.id,
            label: `${p.name} · ${p.kind === 'local' ? 'tại chỗ' : 'bên ngoài'}`,
          }))}
          value={providerId}
          onChange={(id) => {
            setProviderId(id);
            setModel(usable.find((p) => p.id === id)?.model_name ?? '');
            setAllowTask(false);
          }}
        />
      </Field>
      {provider && (
        <p className="text-muted-foreground da-caption">
          Máy chủ: <span className="da-mono">{endpointHost(provider.endpoint_label)}</span>
          {provider.region_text ? ` · ${provider.region_text}` : ''}
        </p>
      )}
      {provider && (
        <Field
          label="Model"
          hint={
            models.error
              ? `Không lấy được danh sách model: ${models.error.message}`
              : models.data
                ? `${models.data.models.length} model của provider.`
                : 'Đang lấy danh sách model…'
          }
        >
          <ModelNameInput
            listId="role-models"
            value={model}
            onChange={setModel}
            models={models.data?.models ?? []}
          />
        </Field>
      )}
      {frontier && (
        <>
          <Notice tone="warning">
            Vai trò “{role.label}” đọc dữ liệu nội bộ của mọi Data Space ({role.description}). Gán
            cho model bên ngoài nghĩa là toàn bộ ngữ cảnh đó, kể cả dữ liệu nội bộ và mật, được gửi
            tới {provider?.name} ({provider && endpointHost(provider.endpoint_label)},{' '}
            {provider?.region_text}); lời gọi không còn lọc theo nhãn Công khai. Mỗi thay đổi được
            ghi kiểm toán.
          </Notice>
          {!taskAllowed && (
            <Checkbox checked={allowTask} onChange={setAllowTask}>
              {policy.frontier_allowed
                ? `Cho phép tác vụ “${taskLabel(role.task)}” dùng model bên ngoài (Chính sách AI)`
                : `Bật model bên ngoài cho cả tổ chức và cho phép tác vụ “${taskLabel(role.task)}” (Chính sách AI)`}
              {alsoEnabled.length > 0 &&
                `; các tác vụ đã cho phép trước đó cũng sẽ dùng được: ${alsoEnabled.map(taskLabel).join(', ')}`}
            </Checkbox>
          )}
          <Checkbox checked={accepted} onChange={setAccepted}>
            Tôi hiểu dữ liệu của vai trò này rời khỏi hệ thống và chấp nhận
          </Checkbox>
        </>
      )}
    </Dialog>
  );
}
