/** "Lên lịch gửi" (AN-11): a board's schedule is its session's scheduled report. */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { ScheduleBoardDialog } from './ScheduleBoardDialog';

const sent: Record<string, unknown>[] = [];
const server = setupServer(
  http.post('*/v1/reports', async ({ request }) => {
    sent.push((await request.json()) as Record<string, unknown>);
    return HttpResponse.json({ id: 'rep-1' }, { status: 201 });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('ScheduleBoardDialog', () => {
  it('schedules the session as a report at the chosen cadence and opens it', async () => {
    const onScheduled = vi.fn();
    render(
      <ScheduleBoardDialog
        workspaceId="ws-1"
        title="Kênh Internet 2013"
        onClose={() => {}}
        onScheduled={onScheduled}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Nhịp gửi' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Ngày 1 hằng tháng, 7:00' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lên lịch' }));
    await waitFor(() => expect(onScheduled).toHaveBeenCalledWith('rep-1'));
    expect(sent).toEqual([
      {
        kind: 'report',
        workspace_id: 'ws-1',
        title: 'Kênh Internet 2013',
        cron: '0 7 1 * *',
        as_of_rule: 'end_of_previous_month',
      },
    ]);
  });
});
