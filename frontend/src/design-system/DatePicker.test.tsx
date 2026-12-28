import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import type { DateEntry } from './DateField';
import { DatePicker, DateRangePicker, type DateRange } from './DatePicker';

function Day({ initial = '' }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  const [entry, setEntry] = useState<DateEntry>();
  return (
    <>
      <DatePicker
        label="Hết hạn"
        value={value}
        onChange={setValue}
        onEntryChange={setEntry}
        clearable
      />
      <output>{value}</output>
      <span data-testid="entry">{entry}</span>
    </>
  );
}

function Range({ initial }: { initial: DateRange }) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <DateRangePicker label="Khoảng ngày" value={value} onChange={setValue} clearable />
      <output>{`${value.from}|${value.to}`}</output>
    </>
  );
}

const shift = (days: number) => {
  const d = new Date();
  d.setDate(d.getDate() + days);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};

describe('DatePicker', () => {
  it('is typed dd/mm/yyyy like DateField', async () => {
    const user = userEvent.setup();
    render(<Day />);
    await user.click(screen.getAllByRole('spinbutton')[0]);
    await user.keyboard('20102026');
    expect(screen.getByRole('status')).toHaveTextContent('2026-10-20');
  });

  it('tells a half typed day from no day: both leave the value empty', async () => {
    const user = userEvent.setup();
    render(<Day />);
    expect(screen.getByTestId('entry')).toHaveTextContent('empty');
    await user.click(screen.getAllByRole('spinbutton')[0]);
    await user.keyboard('2010');
    expect(screen.getByRole('status')).toHaveTextContent(/^$/);
    expect(screen.getByTestId('entry')).toHaveTextContent('partial');
    await user.keyboard('2026');
    expect(screen.getByRole('status')).toHaveTextContent('2026-10-20');
    expect(screen.getByTestId('entry')).toHaveTextContent('complete');
    // Erasing the year leaves a day and a month: the value keeps its last whole date, so only
    // the entry tells that what is shown is not one.
    for (let i = 0; i < 4; i++) await user.keyboard('{Backspace}');
    expect(screen.getByTestId('entry')).toHaveTextContent('partial');
  });

  it('picks a day in the calendar it opens', async () => {
    const user = userEvent.setup();
    render(<Day initial="2026-10-20" />);
    await user.click(screen.getByRole('button', { name: /Mở lịch/ }));
    const grid = await screen.findByRole('grid');
    await user.click(within(grid).getByRole('button', { name: /25/ }));
    expect(screen.getByRole('status')).toHaveTextContent('2026-10-25');
    expect(screen.queryByRole('grid')).toBeNull();
  });

  it('empties from its clear button', async () => {
    const user = userEvent.setup();
    render(<Day initial="2026-10-20" />);
    await user.click(screen.getByRole('button', { name: 'Xoá hết hạn' }));
    expect(screen.getByRole('status')).toHaveTextContent(/^$/);
  });
});

describe('DateRangePicker', () => {
  it('shows both days dd/mm/yyyy and takes a quick range', async () => {
    const user = userEvent.setup();
    render(<Range initial={{ from: '2026-10-01', to: '2026-10-05' }} />);
    expect(
      screen
        .getAllByRole('spinbutton')
        .map((s) => s.textContent)
        .join(' '),
    ).toBe('01 10 2026 05 10 2026');
    await user.click(screen.getByRole('button', { name: /Mở lịch/ }));
    await user.click(await screen.findByRole('button', { name: '7 ngày' }));
    expect(screen.getByRole('status')).toHaveTextContent(`${shift(-6)}|${shift(0)}`);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('empties both days from its clear button', async () => {
    const user = userEvent.setup();
    render(<Range initial={{ from: '2026-10-01', to: '2026-10-05' }} />);
    await user.click(screen.getByRole('button', { name: 'Xoá khoảng ngày' }));
    expect(screen.getByRole('status')).toHaveTextContent('|');
  });
});
