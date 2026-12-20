import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useReducer, type ComponentProps } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { ChatComposer } from './ChatComposer';
import { composerReducer, EMPTY_COMPOSER } from './composerState';

const model = {
  metrics: [
    {
      id: 'm1',
      label: 'Doanh thu Internet',
      code: 'DOANH_THU_INTERNET',
      certified: true,
      version: 1,
      allowed_dimension_ids: [],
    },
  ],
  dimensions: [
    {
      id: 'd1',
      code: 'nam',
      label: 'Năm',
      group_label: 'Lịch',
      values: [],
      incompatible_metric_ids: [],
      incompatible_reason: null,
      parent_id: null,
      is_time: true,
    },
  ],
} as never;

type Props = Partial<ComponentProps<typeof ChatComposer>>;

/** The page holds the box's state; here a reducer of its own. */
function Composer(props: Props) {
  const [state, dispatch] = useReducer(composerReducer, EMPTY_COMPOSER);
  return (
    <ChatComposer
      state={state}
      dispatch={dispatch}
      sending={false}
      onSend={vi.fn()}
      onStop={vi.fn()}
      model={model}
      {...props}
    />
  );
}

describe('ChatComposer', () => {
  it('sends on Enter and keeps Shift+Enter for a new line', () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    const box = screen.getByRole('textbox', { name: 'Câu hỏi' });
    fireEvent.change(box, { target: { value: 'Doanh thu 2013' } });
    fireEvent.keyDown(box, { key: 'Enter', shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(onSend).toHaveBeenCalledWith('Doanh thu 2013');
  });

  it('@ pins a metric as a chip; only typed text sends, and the pin stays', () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    const box = screen.getByRole('textbox', { name: 'Câu hỏi' });
    fireEvent.change(box, { target: { value: '@doanh' } });
    fireEvent.click(screen.getByRole('option', { name: /Doanh thu Internet/ }));
    expect(screen.getByRole('button', { name: 'Bỏ Doanh thu Internet' })).toBeInTheDocument();
    // Chips alone are not a question.
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Gửi câu hỏi' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    fireEvent.change(box, { target: { value: 'năm 2013' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    // The page puts the pinned names in front (AskDataPage's ask).
    expect(onSend).toHaveBeenCalledWith('năm 2013');
    expect(screen.getByRole('button', { name: 'Bỏ Doanh thu Internet' })).toBeInTheDocument();
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it('reaches the suggestions with the arrow keys, and Enter picks one instead of sending', async () => {
    const user = userEvent.setup();
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    const box = screen.getByRole('textbox', { name: 'Câu hỏi' });
    await user.type(box, '@doanh');
    expect(box).toHaveAttribute(
      'aria-controls',
      screen.getByRole('listbox', { name: 'Ngữ cảnh' }).id,
    );
    await user.keyboard('{ArrowDown}{Enter}');
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Bỏ Doanh thu Internet' })).toBeInTheDocument();
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(box).toHaveFocus();
  });

  it('sends a command on Enter while its list is open but untouched', async () => {
    const user = userEvent.setup();
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    await user.type(screen.getByRole('textbox', { name: 'Câu hỏi' }), '/chart{Enter}');
    expect(onSend).toHaveBeenCalledWith('/chart');
  });

  it('/ lists the chat commands', () => {
    render(<Composer />);
    fireEvent.change(screen.getByRole('textbox', { name: 'Câu hỏi' }), { target: { value: '/' } });
    const commands = screen.getByRole('listbox', { name: 'Lệnh chat' });
    expect(commands).toHaveTextContent('/chart');
    expect(commands).toHaveTextContent('/sql');
  });

  it('offers Dừng while an answer is coming', () => {
    const onStop = vi.fn();
    render(<Composer sending onStop={onStop} />);
    fireEvent.click(screen.getByRole('button', { name: 'Dừng' }));
    expect(onStop).toHaveBeenCalled();
  });

  it('"+" sets Kỹ and an answer form as chips, each removed by its x', async () => {
    const user = userEvent.setup();
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    const box = screen.getByRole('textbox', { name: 'Câu hỏi' });
    await user.click(screen.getByRole('button', { name: 'Thêm vào câu hỏi' }));
    await user.click(screen.getByRole('menuitemcheckbox', { name: 'Trả lời kỹ' }));
    await waitFor(() => expect(box).toHaveFocus());
    await user.click(screen.getByRole('button', { name: 'Thêm vào câu hỏi' }));
    await user.click(screen.getByRole('menuitem', { name: 'Dạng câu trả lời' }));
    await user.click(await screen.findByRole('menuitemradio', { name: 'Báo cáo' }));
    await waitFor(() => expect(box).toHaveFocus());
    expect(screen.getByRole('button', { name: 'Bỏ Kỹ' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Bỏ Báo cáo' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Bỏ Báo cáo' }));
    expect(screen.queryByRole('button', { name: 'Bỏ Báo cáo' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Bỏ Kỹ' }));
    expect(screen.queryByRole('button', { name: 'Bỏ Kỹ' })).toBeNull();
  });

  it('"+" pins a metric from the same list as @', async () => {
    const user = userEvent.setup();
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    await user.click(screen.getByRole('button', { name: 'Thêm vào câu hỏi' }));
    await user.click(screen.getByRole('menuitem', { name: 'Thêm chỉ số hoặc chiều' }));
    await user.type(await screen.findByRole('searchbox'), 'doanh');
    await user.click(screen.getByRole('menuitem', { name: 'Doanh thu Internet' }));
    expect(screen.getByRole('button', { name: 'Bỏ Doanh thu Internet' })).toBeInTheDocument();
  });

  it('Esc closes "+" and hands the caret back to the box', async () => {
    const user = userEvent.setup();
    render(<Composer />);
    await user.click(screen.getByRole('button', { name: 'Thêm vào câu hỏi' }));
    expect(screen.getByRole('menu')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).toBeNull();
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Câu hỏi' })).toHaveFocus());
  });
});
