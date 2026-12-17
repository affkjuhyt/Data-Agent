import type { KnowledgeKind, KnowledgePageStatus } from '../../lib/v1/knowledge';

export const KIND_LABEL: Record<KnowledgeKind, string> = {
  metric: 'Chỉ số',
  entity: 'Thực thể',
  source: 'Nguồn',
  topic: 'Chủ đề',
};

/** A tone only where the state asks the reader to act or doubt the page; the rest is plain text. */
export const PAGE_STATUS: Record<
  KnowledgePageStatus,
  { label: string; tone?: 'warning' | 'neutral' }
> = {
  certified: { label: 'Đã chứng nhận' },
  approved: { label: 'Đã duyệt' },
  pending_review: { label: 'Chờ duyệt' },
  draft: { label: 'Nháp' },
  decertified: { label: 'Tạm mất chứng nhận', tone: 'warning' },
  needs_review: { label: 'Cần xem lại', tone: 'warning' },
  retired: { label: 'Đã ngừng', tone: 'neutral' },
};
