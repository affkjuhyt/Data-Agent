import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SqlDraftFailed } from '../../lib/v1/sqlAssist';
import { SqlAssistBar } from './SqlAssistBar';

const { draftSql } = vi.hoisted(() => ({ draftSql: vi.fn() }));
vi.mock('../../lib/v1/sqlAssist', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../lib/v1/sqlAssist')>()),
  draftSql,
}));

describe('SqlAssistBar', () => {
  it('puts the drafted SQL in the editor, or says where the agent answered instead', async () => {
    const onDraft = vi.fn();
    const onOpenAnswer = vi.fn();
    render(<SqlAssistBar onDraft={onDraft} onOpenAnswer={onOpenAnswer} />);
    const field = screen.getByLabelText('Mô tả truy vấn bằng lời');

    draftSql.mockResolvedValueOnce({ sql: 'SELECT 1', conversationId: 'c1' });
    fireEvent.change(field, { target: { value: 'doanh thu theo vùng' } });
    fireEvent.click(screen.getByRole('button', { name: 'Viết SQL' }));
    await waitFor(() => expect(onDraft).toHaveBeenCalledWith('SELECT 1', 'doanh thu theo vùng'));

    draftSql.mockRejectedValueOnce(new SqlDraftFailed('Agent cần hỏi lại.', 'c2'));
    fireEvent.click(screen.getByRole('button', { name: 'Viết SQL' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Mở trong Hỏi đáp' }));
    expect(onOpenAnswer).toHaveBeenCalledWith('c2');
  });
});
