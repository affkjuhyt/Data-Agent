import { Notice } from '../../design-system/Notice';
import { formatDateTime } from '../../lib/formatVN';
import { personNames } from '../../lib/v1/me';
import type { HitlRequest } from '../../lib/v1/types';
import { useV1 } from '../../lib/v1/useV1';

/** What settled a request or proposal: the decision, who took it and when. */
export function Outcome({
  word,
  detail,
  byId,
  byRule = false,
  at,
}: {
  word: string;
  detail?: string | null;
  byId?: string | null;
  byRule?: boolean;
  at?: string | null;
}) {
  const names = useV1(['personNames', byId], byId ? () => personNames([byId]) : null);
  const by = byRule ? 'một quy tắc' : byId && names.data?.get(byId);
  return (
    <Notice tone="info">
      {[`Kết quả: ${word}`, detail, by && `bởi ${by}`, at && formatDateTime(at)]
        .filter(Boolean)
        .join(' · ')}
    </Notice>
  );
}

const HITL_WORD: Record<string, string> = {
  answered: 'Đã trả lời',
  approved: 'Đã duyệt',
  rejected: 'Đã từ chối',
  changes_requested: 'Đã yêu cầu sửa',
  expired: 'Đã hết hạn',
  cancelled: 'Đã huỷ',
};

export function HitlOutcome({ request }: { request: HitlRequest }) {
  const response = (request.response ?? {}) as { option?: unknown; by_rule?: unknown };
  const option = request.options.find((o) => o.id === response.option)?.label;
  return (
    <Outcome
      word={HITL_WORD[request.status] ?? 'Đã xử lý'}
      detail={option}
      byId={request.resolved_by}
      byRule={!request.resolved_by && Boolean(response.by_rule)}
      at={request.resolved_at}
    />
  );
}

export const PROPOSAL_WORD: Record<string, string> = {
  accepted: 'Đã chấp nhận',
  applied: 'Đã chấp nhận và áp dụng',
  apply_failed: 'Đã chấp nhận, áp dụng lỗi',
  rejected: 'Đã từ chối',
  open: 'Đã yêu cầu sửa',
  expired: 'Đã hết hạn',
  withdrawn: 'Đã rút lại',
};
