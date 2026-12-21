import { useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { DetailPanel } from '../../design-system/DetailPanel';
import { ManagePage } from '../../design-system/ManagePage';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { listToolUsage, type Tool } from '../../lib/v1/skills';
import type { AgentTool, Autonomy } from '../../lib/v1/agentBuilder';
import { useV1 } from '../../lib/v1/useV1';
import { levelOf, providerText } from './labels';

/**
 * The `AgentTool` a tool becomes when first picked: its level maps to the config's naming and
 * BR-70 sets the checkpoint — external sends always need one, a derived write needs one unless the
 * agent may act then report. The server (create_config) is the real gate.
 */
export function toAgentTool(tool: Tool, autonomy: Autonomy): AgentTool {
  const permission_level =
    tool.level === 'external'
      ? 'send_external'
      : tool.level === 'write_derived'
        ? 'write_derived'
        : 'read';
  const requires_checkpoint =
    tool.level === 'external'
      ? true
      : tool.level === 'write_derived'
        ? autonomy !== 'act_then_report'
        : false;
  return { tool: tool.name, permission_level, requires_checkpoint };
}

/*
 * The shared tool catalogue (UC-13-02): the register grouped by source — a "Nguồn" facet with
 * "Tích hợp sẵn" today; outbound MCP tools arrive as their own source with wire-into-agent Part A —
 * and narrowed by permission level. Two modes share the one layout: `browse` (the "Kỹ năng & công
 * cụ" page, with the detail panel) and `pick` (the agent-builder's "Thêm công cụ" dialog, a toggle
 * per row writing an AgentTool list). Pick hides a tool an agent's kind may not be given and the
 * system-level tools an agent cannot hold.
 */
export function ToolLibrary(
  props:
    | { mode?: 'browse'; tools: Tool[] }
    | {
        mode: 'pick';
        tools: Tool[];
        value: AgentTool[];
        onChange: (next: AgentTool[]) => void;
        agentKind: string;
        autonomy: Autonomy;
      },
) {
  const [openName, setOpenName] = useState<string | null>(null);
  const pick = props.mode === 'pick' ? props : null;
  const shown = pick
    ? props.tools.filter(
        (t) =>
          t.level !== 'system' &&
          (t.restricted_agent_kinds.length === 0 ||
            t.restricted_agent_kinds.includes(pick.agentKind)),
      )
    : props.tools;
  const open = shown.find((t) => t.name === openName);
  const view = useTableView(shown, {
    search: (t) => `${t.name} ${t.description} ${t.executed_by} ${levelOf(t.level).short}`,
    filters: [
      { id: 'provider', label: 'Nguồn', value: (t) => t.provider, text: providerText },
      { id: 'level', label: 'Mức quyền', value: (t) => levelOf(t.level).short },
    ],
    sorts: [
      { id: 'name', value: (t) => t.name },
      { id: 'level', value: (t) => levelOf(t.level).short },
      { id: 'desc', value: (t) => t.description },
      { id: 'by', value: (t) => t.executed_by },
    ],
    pageSize: 50,
  });
  const toggle = (tool: Tool) => {
    if (!pick) return;
    const has = pick.value.some((a) => a.tool === tool.name);
    pick.onChange(
      has
        ? pick.value.filter((a) => a.tool !== tool.name)
        : [...pick.value, toAgentTool(tool, pick.autonomy)],
    );
  };
  return (
    <ManagePage
      view={view}
      noun="công cụ"
      searchPlaceholder="Tìm công cụ…"
      rowKey={(t) => t.name}
      rowLabel={(t) => t.name}
      onOpen={pick ? undefined : (t) => setOpenName(t.name)}
      openKey={pick ? null : openName}
      columns={[
        ...(pick
          ? [
              {
                id: 'pick',
                header: '',
                cell: (t: Tool) => {
                  const has = pick.value.some((a) => a.tool === t.name);
                  return (
                    <Button
                      size="sm"
                      kind={has ? 'secondary' : 'primary'}
                      onClick={() => toggle(t)}
                    >
                      {has ? 'Bỏ' : 'Gắn'}
                    </Button>
                  );
                },
              },
            ]
          : []),
        {
          id: 'name',
          header: 'Công cụ',
          cell: (t: Tool) => <span className="da-mono">{t.name}</span>,
        },
        {
          id: 'level',
          header: 'Mức quyền',
          cell: (t: Tool) => (
            <StatusChip tone={levelOf(t.level).tone}>{levelOf(t.level).short}</StatusChip>
          ),
        },
        { id: 'desc', header: 'Mô tả', cell: (t: Tool) => t.description },
        ...(pick
          ? []
          : [
              {
                id: 'by',
                header: 'Thực thi bởi',
                cell: (t: Tool) => <span className="da-mono">{t.executed_by}</span>,
              },
            ]),
      ]}
      detail={
        open && (
          <DetailPanel
            label={`Chi tiết ${open.name}`}
            title={<span className="da-mono">{open.name}</span>}
            onClose={() => setOpenName(null)}
          >
            <ToolDetail tool={open} />
          </DetailPanel>
        )
      }
    />
  );
}

/* The agents' configs are read when a panel opens, not with the tab. */
function ToolDetail({ tool }: { tool: Tool }) {
  const usage = useV1(['listToolUsage'], listToolUsage);
  return (
    <div className="flex flex-col gap-da-lg da-body-small">
      <p>{tool.description}</p>
      <dl className="flex flex-col gap-da-xs">
        <dt className="text-muted-foreground da-caption">Nguồn</dt>
        <dd>{providerText(tool.provider)}</dd>
        <dt className="text-muted-foreground da-caption">Checkpoint mặc định</dt>
        <dd className="da-mono">{tool.default_checkpoint ?? 'Chạy không cần checkpoint'}</dd>
      </dl>
      <section className="flex flex-col gap-da-sm">
        <h3 className="text-muted-foreground da-caption">Agent đang dùng</h3>
        <AsyncRegion
          state={usage}
          what="danh sách agent dùng công cụ"
          skeletonRows={2}
          isEmpty={(map) => !map.has(tool.name)}
          empty={<p className="text-muted-foreground">Chưa agent nào được gán công cụ này.</p>}
        >
          {(map) => (
            <ul className="flex flex-col divide-y divide-border">
              {map.get(tool.name)?.map((use) => (
                <li key={use.agent_id} className="flex flex-col gap-da-xs py-da-sm">
                  <span className="text-foreground da-body-strong">{use.agent_name}</span>
                  <span className="text-muted-foreground">
                    {levelOf(use.permission_level).short} ·{' '}
                    {use.requires_checkpoint ? 'cần checkpoint' : 'không cần checkpoint'} ·{' '}
                    {use.allowed_target_count
                      ? `${use.allowed_target_count} đích được phép`
                      : 'không giới hạn đích'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </AsyncRegion>
      </section>
    </div>
  );
}
