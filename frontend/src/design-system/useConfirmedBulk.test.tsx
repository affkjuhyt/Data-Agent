import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Button } from './Button';
import { ToastProvider } from './Toast';
import { useConfirmedBulk } from './useConfirmedBulk';

const FILES = ['a.csv', 'b.csv', 'c.csv'];

function Files({ act, clear }: { act: (file: string) => Promise<unknown>; clear: () => void }) {
  const remove = useConfirmedBulk({
    act,
    invalidates: [],
    verb: 'xoá',
    noun: 'tệp',
    name: (file: string) => file,
    body: 'Tệp rời danh sách.',
  });
  return (
    <>
      <Button onClick={() => remove.ask(FILES, clear)}>Xoá cả ba</Button>
      {remove.dialog}
    </>
  );
}

describe('useConfirmedBulk', () => {
  it('keeps the refused row in the dialog with the reason, and clears the selection', async () => {
    const act = vi.fn(async (file: string) => {
      if (file === 'b.csv') throw new Error('Tệp đang được dùng.');
    });
    const clear = vi.fn();
    render(
      <ToastProvider>
        <Files act={act} clear={clear} />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Xoá cả ba' }));
    const asked = await screen.findByRole('alertdialog', { name: 'Xoá 3 tệp?' });
    fireEvent.click(within(asked).getByRole('button', { name: 'Xoá' }));

    const left = await screen.findByRole('alertdialog', { name: 'Xoá b.csv?' });
    expect(within(left).getByText('Tệp đang được dùng.')).toBeInTheDocument();
    expect(await screen.findByText(/Đã xoá 2\/3 tệp\. Chưa được: b\.csv\./)).toBeInTheDocument();
    expect(act).toHaveBeenCalledTimes(3);
    expect(clear).toHaveBeenCalledOnce();

    fireEvent.click(within(left).getByRole('button', { name: 'Huỷ' }));
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
  });
});
