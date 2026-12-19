import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Menu } from '../../design-system/Menu';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { createSkill, listSkills, type Skill, type SkillScope } from '../../lib/v1/skills';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { formatDate } from '../../lib/formatVN';
import { SKILL_TONE, categoryText, originText, runsText } from './labels';
import { ShareSkillDialog } from './ShareSkillDialog';
import { Segmented } from '../../design-system/Segmented';
import { LinkButton } from '../../components/shell/AppLink';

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
    <div className="flex flex-col">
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
      <div className="flex flex-col gap-da-lg px-da-3xl pt-da-xl">
        <TableToolbar view={view} placeholder="Tìm kỹ năng…" searchLabel="Tìm kỹ năng">
          <Segmented<Filter>
            variant="chips"
            label="Nguồn kỹ năng"
            items={FILTERS.map((f) => ({
              value: f.value,
              label: skills.data ? `${f.label} ${count(f.value)}` : f.label,
            }))}
            value={filter}
            onChange={setFilter}
          />
        </TableToolbar>
        <AsyncRegion
          state={skills}
          what="thư viện kỹ năng"
          skeletonRows={5}
          isEmpty={(page) => page.items.length === 0}
          empty={
            <EmptyState
              icon="layers"
              title="Chưa có kỹ năng nào"
              description="Biến một phiên phân tích thành kỹ năng để người và agent dùng lại."
            />
          }
        >
          {() => (
            <table className="w-full table-fixed border-collapse">
              <thead>
                <tr className="border-b border-border text-left text-muted-foreground da-caption">
                  <SortableTh view={view} column="name" className="py-da-md pl-da-lg font-normal">
                    Kỹ năng
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="version"
                    className="w-[102px] py-da-md pl-da-lg font-normal"
                  >
                    Phiên bản
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="category"
                    className="w-[102px] py-da-md pl-da-lg font-normal max-[1279px]:hidden"
                  >
                    Nhóm
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="origin"
                    className="w-[112px] py-da-md pl-da-lg font-normal max-[1279px]:hidden"
                  >
                    Nguồn gốc
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="scope"
                    className="w-[132px] py-da-md pl-da-lg font-normal"
                  >
                    Phạm vi
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="status"
                    className="w-[222px] py-da-md pl-da-lg font-normal"
                  >
                    Trạng thái
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="runs"
                    className="w-[102px] py-da-md pl-da-lg font-normal"
                  >
                    30 ngày
                  </SortableTh>
                  {owners && (
                    <SortableTh
                      view={view}
                      column="owner"
                      className="w-[132px] py-da-md pl-da-lg font-normal max-[1279px]:hidden"
                    >
                      Chủ sở hữu
                    </SortableTh>
                  )}
                  <SortableTh
                    view={view}
                    column="updated"
                    className="w-[102px] py-da-md pl-da-lg font-normal max-[1279px]:hidden"
                  >
                    Cập nhật
                  </SortableTh>
                  <SortableTh view={view} className="w-[40px] py-da-md pl-da-lg pr-da-lg">
                    <span className="sr-only">Thao tác</span>
                  </SortableTh>
                </tr>
              </thead>
              <tbody>
                {view.rows.map((skill) => (
                  <SkillRow
                    key={skill.id}
                    skill={skill}
                    owners={owners}
                    replacedBy={skill.replaced_by_skill_id && nameOf(skill.replaced_by_skill_id)}
                    onRun={() => navigate('agents', 'SKILL_RUN', skill.id)}
                    onEdit={() => navigate('agents', 'SKILL_EDITOR', skill.id)}
                    onVersions={() => navigate('agents', 'SKILL_VERSIONS', skill.id)}
                    onShare={() => setSharing(skill)}
                  />
                ))}
              </tbody>
            </table>
          )}
        </AsyncRegion>
        <TablePager view={view} />
      </div>
      <ShareSkillDialog skill={sharing} onClose={() => setSharing(null)} />
    </div>
  );
}

function SkillRow({
  skill,
  owners,
  replacedBy,
  onRun,
  onEdit,
  onVersions,
  onShare,
}: {
  skill: Skill;
  owners: boolean;
  replacedBy: string | null;
  onRun: () => void;
  onEdit: () => void;
  onVersions: () => void;
  onShare: () => void;
}) {
  return (
    <tr className="border-b border-border align-middle">
      <td className="py-[9px] pl-da-lg">
        <div className="flex min-w-0 flex-col items-start gap-[2px]">
          <Button
            kind="ghost"
            size="sm"
            type="button"
            onClick={onRun}
            className="h-auto text-left text-foreground da-body-strong hover:underline"
          >
            {skill.name}
          </Button>
          <span className="text-muted-foreground da-caption">{skill.description}</span>
        </div>
      </td>
      <td className="py-[9px] pl-da-lg text-foreground da-mono">v{skill.version}</td>
      <td className="py-[9px] pl-da-lg text-foreground da-body-small max-[1279px]:hidden">
        {categoryText(skill.category)}
      </td>
      <td className="py-[9px] pl-da-lg text-foreground da-body-small max-[1279px]:hidden">
        {originText(skill.origin)}
      </td>
      <td className="py-[9px] pl-da-lg text-foreground da-body-small">{skill.scope_label}</td>
      <td className="py-[9px] pl-da-lg">
        <div className="flex flex-col items-start gap-[2px]">
          <StatusChip tone={SKILL_TONE[skill.status]}>{skill.status_text}</StatusChip>
          {replacedBy && (
            <span className="text-muted-foreground da-caption">Thay bằng {replacedBy}</span>
          )}
          {skill.has_testing_version && skill.status !== 'testing' && (
            <span className="text-muted-foreground da-caption">Có bản đang thử</span>
          )}
          {!skill.runnable && (
            <span className="text-warning da-caption">
              Không chạy được{skill.not_runnable_reason ? `: ${skill.not_runnable_reason}` : ''}
            </span>
          )}
        </div>
      </td>
      <td className="py-[9px] pl-da-lg text-muted-foreground da-mono">
        {runsText(skill.runs_30d)}
      </td>
      {owners && (
        <td className="py-[9px] pl-da-lg text-muted-foreground da-body-small max-[1279px]:hidden">
          {skill.owner.name || 'Người khác'}
        </td>
      )}
      <td className="py-[9px] pl-da-lg text-muted-foreground da-caption max-[1279px]:hidden">
        {formatDate(skill.updated_at)}
      </td>
      <td className="py-[9px] pl-da-lg pr-da-lg text-right">
        <Menu
          label={`Thao tác với ${skill.name}`}
          items={[
            { label: 'Chạy', icon: 'play', onSelect: onRun },
            { label: 'Sửa', icon: 'edit', onSelect: onEdit },
            { label: 'Phiên bản', icon: 'layers', onSelect: onVersions },
            ...(skill.status === 'certified'
              ? [{ label: 'Chia sẻ', icon: 'users' as const, onSelect: onShare }]
              : []),
          ]}
        />
      </td>
    </tr>
  );
}
