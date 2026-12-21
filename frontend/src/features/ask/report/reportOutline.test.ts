import { describe, expect, it } from 'vitest';
import type { AnswerBlockView } from '../types';
import { reportOutline } from './reportOutline';

const markdown = (content: string) => ({ type: 'markdown', content }) as AnswerBlockView;

describe('reportOutline', () => {
  it('lists the ## headings of the markdown blocks in order', () => {
    expect(
      reportOutline([
        markdown('## Tóm tắt\nDoanh thu tăng.'),
        { type: 'kpi', items: [] } as AnswerBlockView,
        markdown('## Kết quả chính\n### Theo vùng\nBắc dẫn đầu.'),
      ]),
    ).toEqual(['Tóm tắt', 'Kết quả chính']);
  });

  it('is empty for an answer without headings', () => {
    expect(reportOutline([markdown('Doanh thu 10 tỷ.')])).toEqual([]);
    expect(reportOutline(undefined)).toEqual([]);
  });

  it('leaves ### and # headings out', () => {
    expect(reportOutline([markdown('# Báo cáo\n### Chi tiết')])).toEqual([]);
  });
});
