import { http, HttpResponse } from 'msw';

/*
 * The Data Space's business notes and what the agent remembers of the viewer (AN-07):
 * GET/POST /v1/business-notes, GET /v1/me/memories. One target note so the screens have a row.
 */
export function createBusinessNoteHandlers() {
  const notes = [
    {
      id: 'note-1',
      agent_id: null,
      data_space_id: 'ds-rr',
      scope: 'data_space',
      user_id: null,
      kind: 'decision',
      content: 'Mục tiêu nợ xấu bán lẻ dưới 3% cuối năm 2026',
      source_kind: 'manual',
      source_ref: null,
      expires_at: null,
      use_count: 0,
      correction_count: 0,
      status: 'active',
      created_at: '2026-11-20T08:00:00Z',
      updated_at: '2026-11-20T08:00:00Z',
    },
  ];
  return [
    http.get('*/v1/business-notes', () => HttpResponse.json({ items: notes, next_page_token: '' })),
    http.post('*/v1/business-notes', async ({ request }) => {
      const body = (await request.json()) as { content: string; kind?: string; scope?: string };
      const row = {
        ...notes[0],
        id: `note-${notes.length + 1}`,
        content: body.content,
        kind: body.kind ?? 'domain_context',
        scope: body.scope ?? 'data_space',
        status: body.scope === 'user' ? 'active' : 'pending_review',
      };
      notes.push(row);
      return HttpResponse.json(row, { status: 201 });
    }),
    http.get('*/v1/me/memories', () => HttpResponse.json({ items: [], next_page_token: '' })),
  ];
}
