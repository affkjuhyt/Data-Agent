import { describe, expect, it } from 'vitest';
import type { AnswerBlockView } from '../types';
import { outlineId, reportOutline } from './reportOutline';

const markdown = (content: string) => ({ type: 'markdown', content }) as AnswerBlockView;
const titles = (blocks: AnswerBlockView[] | undefined) =>
  reportOutline(blocks).map((section) => section.title);

describe('reportOutline', () => {
  it('lists the ## headings of the markdown blocks in order', () => {
    expect(
      titles([
        markdown('## Tóm tắt\nDoanh thu tăng.'),
        { type: 'kpi', items: [] } as AnswerBlockView,
        markdown('## Kết quả chính\n### Theo vùng\nBắc dẫn đầu.'),
      ]),
    ).toEqual(['Tóm tắt', 'Kết quả chính']);
  });

  it('is empty for an answer without headings', () => {
    expect(titles([markdown('Doanh thu 10 tỷ.')])).toEqual([]);
    expect(titles(undefined)).toEqual([]);
  });

  it('leaves ### and # headings out, and a ## inside fenced code', () => {
    expect(titles([markdown('# Báo cáo\n### Chi tiết')])).toEqual([]);
    expect(titles([markdown('```md\n## Không phải mục\n```\n## Đề xuất')])).toEqual(['Đề xuất']);
  });

  it('anchors a heading by its text, the same as written and as drawn', () => {
    const [section] = reportOutline([markdown('## **Lưu ý** và giới hạn [2]')]);
    expect(section).toEqual({ id: 'muc-luu-y-va-gioi-han', title: 'Lưu ý và giới hạn' });
    expect(outlineId('Lưu ý và giới hạn')).toBe(section.id);
  });
});
