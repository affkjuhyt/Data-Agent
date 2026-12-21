import { useEffect, useMemo, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Field } from '../../design-system/Field';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { Tooltip } from '../../design-system/Tooltip';
import { cn } from '../../lib/utils';
import {
  activateAgent,
  applyCorrections,
  createAgent,
  EDITABLE_FIELDS,
  draftAgent,
  saveConfig,
  type AgentDetail,
  type AgentDraft,
  type DraftField,
  type DraftLine,
} from '../../lib/v1/agentBuilder';
import { patchAgent } from '../../lib/v1/agentControl';
import { getAgentTemplate, listAgentTemplates } from '../../lib/v1/agentTemplates';
import type { components } from '../../lib/v1/schema';
import { V1Error } from '../../lib/v1/client';
import { useV1 } from '../../lib/v1/useV1';
import { TestRunDrawer, useTestRun } from './TestRunDrawer';
import { AGENT_KINDS, KIND_LABEL, type AgentKind } from '../agents/agentKind';
import { LinkButton } from '../../components/shell/AppLink';
import { Table } from '../../design-system/Table';

type TemplateSummary = components['schemas']['TemplateSummary'];

/*
 * "P13 · Tạo agent từ mô tả" (2309:19992, UC-13-01/02): describe the job in words, or start
 * from a template, and the config agent proposes name, goal, trigger, data, skills, recipients,
 * permissions and when to ask (POST /v1/agents:draft-from-text). Each line is edited in place;
 * the lines POST /v1/agents takes (name, goal, checkpoints) are edited in place and created as
 * written; the others are read-only until the agent exists.
 *
 * "Chạy thử một lần" needs an agent to run, so it creates the agent as a draft first, then opens
 * the test-run drawer (2072:4944). A new agent stays at "đề xuất" until it passes its test suite.
 *
 * /agents/builder/<template id> ("Dùng mẫu này" of the Agent Hub) opens with that template picked:
 * its uuid goes to the draft and to POST /v1/agents as template_ref, and its kind is the agent's.
 */
/** The If-Match tag is read again after a 412 (client.ts), so one retry is enough. */
async function renameAgent(id: string, name: string) {
  try {
    await patchAgent(id, { name });
  } catch (e) {
    if (!(e instanceof V1Error && e.status === 412)) throw e;
    await patchAgent(id, { name });
  }
}

const DRAFT_DELAY_MS = 800;
const MIN_DESCRIPTION = 20;
const NEED_DESCRIPTION = 'Mô tả việc bạn muốn giao trước.';
// An agent belongs to one Data Space (R1-11): the one in the app sidebar, sent as X-Data-Space.
const NEED_SPACE = 'Chọn một Data Space ở đầu thanh bên: agent làm việc trong một Data Space.';

/*
 * "Biến phiên thành agent" (UC-03-03 → UC-13-01) hands the description over as
 * ?description=…&from_session=…; take it once and drop it from the URL so a reload starts clean.
 * from_session has no field in POST /v1/agents yet, so it is only dropped.
 */
function takeHandover(): string {
  const params = new URLSearchParams(window.location.search);
  const text = params.get('description');
  if (text === null) return '';
  params.delete('description');
  params.delete('from_session');
  const rest = params.toString();
  window.history.replaceState(null, '', `${window.location.pathname}${rest ? `?${rest}` : ''}`);
  return text;
}

export default function CreateAgentPage() {
  const { navigate, dataSpace, routeId } = useAppState();
  const toast = useToast();
  const templates = useV1(['listAgentTemplates'], () => listAgentTemplates());
  const linked = useV1(
    ['getAgentTemplate', routeId],
    routeId ? () => getAgentTemplate(routeId) : null,
  );
  const [description, setDescription] = useState(takeHandover);
  const [template, setTemplate] = useState<{ id: string; kind: AgentDraft['kind'] }>();
  const templateRef = template?.id;
  const [settled, setSettled] = useState(() => description.trim());
  const [corrections, setCorrections] = useState<Partial<Record<DraftField, string>>>({});
  // The agent's kind is fixed at create; default to what the draft or template proposes.
  const [kindOverride, setKindOverride] = useState<AgentKind>();

  // Re-draft once typing pauses, not on every keystroke (each draft is an LLM call).
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(description.trim()), DRAFT_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [description]);

  // A template drafts the config itself; its name alone is enough text to ask with.
  const ready = settled.length >= MIN_DESCRIPTION || (templateRef !== undefined && settled !== '');
  const drafted = useV1(
    ['draftAgent', settled, templateRef],
    ready ? () => draftAgent({ description: settled, template_ref: templateRef }) : null,
  );
  const corrected = useMemo(
    () =>
      drafted.data
        ? {
            ...applyCorrections(drafted.data, corrections),
            kind: kindOverride ?? template?.kind ?? drafted.data.kind,
          }
        : undefined,
    [drafted.data, corrections, template, kindOverride],
  );
  const draft = { ...drafted, data: corrected };

  // The agent made for a test run, and the proposal it was made from.
  const created = useRef<{ agent: AgentDetail; from: AgentDraft } | null>(null);
  const [busy, setBusy] = useState<'test' | 'create' | 'activate' | null>(null);
  const [error, setError] = useState<string>();
  const test = useTestRun();

  const ensureAgent = async (proposal: AgentDraft): Promise<AgentDetail> => {
    const known = created.current;
    if (known && known.from === proposal) return known.agent;
    if (known) {
      const config = await saveConfig(known.agent.id, {
        ...proposal.config,
        change_note: 'Sửa trước khi tạo',
      });
      const renamed = proposal.name !== known.agent.name;
      if (renamed) await renameAgent(known.agent.id, proposal.name);
      created.current = {
        agent: { ...known.agent, config, name: proposal.name },
        from: proposal,
      };
    } else {
      created.current = { agent: await createAgent(proposal, templateRef), from: proposal };
    }
    return created.current.agent;
  };

  const run = async (kind: 'test' | 'create') => {
    if (!draft.data) return;
    setBusy(kind);
    setError(undefined);
    try {
      const agent = await ensureAgent(draft.data);
      if (kind === 'test') {
        await test.start(agent.id, agent.config?.version ?? 1, agent.name);
      } else {
        toast({ tone: 'success', message: `Đã tạo ${agent.name}` });
        navigate('agents', 'AGENT', agent.id);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const activate = async () => {
    const agent = created.current?.agent;
    if (!agent || !test.run) return;
    setBusy('activate');
    try {
      await activateAgent(agent.id, test.run.config_version);
      toast({ tone: 'success', message: 'Đã gửi yêu cầu kích hoạt cho chủ sở hữu dữ liệu' });
      navigate('agents', 'AGENT', agent.id);
    } catch (e) {
      setError((e as Error).message);
      test.close();
    } finally {
      setBusy(null);
    }
  };

  const pickTemplate = (picked: Pick<TemplateSummary, 'id' | 'kind' | 'name' | 'description'>) => {
    const text = picked.description || picked.name;
    setTemplate({ id: picked.id, kind: picked.kind });
    setDescription(text);
    setSettled(text);
    setCorrections({});
    setKindOverride(undefined);
  };

  const linkedTemplate = linked.data;
  const takenLink = useRef<string>(undefined);
  useEffect(() => {
    if (!linkedTemplate || takenLink.current === linkedTemplate.id) return;
    takenLink.current = linkedTemplate.id;
    pickTemplate(linkedTemplate);
  });

  const correct = (field: DraftField, text: string) =>
    setCorrections((current) => ({ ...current, [field]: text }));

  const blocked = !draft.data || !dataSpace;
  const blockedWhy = dataSpace ? NEED_DESCRIPTION : NEED_SPACE;
  const actionError = error ?? test.error;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Agents', 'Tạo agent']}
        title="Tạo agent"
        description={
          dataSpace
            ? `Agent thuộc Data Space ${dataSpace.name} và chỉ đọc dữ liệu của Data Space này.`
            : NEED_SPACE
        }
        actions={
          <>
            <LinkButton area="agents" page="TEAM" kind="ghost">
              Huỷ
            </LinkButton>
            <Tooltip
              content={
                blocked ? blockedWhy : 'Chạy trên dữ liệu tuần trước, không gửi gì ra ngoài.'
              }
            >
              <Button
                disabled={blocked}
                loading={busy === 'test' || test.starting}
                onClick={() => run('test')}
              >
                Chạy thử một lần
              </Button>
            </Tooltip>
            <Tooltip
              content={
                blocked ? blockedWhy : 'Agent mới ở mức “đề xuất” cho tới khi qua bộ đánh giá.'
              }
            >
              <Button
                kind="primary"
                disabled={blocked}
                loading={busy === 'create'}
                onClick={() => run('create')}
              >
                Tạo agent
              </Button>
            </Tooltip>
          </>
        }
      />
      {actionError && !test.run && (
        <div className="px-da-3xl pt-da-lg">
          <Notice tone="error">Không thực hiện được: {actionError}</Notice>
        </div>
      )}
      <div className="flex min-h-0 flex-1 max-[1023px]:flex-col">
        <section className="flex w-[480px] shrink-0 flex-col gap-[14px] border-r border-border pl-da-3xl pr-da-2xl pt-[20px] max-[1023px]:w-full max-[1023px]:border-r-0 max-[1023px]:pb-da-xl">
          <label htmlFor="agent-description" className="text-foreground da-heading-3">
            Bạn muốn agent làm gì?
          </label>
          <Textarea
            id="agent-description"
            value={description}
            onChange={(event) => {
              setDescription(event.target.value);
              setCorrections({});
              setKindOverride(undefined);
            }}
            rows={5}
            placeholder="Ví dụ: mỗi sáng thứ Hai, xem doanh thu theo khu vực và gửi tóm tắt cho tôi qua Teams."
            className="w-full"
          />
          <p className="text-muted-foreground da-caption">Hoặc bắt đầu từ mẫu</p>
          <AsyncRegion state={templates} what="mẫu agent" skeletonRows={3}>
            {(list) => (
              <ul className="flex flex-col gap-[14px]">
                {list.items.map((item) => (
                  <li key={item.id}>
                    <Button
                      wrap
                      kind="ghost"
                      size="sm"
                      type="button"
                      onClick={() => pickTemplate(item)}
                      aria-pressed={templateRef === item.id}
                      className={cn(
                        'flex w-full items-center gap-da-md rounded-sm border px-da-lg py-da-md text-left hover:bg-subtle',
                        templateRef === item.id
                          ? 'border-border-strong bg-subtle'
                          : 'border-border',
                      )}
                    >
                      <span className="min-w-0 flex-1 text-foreground da-body-small">
                        {item.name}
                      </span>
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </AsyncRegion>
        </section>

        <section className="flex min-w-0 flex-1 flex-col bg-background px-da-3xl pb-da-2xl pt-da-md">
          <h2 className="pb-da-xs pt-da-lg text-muted-foreground da-caption">
            Agent hiểu như sau · sửa trực tiếp nếu chưa đúng
          </h2>
          {draft.data && (
            <div className="max-w-[280px] pb-da-sm">
              <Field label="Loại agent" hint="Cố định sau khi tạo.">
                <Select<AgentKind>
                  label="Loại agent"
                  options={AGENT_KINDS.map((k) => ({ value: k, label: KIND_LABEL[k] }))}
                  value={draft.data.kind}
                  onChange={setKindOverride}
                />
              </Field>
            </div>
          )}
          {ready ? (
            <AsyncRegion state={draft} what="đề xuất cấu hình" skeletonRows={8}>
              {(proposal) => <Proposal proposal={proposal} onCorrect={correct} />}
            </AsyncRegion>
          ) : (
            <p className="py-da-md text-muted-foreground da-body-small">
              Mô tả việc bạn muốn giao bằng lời; agent cấu hình sẽ đề xuất mục tiêu, dữ liệu, kỹ
              năng, trigger và mức tự chủ ở đây.
            </p>
          )}
        </section>
      </div>

      {test.run && (
        <TestRunDrawer
          run={test.run}
          error={actionError}
          activating={busy === 'activate'}
          onActivate={activate}
          onEdit={test.close}
          onClose={test.close}
        />
      )}
    </div>
  );
}

function Proposal({
  proposal,
  onCorrect,
}: {
  proposal: AgentDraft;
  onCorrect: (field: DraftField, text: string) => void;
}) {
  const view = useTableView(proposal.lines, {
    search: (line) => `${line.label} ${line.text}`,
    filters: [{ id: 'part', label: 'Phần', value: (line) => line.label }],
    sorts: [
      { id: 'part', value: (line) => line.label },
      { id: 'text', value: (line) => line.text },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm phần…" searchLabel="Tìm phần đề xuất" />
      <Table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh
              view={view}
              column="part"
              className="w-[150px] px-da-lg py-da-md font-normal"
            >
              Phần
            </SortableTh>
            <SortableTh view={view} column="text" className="px-da-lg py-da-md font-normal">
              Đề xuất
            </SortableTh>
            <SortableTh view={view} className="w-[90px] px-da-lg py-da-md">
              <span className="sr-only">Lưu ý</span>
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((line) => (
            <ProposalRow
              key={line.field}
              line={line}
              onCorrect={
                EDITABLE_FIELDS.includes(line.field)
                  ? (text) => onCorrect(line.field, text)
                  : undefined
              }
            />
          ))}
        </tbody>
      </Table>
      <TablePager view={view} />
      <div className="flex flex-col gap-da-sm pt-[14px]">
        {proposal.warning && <p className="text-warning da-body-small">{proposal.warning}</p>}
        <p className="text-muted-foreground da-caption">
          Agent mới luôn ở mức tự chủ “đề xuất” cho tới khi qua bộ đánh giá.
        </p>
      </div>
    </>
  );
}

function ProposalRow({
  line,
  onCorrect,
}: {
  line: DraftLine;
  /** Undefined for a line POST /v1/agents does not take: shown read-only. */
  onCorrect?: (text: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(line.text);

  const commit = () => {
    setEditing(false);
    if (onCorrect && value.trim() && value.trim() !== line.text) onCorrect(value.trim());
    else setValue(line.text);
  };

  return (
    <tr className="border-b border-border align-middle">
      <td className="px-da-lg py-[9px] text-muted-foreground da-body-small">{line.label}</td>
      <td className="px-da-lg py-[5px]">
        {!onCorrect ? (
          <span className="block px-da-sm py-[3px] text-foreground da-body-small">{line.text}</span>
        ) : editing ? (
          <input
            autoFocus
            aria-label={line.label}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            onBlur={commit}
            onKeyDown={(event) => {
              if (event.key === 'Enter') commit();
              if (event.key === 'Escape') {
                setValue(line.text);
                setEditing(false);
              }
            }}
            className="w-full rounded-sm border border-ring bg-card px-da-sm py-[3px] text-foreground outline-none da-body-small"
          />
        ) : (
          <Button
            wrap
            kind="ghost"
            size="sm"
            type="button"
            onClick={() => {
              setValue(line.text);
              setEditing(true);
            }}
            aria-label={`Sửa ${line.label}: ${line.text}`}
            className="w-full rounded-sm px-da-sm py-[3px] text-left text-foreground da-body-small hover:bg-subtle"
          >
            {line.text}
          </Button>
        )}
      </td>
      <td className="px-da-lg py-[9px] text-warning da-caption">
        {line.flag}
        {!onCorrect && <span className="block text-muted-foreground">Sửa sau khi tạo</span>}
      </td>
    </tr>
  );
}
