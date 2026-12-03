import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SqlDraftFailed, draftSql, runOf } from './sqlAssist';

const { askQuestion, getQuestion, getAnswer, getQuerySql } = vi.hoisted(() => ({
  askQuestion: vi.fn(),
  getQuestion: vi.fn(),
  getAnswer: vi.fn(),
  getQuerySql: vi.fn(),
}));
vi.mock('./questions', () => ({ askQuestion, getQuestion, getAnswer }));
vi.mock('./explore', () => ({ getQuerySql }));

describe('SQL Assist (AN-07)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    askQuestion.mockResolvedValue({ question_id: 'q1', conversation_id: 'c1' });
  });

  it('hands back the SQL the answer ran, as the agent wrote it', async () => {
    getQuestion
      .mockResolvedValueOnce({ status: 'running' })
      .mockResolvedValueOnce({ status: 'answered', answer_id: 'a1' });
    getAnswer.mockResolvedValue({
      blocks: [{ type: 'markdown' }, { type: 'sql', query_run_id: 'r1' }],
    });
    getQuerySql.mockResolvedValue({
      sql_generated: 'SELECT 1',
      sql_executed: 'SELECT 1 /* rls */',
    });
    const draft = await draftSql('doanh thu theo vùng', { pollMs: 1 });
    expect(draft).toEqual({ sql: 'SELECT 1', conversationId: 'c1' });
    expect(askQuestion).toHaveBeenCalledWith('doanh thu theo vùng', null);
    expect(getQuerySql).toHaveBeenCalledWith('r1');
  });

  it('says where to continue when the agent asks back or answers without SQL', async () => {
    getQuestion.mockResolvedValue({ status: 'clarifying' });
    await expect(draftSql('doanh thu', { pollMs: 1 })).rejects.toMatchObject({
      name: 'SqlDraftFailed',
      conversationId: 'c1',
    });
    getQuestion.mockResolvedValue({ status: 'answered', answer_id: 'a2' });
    getAnswer.mockResolvedValue({ blocks: [{ type: 'markdown' }], figures: [] });
    await expect(draftSql('quy định nghỉ phép', { pollMs: 1 })).rejects.toBeInstanceOf(
      SqlDraftFailed,
    );
  });

  it('falls back to the first figure’s run when the answer has no SQL block', () => {
    expect(runOf({ blocks: [], figures: [{ query_run_id: null }, { query_run_id: 'r9' }] })).toBe(
      'r9',
    );
    expect(runOf({})).toBeNull();
  });
});
