import type { KnowledgeKind, KnowledgePageSummary } from '../../lib/v1/knowledge';

export const KIND_LABEL: Record<KnowledgeKind, string> = {
  metric: 'Chỉ số',
  entity: 'Thực thể',
  source: 'Nguồn',
  topic: 'Chủ đề',
};

const STATUS_LABEL: Record<KnowledgePageSummary['status'], string> = {
  draft: 'Nháp',
  active: 'Đang dùng',
  stale: 'Cũ, cần cập nhật',
  retired: 'Đã ngừng',
};

/** A tone only where the state asks the reader to doubt or act; the rest is plain text. */
export function pageState(page: Pick<KnowledgePageSummary, 'status' | 'certification_suspended'>): {
  label: string;
  tone?: 'warning' | 'neutral';
} {
  if (page.status === 'active' && page.certification_suspended)
    return { label: 'Tạm mất chứng nhận', tone: 'warning' };
  if (page.status === 'stale') return { label: STATUS_LABEL.stale, tone: 'warning' };
  if (page.status === 'retired') return { label: STATUS_LABEL.retired, tone: 'neutral' };
  return { label: STATUS_LABEL[page.status] ?? page.status };
}
