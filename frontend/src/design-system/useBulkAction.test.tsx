import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { Button } from './Button';
import { ToastProvider } from './Toast';
import { useBulkAction } from './useBulkAction';

const FILES = ['a.csv', 'b.csv', 'c.csv'];

function Files({
  act,
  clear,
  confirm,
}: {
  act: (file: string) => Promise<unknown>;
  clear: () => void;
  confirm?: ReactNode;
}) {
  const remove = useBulkAction({
    act,
    invalidates: [],
    verb: 'xoá',
    noun: 'tệp',
    name: (file: string) => file,
    confirm,
    doneHint: 'Tệp gốc vẫn được giữ.',
  });
  return (
    <>
      <Button onClick={() => remove.run(FILES, clear)}>Xoá cả ba</Button>
      {remove.dialog}
    </>
  );
}

const renderFiles = (props: Parameters<typeof Files>[0]) =>
  render(
    <ToastProvider>
      <Files {...props} />
    </ToastProvider>,
  );

describe('useBulkAction', () => {
  it('keeps the refused row in the dialog with the reason, and clears the selection', async () => {
    const act = vi.fn(async (file: string) => {
      if (file === 'b.csv') throw new Error('Tệp đang được dùng.');
    });
    const clear = vi.fn();
    renderFiles({ act, clear, confirm: 'Tệp rời danh sách.' });
    fireEvent.click(screen.getByRole('button', { name: 'Xoá cả ba' }));
    const asked = await screen.findByRole('alertdialog', { name: 'Xoá 3 tệp?' });
    expect(act).not.toHaveBeenCalled();
    fireEvent.click(within(asked).getByRole('button', { name: 'Xoá' }));

    const left = await screen.findByRole('alertdialog', { name: 'Xoá b.csv?' });
    expect(within(left).getByText('b.csv: Tệp đang được dùng.')).toBeInTheDocument();
    expect(
      await screen.findByText('Đã xoá 2/3 tệp. Chưa được — b.csv: Tệp đang được dùng.'),
    ).toBeInTheDocument();
    expect(act).toHaveBeenCalledTimes(3);
    expect(clear).toHaveBeenCalledOnce();

    fireEvent.click(within(left).getByRole('button', { name: 'Huỷ' }));
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
  });

  it('calls the rows one after another', async () => {
    const order: string[] = [];
    const act = vi.fn(async (file: string) => {
      order.push(`start ${file}`);
      await Promise.resolve();
      order.push(`end ${file}`);
    });
    renderFiles({ act, clear: vi.fn() });
    fireEvent.click(screen.getByRole('button', { name: 'Xoá cả ba' }));
    await screen.findByText(/Đã xoá 3 tệp/);
    expect(order).toEqual([
      'start a.csv',
      'end a.csv',
      'start b.csv',
      'end b.csv',
      'start c.csv',
      'end c.csv',
    ]);
  });

  it('runs at once without a confirm, and says what to do next', async () => {
    const act = vi.fn(async () => {});
    renderFiles({ act, clear: vi.fn() });
    fireEvent.click(screen.getByRole('button', { name: 'Xoá cả ba' }));
    expect(await screen.findByText('Đã xoá 3 tệp. Tệp gốc vẫn được giữ.')).toBeInTheDocument();
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });
});
