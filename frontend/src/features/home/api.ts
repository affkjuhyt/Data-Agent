import { getConversation, listConversations } from '../../lib/v1/questions';

/** Recent questions, for the home ask bar's chips: each question once (E5). A chip is the first
 *  question a person asked in a conversation, never its title, which can be renamed into anything.
 *  No route lists questions, so the latest conversations are read one by one, in parallel. A
 *  slash command, brace syntax or a text cut short is not offered; a leading @ is the pin mark. */
export async function recentQuestions(limit: number): Promise<string[]> {
  try {
    const page = await listConversations({ pageSize: limit * 2 });
    const details = await Promise.allSettled(page.items.map((c) => getConversation(c.id)));
    const seen = new Set<string>();
    const out: string[] = [];
    for (const read of details) {
      if (read.status !== 'fulfilled') continue;
      const question = sendableQuestion(read.value.turns?.[0]?.text ?? '');
      if (!question) continue;
      const key = question.toLocaleLowerCase('vi').replace(/[.?!\s]+$/, '');
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(question);
      if (out.length === limit) break;
    }
    return out;
  } catch {
    return [];
  }
}

/** A question the person can send unchanged. One word with no question mark is a label. */
function sendableQuestion(raw: string): string | null {
  const folded = raw.trim();
  if (!folded || folded.startsWith('/') || /[{}]/.test(folded)) return null;
  if (folded.endsWith('…') || folded.endsWith('...')) return null;
  const text = folded.replace(/@/g, '').replace(/\s+/g, ' ').trim();
  if (!text || (!text.includes(' ') && !text.endsWith('?'))) return null;
  return text;
}
