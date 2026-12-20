import { formatMoneyShort, formatNumber } from '../../lib/formatVN';
import type { EvalCriterion, EvalUnit, Rollout } from '../../lib/v1/agentOps';
import type { RunStatus } from '../../lib/v1/types';

type Tone = 'success' | 'warning' | 'error' | 'info' | 'primary' | 'neutral' | 'idle';

/** "97,5%", "100%", "2 câu", "8.400 đ", "6 phút" as in the eval table of 2311:20138; null "—". */
export function formatMeasure(value: number | null, unit: EvalUnit): string {
  if (value === null) return '—';
  if (unit === 'count') return `${formatNumber(value, { maxFractionDigits: 0 })} câu`;
  if (unit === 'vnd') return formatMoneyShort(value);
  if (unit === 'minutes') return `${formatNumber(value, { maxFractionDigits: 0 })} phút`;
  // Rates under 100 keep one decimal so "95,0%" and "97,5%" line up in the column.
  const digits = value < 100 ? 1 : 0;
  return `${formatNumber(value, { minFractionDigits: digits, maxFractionDigits: digits })}%`;
}

const OP = { gte: '≥ ', lte: '≤ ', eq: '' } as const;

/** "≥ 95%", "100%", "≤ 15.000 đ"; "—" for a measure the gate does not judge. */
export function formatThreshold({ threshold, unit }: EvalCriterion): string {
  if (!threshold) return '—';
  const value =
    unit === 'percent'
      ? `${formatNumber(threshold.value, { maxFractionDigits: 1 })}%`
      : formatMeasure(threshold.value, unit);
  return `${OP[threshold.op]}${value}`;
}

export function passes({ candidate, threshold }: EvalCriterion): boolean {
  if (!threshold) return true;
  if (threshold.op === 'gte') return candidate >= threshold.value;
  if (threshold.op === 'lte') return candidate <= threshold.value;
  return candidate === threshold.value;
}

/** The quality gate the widen dialog quotes, over the criteria with a threshold: "đã đạt 1/1". */
export function gateOf(rollout: Rollout) {
  const criteria = (rollout.eval_set?.criteria ?? []).filter((c) => c.threshold !== null);
  const passed = criteria.filter(passes).length;
  return { passed, total: criteria.length, open: passed === criteria.length };
}

export function rolloutStatus(r: Rollout): { tone: Tone; label: string } {
  switch (r.status) {
    case 'pending_approval':
      return { tone: 'warning', label: 'Chờ duyệt triển khai' };
    case 'completed':
      return { tone: 'success', label: `Đã triển khai ${r.candidate_share_pct}%` };
    case 'rolled_back':
      return {
        tone: 'neutral',
        label: r.baseline_version === null ? 'Đã lùi lại' : `Đã lùi về v${r.baseline_version}`,
      };
    case 'cancelled':
      return { tone: 'neutral', label: 'Đã huỷ triển khai' };
    default:
      return { tone: 'info', label: `Triển khai ${r.candidate_share_pct}%` };
  }
}

/** Status of one agent's run in the team, in the words of 2311:20297. */
export function taskStatus(status: RunStatus): { tone: Tone; label: string } {
  switch (status) {
    case 'queued':
    case 'planning':
      return { tone: 'idle', label: 'Chờ bắt đầu' };
    case 'running':
      return { tone: 'success', label: 'Đang chạy' };
    case 'waiting_human':
      return { tone: 'warning', label: 'Chờ bạn' };
    case 'paused':
      return { tone: 'neutral', label: 'Tạm dừng' };
    case 'succeeded':
      return { tone: 'success', label: 'Xong' };
    case 'failed':
      return { tone: 'error', label: 'Lỗi' };
    case 'cancelled':
      return { tone: 'neutral', label: 'Đã huỷ' };
  }
}

/** One recorded event of a run (routes.py `_run_events`) as a sentence; never blank. */
export function describeRunEvent(event: string, data: string): string {
  let d: Record<string, unknown>;
  try {
    d = JSON.parse(data) as Record<string, unknown>;
  } catch {
    return data || event;
  }
  const text = (v: unknown) => (typeof v === 'string' && v ? v : null);
  switch (event) {
    case 'step_started':
    case 'step_finished':
    case 'checkpoint':
      return [text(d.name), text(d.summary) ?? text(d.status)].filter(Boolean).join(' · ') || event;
    case 'narrative': {
      const entry = (d.entry ?? {}) as Record<string, unknown>;
      if (entry.event === 'plan.edited')
        return `Kế hoạch được sửa thành phiên bản ${String(entry.plan_version ?? '')}`.trim();
      return text(entry.text) ?? text(entry.event) ?? event;
    }
    case 'cost':
      return `Chi phí ${formatMoneyShort(Number(d.cost))} · ${formatNumber(Number(d.tokens ?? 0))} token`;
    case 'done':
      return text(d.status) ? taskStatus(d.status as RunStatus).label : event;
    default:
      return text(d.summary) ?? text(d.status) ?? event;
  }
}

/** Ms until the events are read again: while the run is going and the stream has not said `done`. */
export function eventsPollMs(live: boolean, recorded: { event: string }[] | undefined) {
  return live && !recorded?.some((e) => e.event === 'done') ? 5000 : false;
}
