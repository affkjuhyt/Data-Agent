import { listConversations } from '../../lib/v1/questions';

/** Recent questions, for the home ask bar's chips: each question once (E5). The same question
 *  asked in several conversations filled all four chips with it; more are read so that `limit`
 *  different ones remain. A chip is the question itself: a title cut short, a slash command,
 *  or brace syntax is not offered, and a leading @ is only the pin mark. */
export async function recentQuestions(limit: number): Promise<string[]> {
  try {
    const page = await listConversations({ pageSize: limit * 5 });
    const seen = new Set<string>();
    const out: string[] = [];
    for (const c of page.items) {
      const title = sendableQuestion(c.title ?? '');
      if (!title) continue;
      const key = title.toLocaleLowerCase('vi').replace(/[.?!\s]+$/, '');
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(title);
      if (out.length === limit) break;
    }
    return out;
  } catch {
    return [];
  }
}

/** A title the person can send unchanged. One word with no question mark is a label. */
function sendableQuestion(raw: string): string | null {
  const folded = raw.trim();
  if (!folded || folded.startsWith('/') || /[{}]/.test(folded)) return null;
  if (folded.endsWith('…') || folded.endsWith('...')) return null;
  const text = folded.replace(/@/g, '').replace(/\s+/g, ' ').trim();
  if (!text || (!text.includes(' ') && !text.endsWith('?'))) return null;
  return text;
}
