import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { BusinessNote } from '../../../lib/v1/businessNotes';
import { BusinessNotesDrawer } from './BusinessNotesDrawer';

const { addBusinessNote, setNoteStatus, deleteBusinessNote, listMyMemories, forgetMyMemory } =
  vi.hoisted(() => ({
    listMyMemories: vi.fn(async () => [
      {
        id: 'm1',
        kind: 'preference',
        content: 'Luôn trình bày bằng bảng',
        times: 2,
        last_seen_at: '2026-12-01T10:00:00Z',
      },
      {
        id: 'm2',
        kind: 'definition',
        content: 'Khách mới là khách mua lần đầu trong năm',
        times: 1,
        last_seen_at: '2026-12-02T10:00:00Z',
      },
    ]),
    forgetMyMemory: vi.fn(async () => undefined),
    addBusinessNote: vi.fn(async (body: { content: string }) => ({ id: 'n-new', ...body })),
    setNoteStatus: vi.fn(async (id: string, status: string) => ({ id, status })),
    deleteBusinessNote: vi.fn(async () => undefined),
  }));
vi.mock('../../../lib/v1/businessNotes', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/v1/businessNotes')>()),
  addBusinessNote,
  setNoteStatus,
  deleteBusinessNote,
  listMyMemories,
  forgetMyMemory,
}));

const note = (id: string, over: Partial<BusinessNote>): BusinessNote => ({
  id,
  scope: 'data_space',
  kind: 'decision',
  content: id,
  status: 'active',
  expires_at: null,
  updated_at: '2026-12-03T10:00:00Z',
  ...over,
});

describe('BusinessNotesDrawer (AN-07)', () => {
  beforeEach(() => vi.clearAllMocks());

  it('groups the notes by whose they are and what the steward decided', () => {
    render(
      <BusinessNotesDrawer
        open
        onClose={() => {}}
        notes={[
          note('Mục tiêu quý 4 là 12 tỷ', {}),
          note('Tháng 4 là mùa thuế', { status: 'pending_review', kind: 'domain_context' }),
          note('Tôi quen xem bảng', { scope: 'user', kind: 'preference' }),
        ]}
      />,
    );
    const space = screen.getByRole('region', { name: 'Của Data Space' });
    expect(within(space).getByText('Mục tiêu quý 4 là 12 tỷ')).toBeInTheDocument();
    const waiting = screen.getByRole('region', { name: 'Chờ duyệt' });
    expect(within(waiting).getByText('Tháng 4 là mùa thuế')).toBeInTheDocument();
    expect(
      within(screen.getByRole('region', { name: 'Của riêng tôi' })).getByText('Tôi quen xem bảng'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Đã tắt' })).toBeNull();
  });

  it('approves a waiting note and adds a new one for the whole space', async () => {
    render(
      <BusinessNotesDrawer
        open
        onClose={() => {}}
        notes={[note('Tháng 4 là mùa thuế', { status: 'pending_review' })]}
      />,
    );
    fireEvent.click(
      within(screen.getByRole('region', { name: 'Chờ duyệt' })).getByRole('button', {
        name: 'Duyệt',
      }),
    );
    await waitFor(() =>
      expect(setNoteStatus).toHaveBeenCalledWith('Tháng 4 là mùa thuế', 'active'),
    );

    fireEvent.change(screen.getByLabelText('Nội dung ghi chú'), {
      target: { value: 'Mùa cao điểm là tháng 11 và 12' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Thêm ghi chú' }));
    await waitFor(() =>
      expect(addBusinessNote).toHaveBeenCalledWith(
        { content: 'Mùa cao điểm là tháng 11 và 12', kind: 'decision', scope: 'data_space' },
        expect.anything(),
      ),
    );
  });

  it('offers examples when the space has no note yet', () => {
    render(<BusinessNotesDrawer open onClose={() => {}} notes={[]} />);
    fireEvent.click(screen.getByRole('button', { name: /Mùa cao điểm là tháng 11 và 12/ }));
    expect(screen.getByLabelText('Nội dung ghi chú')).toHaveValue(
      'Mùa cao điểm là tháng 11 và 12; tháng 2 thấp vì nghỉ Tết',
    );
  });

  it('shows what the agent remembered of the person and forgets it on request', async () => {
    render(<BusinessNotesDrawer open onClose={() => {}} notes={[]} />);
    const region = await screen.findByRole('region', { name: 'Agent ghi nhớ về bạn' });
    expect(within(region).getByText('Luôn trình bày bằng bảng')).toBeInTheDocument();
    fireEvent.click(within(region).getAllByRole('button', { name: 'Quên' })[0]);
    await waitFor(() => expect(forgetMyMemory).toHaveBeenCalledWith('m1', expect.anything()));
  });

  it('shares a definition the person taught the agent with the whole space, not a preference', async () => {
    render(<BusinessNotesDrawer open onClose={() => {}} notes={[]} />);
    const region = await screen.findByRole('region', { name: 'Agent ghi nhớ về bạn' });
    // A presentation preference is one person's habit: nothing to share.
    expect(within(region).getAllByRole('button', { name: 'Chia sẻ' })).toHaveLength(1);
    fireEvent.click(within(region).getByRole('button', { name: 'Chia sẻ' }));
    await waitFor(() =>
      expect(addBusinessNote).toHaveBeenCalledWith(
        {
          content: 'Khách mới là khách mua lần đầu trong năm',
          kind: 'domain_context',
          scope: 'data_space',
        },
        expect.anything(),
      ),
    );
  });
});
