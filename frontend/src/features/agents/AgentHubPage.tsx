import { useMemo, useState, type ReactNode } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { DetailPanel } from '../../design-system/DetailPanel';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { Tabs } from '../../design-system/Tabs';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import {
  deleteTemplate,
  getAgentTemplate,
  listAgentTemplates,
  renameTemplate,
  unusableSkillsText,
} from '../../lib/v1/agentTemplates';
import { listAgents } from '../../lib/v1/api';
import type { components } from '../../lib/v1/schema';
import { personNames } from '../../lib/v1/me';
import type { AgentDef } from '../../lib/v1/types';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { agentStatus } from './agentStatus';
import { CopyAgentDialog } from './CopyAgentDialog';
import { SaveTemplateDialog } from './SaveTemplateDialog';

/*
 * "Agent Hub" (UI-14, docs/design/ui.md §4.5): the organisation's agent templates (pattern A, a row
 * opens its panel) and the agents of this Data Space, from which to copy one or save one as a
 * template. "Dùng mẫu này" opens Create agent with the template.
 */
type Template = components['schemas']['TemplateSummary'];
type Tab = 'templates' | 'agents';

const TABS: { value: Tab; label: string }[] = [
  { value: 'templates', label: 'Mẫu' },
  { value: 'agents', label: 'Agent trong Data Space' },
];
const SOURCE_LABEL = { builtin: 'Có sẵn', org: 'Của tổ chức' } as const;
const KIND_LABEL: Record<Template['kind'], string> = {
  analysis: 'Phân tích',
  monitor: 'Giám sát',
  report: 'Báo cáo',
  reconcile: 'Đối soát',
  data_prep: 'Chuẩn bị dữ liệu',
  data_quality: 'Chất lượng dữ liệu',
  document: 'Tài liệu',
  custom: 'Tuỳ chỉnh',
};
const LIMIT_LABEL: Record<string, string> = { max_cost_per_run: 'Chi phí tối đa một lượt' };

export default function AgentHubPage() {
  const [tab, setTab] = useState<Tab>('templates');
  return (
    <div className="flex min-h-full flex-col">
      <PageHeader bordered breadcrumb={['Agents', 'Agent Hub']} title="Agent Hub" />
      <Tabs<Tab>
        label="Phần của Agent Hub"
        items={TABS}
        value={tab}
        onChange={setTab}
        className="pl-da-2xl"
      />
      {tab === 'templates' ? <TemplatesTab /> : <AgentsTab />}
    </div>
  );
}

/** Every page of the list: the api pages it, and the facet counts come with the first. */
async function loadTemplates() {
  const first = await listAgentTemplates();
  const items = [...first.items];
  for (let token = first.next_page_token; token; ) {
    const page = await listAgentTemplates({ page_token: token });
    items.push(...page.items);
    token = page.next_page_token;
  }
  return items;
}

function LoadError({ error, what, reload }: { error: Error; what: string; reload: () => void }) {
  const access = forbiddenOf(error, what);
  return access ? (
    <AccessDenied access={access} />
  ) : (
    <Notice
      tone="error"
      action={
        <Button kind="secondary" size="sm" onClick={reload}>
          Thử lại
        </Button>
      }
    >
      Không tải được {what}. {error.message}
    </Notice>
  );
}

function TemplatesTab() {
  const { navigate } = useAppState();
  const canCreate = useCapabilities().has('create_agent');
  const templates = useV1(['listAgentTemplates'], loadTemplates);
  const items = useMemo(() => templates.data ?? [], [templates.data]);
  const creators = useV1(
    ['personNames', 'agentTemplates', ...new Set(items.map((t) => t.created_by))],
    items.length ? () => personNames(items.map((t) => t.created_by)) : null,
  );
  const creatorOf = (template: Template) =>
    (template.created_by && creators.data?.get(template.created_by)) || '';
  const view = useTableView(items, {
    search: (t) => `${t.name} ${t.description ?? ''} ${KIND_LABEL[t.kind]}`,
    filters: [
      {
        id: 'source',
        label: 'Nguồn',
        value: (t) => t.source,
        text: (value) => SOURCE_LABEL[value as Template['source']],
      },
    ],
    sorts: [
      { id: 'name', value: (t) => t.name },
      { id: 'source', value: (t) => t.source },
      { id: 'kind', value: (t) => KIND_LABEL[t.kind] },
      { id: 'skills', value: (t) => t.skill_count },
      { id: 'uses', value: (t) => t.use_count },
      { id: 'creator', value: creatorOf },
    ],
  });
  const [openId, setOpenId] = useState<string | null>(null);
  const open = items.find((t) => t.id === openId);
  const [renaming, setRenaming] = useState<Template | null>(null);
  const [deleting, setDeleting] = useState<Template | null>(null);
  const toast = useToast();
  const remove = useV1Mutation((template: Template) => deleteTemplate(template.id), {
    invalidates: [['listAgentTemplates']],
    onSuccess: (_, template) => {
      toast({ tone: 'success', message: `Đã xoá mẫu “${template.name}”` });
      if (openId === template.id) setOpenId(null);
      setDeleting(null);
    },
  });
  const use = (template: Template) => navigate('agents', 'BUILDER', template.id);

  return (
    <>
      <ManagePage
        view={view}
        noun="mẫu"
        searchPlaceholder="Tìm mẫu theo tên hoặc mô tả"
        rowKey={(t) => t.id}
        rowLabel={(t) => t.name}
        loading={templates.loading && !templates.data}
        error={
          templates.error && !templates.data ? (
            <LoadError error={templates.error} what="danh sách mẫu" reload={templates.reload} />
          ) : undefined
        }
        empty={
          <div className="px-6 py-6">
            <EmptyState
              icon="agent"
              title="Chưa có mẫu nào"
              description="Lưu một agent đang chạy tốt thành mẫu để cả tổ chức dùng lại."
            />
          </div>
        }
        onOpen={(t) => setOpenId(t.id)}
        openKey={openId}
        rowActions={(t) => [
          ...(canCreate
            ? [{ label: 'Dùng mẫu này', icon: 'sparkles' as const, onSelect: () => use(t) }]
            : []),
          ...(t.can_edit ? [{ label: 'Đổi tên', onSelect: () => setRenaming(t) }] : []),
          ...(t.can_delete ? [{ label: 'Xoá', danger: true, onSelect: () => setDeleting(t) }] : []),
        ]}
        columns={[
          {
            id: 'name',
            header: 'Tên mẫu',
            cell: (t) => (
              <div className="flex min-w-0 flex-col">
                <span className="truncate font-medium">{t.name}</span>
                <span className="truncate text-[12px] text-muted-foreground">{t.description}</span>
              </div>
            ),
          },
          {
            id: 'source',
            header: 'Nguồn',
            cell: (t) => (
              <Badge tone={t.source === 'builtin' ? 'neutral' : 'accent'}>
                {SOURCE_LABEL[t.source]}
              </Badge>
            ),
          },
          { id: 'kind', header: 'Loại', cell: (t) => KIND_LABEL[t.kind] },
          { id: 'skills', header: 'Kỹ năng', cell: (t) => t.skill_count },
          { id: 'uses', header: 'Lượt dùng', cell: (t) => t.use_count },
          { id: 'creator', header: 'Người tạo', cell: (t) => creatorOf(t) || '—' },
        ]}
        detail={
          open && (
            <DetailPanel
              label={`Chi tiết mẫu ${open.name}`}
              title={open.name}
              onClose={() => setOpenId(null)}
              actions={
                <>
                  {open.can_edit && (
                    <Button size="sm" kind="secondary" onClick={() => setRenaming(open)}>
                      Đổi tên
                    </Button>
                  )}
                  {open.can_delete && (
                    <Button size="sm" kind="secondary" onClick={() => setDeleting(open)}>
                      Xoá
                    </Button>
                  )}
                  {canCreate && (
                    <Button size="sm" kind="primary" onClick={() => use(open)}>
                      Dùng mẫu này
                    </Button>
                  )}
                </>
              }
            >
              <TemplateDetail templateId={open.id} />
            </DetailPanel>
          )
        }
      />
      {renaming && (
        <RenameDialog key={renaming.id} template={renaming} onClose={() => setRenaming(null)} />
      )}
      <ConfirmDialog
        open={deleting !== null}
        title="Xoá mẫu này?"
        confirmLabel="Xoá"
        loading={remove.pending}
        error={remove.error?.message}
        onConfirm={() => deleting && remove.run(deleting)}
        onCancel={() => {
          setDeleting(null);
          remove.reset();
        }}
      >
        Mẫu “{deleting?.name}” biến khỏi danh sách. Các agent đã tạo từ mẫu này vẫn giữ nguyên.
      </ConfirmDialog>
    </>
  );
}

function Section({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-1">
      <h3 className="text-[12px] text-muted-foreground">{label}</h3>
      <div className="text-[13px]">{children}</div>
    </section>
  );
}

const checkpointText = (checkpoint: unknown): string =>
  typeof checkpoint === 'string'
    ? checkpoint
    : String((checkpoint as { text?: string }).text ?? '');

function TemplateDetail({ templateId }: { templateId: string }) {
  const detail = useV1(['getAgentTemplate', templateId], () => getAgentTemplate(templateId));
  return (
    <AsyncRegion state={detail} what="chi tiết mẫu">
      {(template) => {
        const { config } = template;
        const limits = Object.entries(config.limits ?? {});
        const checkpoints = (config.checkpoints ?? []).map(checkpointText).filter(Boolean);
        const hidden = template.skills.filter((skill) => !skill.visible).length;
        return (
          <div className="flex flex-col gap-3">
            <Section label="Mục tiêu">{config.goal}</Section>
            <Section label="Kỹ năng">
              {template.skills.length === 0 ? (
                '—'
              ) : (
                <ul className="flex flex-col gap-1">
                  {template.skills
                    .filter((skill) => skill.visible)
                    .map((skill) => (
                      <li key={skill.id}>{skill.name ?? skill.id}</li>
                    ))}
                  {hidden > 0 && (
                    <li>
                      <Badge tone="warning">{unusableSkillsText(hidden)}</Badge>
                    </li>
                  )}
                </ul>
              )}
            </Section>
            <Section label="Công cụ">
              {(config.tools ?? []).map((tool) => tool.tool).join(', ') || '—'}
            </Section>
            <Section label="Giới hạn">
              {limits.length === 0
                ? '—'
                : limits.map(([key, value]) => (
                    <div key={key}>
                      {LIMIT_LABEL[key] ?? key}: {String(value)}
                    </div>
                  ))}
            </Section>
            <Section label="Điểm dừng chờ người">
              {checkpoints.length === 0
                ? '—'
                : checkpoints.map((text) => <div key={text}>{text}</div>)}
            </Section>
          </div>
        );
      }}
    </AsyncRegion>
  );
}

function RenameDialog({ template, onClose }: { template: Template; onClose: () => void }) {
  const toast = useToast();
  const [name, setName] = useState(template.name);
  const rename = useV1Mutation(() => renameTemplate(template.id, { name: name.trim() }), {
    invalidates: [['listAgentTemplates'], ['getAgentTemplate', template.id]],
    onSuccess: () => {
      toast({ tone: 'success', message: 'Đã đổi tên mẫu' });
      onClose();
    },
  });
  return (
    <Dialog
      open
      title="Đổi tên mẫu"
      onClose={onClose}
      onSubmit={() => rename.run()}
      submitLabel="Lưu"
      submitting={rename.pending}
      canSubmit={name.trim() !== '' && name.trim() !== template.name}
      error={rename.error?.message}
    >
      <Field label="Tên mẫu">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
    </Dialog>
  );
}

function AgentsTab() {
  const canCreate = useCapabilities().has('create_agent');
  const agents = useV1(['listAgents'], listAgents);
  const items = useMemo(
    () => (agents.data?.items ?? []).filter((a) => a.status !== 'retired'),
    [agents.data],
  );
  const view = useTableView(items, {
    search: (a) => `${a.name} ${a.code} ${a.goal ?? ''}`,
    sorts: [
      { id: 'name', value: (a) => a.name },
      { id: 'status', value: (a) => agentStatus(a).label },
    ],
  });
  const [copying, setCopying] = useState<AgentDef | null>(null);
  const [saving, setSaving] = useState<AgentDef | null>(null);

  return (
    <>
      <ManagePage
        view={view}
        noun="agent"
        searchPlaceholder="Tìm agent theo tên hoặc mã"
        rowKey={(a) => a.id}
        rowLabel={(a) => a.name}
        loading={agents.loading && !agents.data}
        error={
          agents.error && !agents.data ? (
            <LoadError error={agents.error} what="danh sách agent" reload={agents.reload} />
          ) : undefined
        }
        empty={
          <div className="px-6 py-6">
            <EmptyState
              icon="agent"
              title="Chưa có agent nào trong Data Space này"
              description="Tạo agent đầu tiên từ một mẫu hoặc từ mô tả."
            />
          </div>
        }
        rowActions={(agent) => [
          ...(canCreate
            ? [{ label: 'Sao chép', icon: 'layers' as const, onSelect: () => setCopying(agent) }]
            : []),
          ...(canCreate && agent.can_manage
            ? [
                {
                  label: 'Lưu thành mẫu',
                  icon: 'bookmark' as const,
                  onSelect: () => setSaving(agent),
                },
              ]
            : []),
        ]}
        columns={[
          {
            id: 'name',
            header: 'Agent',
            cell: (a) => (
              <div className="flex min-w-0 flex-col">
                <span className="truncate font-medium">{a.name}</span>
                <span className="truncate text-[12px] text-muted-foreground">{a.goal}</span>
              </div>
            ),
          },
          { header: 'Mã', cell: (a) => a.code },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (a) => {
              const status = agentStatus(a);
              return <StatusChip tone={status.tone}>{status.label}</StatusChip>;
            },
          },
        ]}
      />
      <CopyAgentDialog agent={copying} onClose={() => setCopying(null)} />
      <SaveTemplateDialog agent={saving} onClose={() => setSaving(null)} />
    </>
  );
}
