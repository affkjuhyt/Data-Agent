import type { AnswerBlockView } from '../types';

const SECTION = /^##[ \t]+(.+?)[ \t#]*$/gm;

/** The report's outline: the "##" headings of its markdown blocks, in order. A "###" is inside a
 *  section, not one of them. */
export function reportOutline(blocks: AnswerBlockView[] | undefined): string[] {
  return (blocks ?? []).flatMap((block) =>
    block.type === 'markdown' && typeof block.content === 'string'
      ? [...block.content.matchAll(SECTION)].map((match) => match[1])
      : [],
  );
}
