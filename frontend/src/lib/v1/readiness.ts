/*
 * "Độ sẵn sàng cho AI" of a Data Space (AN-07): the agent answers only as well as the ground it
 * stands on — tables described, metrics certified, the business written down, questions verified —
 * so the space says how much of that ground exists and what to do next.
 */

export interface Readiness {
  tables: { enabled: number; described: number };
  metrics: { certified: number; draft: number };
  notes: number;
  examples: { verified: number; waiting: number };
  /** Data-dictionary drafts of the model waiting in the inbox. */
  dictionaryWaiting: number;
}

interface ReadinessItem {
  key: 'tables' | 'metrics' | 'notes' | 'examples';
  label: string;
  /** 0..1 */
  score: number;
  text: string;
  /** What to do next, or null when this part is in place. */
  next: string | null;
}

/** Each part scored 0..1 against a plain bar, and the overall share they make together. */
export function scoreReadiness(r: Readiness): { items: ReadinessItem[]; overall: number } {
  const ratio = (n: number, of: number) => (of > 0 ? Math.min(n / of, 1) : 0);
  const items: ReadinessItem[] = [
    {
      key: 'tables',
      label: 'Bảng có mô tả',
      score: ratio(r.tables.described, r.tables.enabled),
      text: `${r.tables.described}/${r.tables.enabled} bảng đang dùng`,
      next:
        r.tables.enabled === 0
          ? 'Bật bảng của nguồn dữ liệu để agent đọc được.'
          : r.tables.described < r.tables.enabled
            ? r.dictionaryWaiting > 0
              ? `Duyệt ${r.dictionaryWaiting} bản mô tả AI đã soạn trong mục Chờ bạn.`
              : 'Viết mô tả cho các bảng còn thiếu.'
            : null,
    },
    {
      key: 'metrics',
      label: 'Chỉ số đã chứng nhận',
      score: ratio(r.metrics.certified, 5),
      text: `${r.metrics.certified} đã chứng nhận${r.metrics.draft ? `, ${r.metrics.draft} nháp` : ''}`,
      next:
        r.metrics.certified >= 5
          ? null
          : r.metrics.draft > 0
            ? 'Chứng nhận các chỉ số nháp để số liệu được trả lời theo định nghĩa chuẩn.'
            : 'Định nghĩa các chỉ số chính của Data Space.',
    },
    {
      key: 'notes',
      label: 'Ghi chú nghiệp vụ',
      score: ratio(r.notes, 3),
      text: `${r.notes} ghi chú`,
      next:
        r.notes >= 3
          ? null
          : 'Ghi mục tiêu, mùa vụ, quy định nội bộ để agent đánh giá số liệu thay vì đọc mù.',
    },
    {
      key: 'examples',
      label: 'Câu hỏi mẫu đã duyệt',
      score: ratio(r.examples.verified, 10),
      text: `${r.examples.verified} đã duyệt${r.examples.waiting ? `, ${r.examples.waiting} chờ` : ''}`,
      next:
        r.examples.verified >= 10
          ? null
          : r.examples.waiting > 0
            ? 'Duyệt các câu hỏi mẫu đang chờ.'
            : 'Thêm câu hỏi thường gặp kèm câu SQL đúng.',
    },
  ];
  const overall = items.reduce((sum, i) => sum + i.score, 0) / items.length;
  return { items, overall };
}
