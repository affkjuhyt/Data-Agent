import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { LinkButton } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import { Segmented } from '../../design-system/Segmented';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatDate } from '../../lib/formatVN';
import { createSkill, listSkills, type Skill, type SkillScope } from '../../lib/v1/skills';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { SKILL_TONE, categoryText, originText, runsText } from './labels';
import { ShareSkillDialog } from './ShareSkillDialog';

/*
 * "P03 · Kỹ năng · Thư viện" (2293:17995, UC-03-01, UC-03-07): every skill the viewer can use,
 * filtered by where it comes from. The name opens "Chạy kỹ năng" (skill-authoring); the row
 * menu edits it, opens its versions or shares a certified one.
 * "Tạo từ phiên" starts from a notebook ("Biến thành kỹ năng" lives there), so it opens the
 * session list; "Kỹ năng mới" creates an empty draft and opens it in the editor.
 */
type Filter = 'all' | SkillScope;

const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: 'Tất cả' },
  { value: 'data_space', label: 'Của Data Space' },
  { value: 'organization', label: 'Toàn tổ chức' },
];

const NARROW_HIDDEN = 'max-[1279px]:hidden';

export default function SkillLibraryPage() {
  const { navigate } = useAppState();
  const toast = useToast();
  const skills = useV1(['listSkills'], () => listSkills());
  const [filter, setFilter] = useState<Filter>('all');
  const [sharing, setSharing] = useState<Skill | null>(null);
  const items = skills.data?.items ?? [];
  // Owners are named from the admin directory, or the viewer's own name: with neither, the
  // column could never fill and is left out.
  const owners = items.some((s) => s.owner.name);
  const nameOf = (id: string) => items.find((s) => s.id === id)?.name ?? 'kỹ năng khác';
  const count = (f: Filter) => items.filter((s) => f === 'all' || s.scope === f).length;
  const view = useTableView(items, {
    search: (s) =>
      `${s.name} ${s.description} ${categoryText(s.category)} ${originText(s.origin)} ${s.scope_label} ${s.status_text} ${s.owner.name} v${s.version}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (s) => s.status_text }],
    predicate: (s) => filter === 'all' || s.scope === filter,
    sorts: [
      { id: 'name', value: (s) => s.name },
      { id: 'version', value: (s) => s.version },
      { id: 'category', value: (s) => categoryText(s.category) },
      { id: 'origin', value: (s) => originText(s.origin) },
      { id: 'scope', value: (s) => s.scope_label },
      { id: 'status', value: (s) => s.status_text },
      { id: 'runs', value: (s) => s.runs_30d },
      { id: 'owner', value: (s) => s.owner.name },
      { id: 'updated', value: (s) => s.updated_at },
    ],
    pageSize: 50,
  });

  const create = useV1Mutation(() => createSkill({ name: 'Kỹ năng chưa đặt tên' }), {
    onSuccess: (skill) => navigate('agents', 'SKILL_EDITOR', skill.id),
    onError: (e) => toast({ tone: 'error', message: `Không tạo được: ${e.message}` }),
  });

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Agents', 'Kỹ năng']}
        title="Thư viện kỹ năng"
        description="Kỹ năng là cách làm phân tích có tham số, dùng lại được bởi người và agent · chỉ gọi chỉ số qua lớp ngữ cảnh nên không phụ thuộc cấu trúc bảng"
        actions={
          <>
            <LinkButton area="analyst" page="SESSIONS">
              Tạo từ phiên
            </LinkButton>
            <Button kind="primary" loading={create.pending} onClick={() => create.run()}>
              Kỹ năng mới
            </Button>
          </>
        }
      />
      <AsyncRegion
        state={skills}
        what="thư viện kỹ năng"
        skeletonRows={5}
        isEmpty={(page) => page.items.length === 0}
        empty={
          <div className="px-da-3xl pt-da-xl">
            <EmptyState
              icon="layers"
              title="Chưa có kỹ năng nào"
              description="Biến một phiên phân tích thành kỹ năng để người và agent dùng lại."
            />
          </div>
        }
      >
        {() => (
          <ManagePage
            view={view}
            noun="kỹ năng"
            searchPlaceholder="Tìm kỹ năng…"
            rowKey={(s) => s.id}
            rowLabel={(s) => s.name}
            toolbar={
              <Segmented<Filter>
                variant="chips"
                label="Nguồn kỹ năng"
                items={FILTERS.map((f) => ({
                  value: f.value,
                  label: `${f.label} ${count(f.value)}`,
                }))}
                value={filter}
                onChange={setFilter}
              />
            }
            columns={[
              {
                id: 'name',
                header: 'Kỹ năng',
                cell: (s) => (
                  <div className="flex min-w-0 flex-col items-start gap-da-xs">
                    <Button
                      wrap
                      kind="ghost"
                      size="sm"
                      type="button"
                      onClick={() => navigate('agents', 'SKILL_RUN', s.id)}
                      className="h-auto text-left text-foreground da-body-strong hover:underline"
                    >
                      {s.name}
                    </Button>
                    <span className="text-muted-foreground da-caption">{s.description}</span>
                  </div>
                ),
              },
              {
                id: 'version',
                header: 'Phiên bản',
                cell: (s) => <span className="da-mono">v{s.version}</span>,
              },
              {
                id: 'category',
                header: 'Nhóm',
                cell: (s) => categoryText(s.category),
                className: NARROW_HIDDEN,
                headerClassName: NARROW_HIDDEN,
              },
              {
                id: 'origin',
                header: 'Nguồn gốc',
                cell: (s) => originText(s.origin),
                className: NARROW_HIDDEN,
                headerClassName: NARROW_HIDDEN,
              },
              { id: 'scope', header: 'Phạm vi', cell: (s) => s.scope_label },
              {
                id: 'status',
                header: 'Trạng thái',
                cell: (s) => (
                  <div className="flex flex-col items-start gap-da-xs">
                    <StatusChip tone={SKILL_TONE[s.status]}>{s.status_text}</StatusChip>
                    {s.replaced_by_skill_id && (
                      <span className="text-muted-foreground da-caption">
                        Thay bằng {nameOf(s.replaced_by_skill_id)}
                      </span>
                    )}
                    {s.has_testing_version && s.status !== 'testing' && (
                      <span className="text-muted-foreground da-caption">Có bản đang thử</span>
                    )}
                    {!s.runnable && (
                      <span className="text-warning da-caption">
                        Không chạy được{s.not_runnable_reason ? `: ${s.not_runnable_reason}` : ''}
                      </span>
                    )}
                  </div>
                ),
              },
              {
                id: 'runs',
                header: '30 ngày',
                cell: (s) => (
                  <span className="text-muted-foreground da-mono">{runsText(s.runs_30d)}</span>
                ),
              },
              ...(owners
                ? [
                    {
                      id: 'owner',
                      header: 'Chủ sở hữu',
                      cell: (s: Skill) => (
                        <span className="text-muted-foreground">
                          {s.owner.name || 'Người khác'}
                        </span>
                      ),
                      className: NARROW_HIDDEN,
                      headerClassName: NARROW_HIDDEN,
                    },
                  ]
                : []),
              {
                id: 'updated',
                header: 'Cập nhật',
                cell: (s) => (
                  <span className="text-muted-foreground da-caption">
                    {formatDate(s.updated_at)}
                  </span>
                ),
                className: NARROW_HIDDEN,
                headerClassName: NARROW_HIDDEN,
              },
            ]}
            rowActions={(s) => [
              {
                label: 'Chạy',
                icon: 'play',
                onSelect: () => navigate('agents', 'SKILL_RUN', s.id),
              },
              {
                label: 'Sửa',
                icon: 'edit',
                onSelect: () => navigate('agents', 'SKILL_EDITOR', s.id),
              },
              {
                label: 'Phiên bản',
                icon: 'layers',
                onSelect: () => navigate('agents', 'SKILL_VERSIONS', s.id),
              },
              ...(s.status === 'certified'
                ? [{ label: 'Chia sẻ', icon: 'users' as const, onSelect: () => setSharing(s) }]
                : []),
            ]}
          />
        )}
      </AsyncRegion>
      <ShareSkillDialog skill={sharing} onClose={() => setSharing(null)} />
    </div>
  );
}
