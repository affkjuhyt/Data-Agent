import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ComposerMenu } from './ComposerMenu';
import { EMPTY_COMPOSER } from './composerState';

const model = {
  metrics: [{ label: 'Doanh thu Internet' }],
  dimensions: [{ label: 'Năm' }],
} as never;

const open = () => {
  const dispatch = vi.fn();
  const onClose = vi.fn();
  render(
    <ComposerMenu state={EMPTY_COMPOSER} dispatch={dispatch} model={model} onClose={onClose} />,
  );
  return { dispatch, onClose, user: userEvent.setup() };
};

const rows = (menu: HTMLElement) =>
  [...menu.querySelectorAll('[role^="menuitem"]')].map((item) => item.textContent?.trim());

// Vietnamese writes the time first: 09:00 21/12/2026 (CLDR vi-VN).
const typeMoment = async (user: ReturnType<typeof userEvent.setup>, digits: string) => {
  const field = await screen.findByRole('group', { name: 'Mốc thời gian' });
  await user.click(within(field).getAllByRole('spinbutton')[0]);
  await user.keyboard(digits);
};

describe('ComposerMenu', () => {
  it('opens from the keyboard and lists every option and sub-option', async () => {
    const { user } = open();
    await user.tab();
    await user.keyboard('{Enter}');
    const menu = await screen.findByRole('menu', { name: 'Thêm vào câu hỏi' });
    expect(rows(menu)).toEqual([
      'Trả lời kỹ',
      'Dạng câu trả lời',
      'Thêm chỉ số hoặc chiều',
      'Cách đọc dữ liệu',
    ]);
    await user.keyboard('{ArrowDown}{ArrowRight}');
    const forms = await screen.findByRole('menu', { name: 'Dạng câu trả lời' });
    expect(rows(forms)).toEqual(['Biểu đồ', 'SQL', 'Dữ liệu', 'Báo cáo', 'Dự báo']);
  });

  it('a mouse picks a way of reading the data, and closing hands the caret back', async () => {
    const { user, dispatch, onClose } = open();
    await user.click(screen.getByRole('button', { name: 'Thêm vào câu hỏi' }));
    await user.click(screen.getByRole('menuitem', { name: 'Cách đọc dữ liệu' }));
    const reading = await screen.findByRole('menu', { name: 'Cách đọc dữ liệu' });
    expect(rows(reading)).toEqual(['Dữ liệu hiện tại', 'Số đã chốt của kỳ', 'Như đã biết tại…']);
    await user.click(within(reading).getByRole('menuitemradio', { name: 'Số đã chốt của kỳ' }));
    expect(dispatch).toHaveBeenCalledWith({ type: 'reading', reading: { mode: 'period_close' } });
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
    expect(onClose).toHaveBeenCalled();
  });

  it('"Như đã biết tại…" takes no moment after now', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-20T10:00:00+07:00') });
    try {
      const { user, dispatch } = open();
      await user.click(screen.getByRole('button', { name: 'Thêm vào câu hỏi' }));
      await user.click(screen.getByRole('menuitem', { name: 'Cách đọc dữ liệu' }));
      await user.click(await screen.findByRole('menuitem', { name: 'Như đã biết tại…' }));
      await typeMoment(user, '0900' + '21122026');
      const use = screen.getByRole('button', { name: 'Dùng mốc này' });
      expect(screen.getByText('Chọn một mốc trước bây giờ')).toBeInTheDocument();
      await user.click(use);
      expect(dispatch).not.toHaveBeenCalled();

      await typeMoment(user, '1700' + '01122026');
      await user.click(use);
      expect(dispatch).toHaveBeenCalledWith({
        type: 'reading',
        reading: { mode: 'at', at: '2026-12-01T10:00:00.000Z' },
      });
    } finally {
      vi.useRealTimers();
    }
  });
});
