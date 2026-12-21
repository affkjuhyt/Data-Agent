import { http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { createHandlers } from '../../mocks/handlers';
import { saveConfig, startTrial } from './agentBuilder';
import {
  copyAgent,
  deleteTemplate,
  getAgentTemplate,
  listAgentTemplates,
  renameTemplate,
  saveAsTemplate,
} from './agentTemplates';
import { V1Error } from './client';

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.resetHandlers(...createHandlers()));
afterAll(() => server.close());

const BUILTIN_ANALYSIS = '642241c5-26a1-547f-a73b-20c91b53ff47';

const refusal = async (request: Promise<unknown>) => {
  try {
    await request;
  } catch (e) {
    return e as V1Error;
  }
  throw new Error('expected a refusal');
};

describe('agent templates', () => {
  it('lists templates with counts', async () => {
    const page = await listAgentTemplates();
    expect(page.items.map((t) => t.id)).toContain(BUILTIN_ANALYSIS);
    expect(page.counts).toEqual({ builtin: 3, org: 0 });

    await saveAsTemplate('agent-reconcile', { name: 'Mẫu đối soát của tôi' });
    const org = await listAgentTemplates({ source: 'org' });
    expect(org.items.map((t) => t.name)).toEqual(['Mẫu đối soát của tôi']);
    expect(org.counts).toEqual({ builtin: 3, org: 1 });
    expect((await listAgentTemplates({ q: 'chênh lệch' })).items).toHaveLength(1);
  });

  it('rename sends If-Match', async () => {
    const saved = await saveAsTemplate('agent-reconcile', { name: 'Mẫu cũ' });
    await getAgentTemplate(saved.id);
    let sent: string | null = null;
    server.use(
      http.patch('*/v1/agent-templates/:id', ({ request }) => {
        sent = request.headers.get('If-Match');
        return undefined;
      }),
    );
    const renamed = await renameTemplate(saved.id, { name: 'Mẫu mới' });
    expect(sent).toMatch(/^"tpl-/);
    expect(renamed.name).toBe('Mẫu mới');
  });

  it('copy returns skipped_skills', async () => {
    await saveConfig('agent-reconcile', {
      goal: 'So số nội bộ với báo cáo đã nộp',
      autonomy: 'propose_approve',
      checkpoints: [],
      denied_actions: [],
      tools: [],
      skill_ids: ['skill-variance-v4', 'skill-private-fx'],
    });
    const created = await copyAgent('agent-reconcile', { code: 'RECONCILE_2', name: 'Bản sao' });
    expect(created.name).toBe('Bản sao');
    expect(created.skipped_skills).toEqual(['skill-private-fx']);
  });

  it('mock refuses builtin delete with 409', async () => {
    expect((await refusal(deleteTemplate(BUILTIN_ANALYSIS))).status).toBe(409);
    const saved = await saveAsTemplate('agent-reconcile', {});
    await deleteTemplate(saved.id);
    expect((await listAgentTemplates({ source: 'org' })).items).toEqual([]);
  });

  it('mock refuses rename without If-Match with 428', async () => {
    const saved = await saveAsTemplate('agent-reconcile', {});
    // The client reads the tag first for a path it never read; a bare request shows the refusal.
    const res = await fetch(`http://localhost/v1/agent-templates/${saved.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'x' }),
    });
    expect(res.status).toBe(428);
    expect((await refusal(renameTemplate(BUILTIN_ANALYSIS, { name: 'x' }))).status).toBe(409);
  });

  it('a second trial while one runs is 409 naming run_id', async () => {
    await startTrial('agent-reconcile', { goal: 'Thử mục tiêu mới' });
    const error = await refusal(startTrial('agent-reconcile', {}));
    expect(error.status).toBe(409);
    expect(error.message).toContain('lượt chạy thử');
  });
});

describe('POST /v1/agents with a template', () => {
  it('refuses a kind that is not the template kind with 422', async () => {
    const res = await fetch('http://localhost/v1/agents', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        code: 'X',
        name: 'X',
        kind: 'report',
        template_ref: BUILTIN_ANALYSIS,
        config: { goal: 'g' },
      }),
    });
    expect(res.status).toBe(422);
  });
});
