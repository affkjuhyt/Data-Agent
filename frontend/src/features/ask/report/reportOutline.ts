import type { AnswerBlockView } from '../types';

const SECTION = /^##[ \t]+(.+?)[ \t#]*$/gm;
const FENCED = /^(`{3,}|~{3,})[^\n]*\n[\s\S]*?^\1[ \t]*$/gm;

/** The anchor of a "##" heading, from its text as written or as drawn (marks and [n] left out). */
export const outlineId = (title: string) =>
  `muc-${title
    .replace(/\[\d+\]/g, '')
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[đĐ]/g, 'd')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')}`;

/** The report's outline: the "##" headings of its markdown blocks, in order, outside fenced code.
 *  A "###" is inside a section, not one of them. */
export function reportOutline(blocks: AnswerBlockView[] | undefined) {
  return (blocks ?? []).flatMap((block) =>
    block.type === 'markdown' && typeof block.content === 'string'
      ? [...block.content.replace(FENCED, '').matchAll(SECTION)].map((match) => {
          const title = match[1].replace(/\[\d+\]|[*_`]/g, '').trim();
          return { id: outlineId(title), title };
        })
      : [],
  );
}
