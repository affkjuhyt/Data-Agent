import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../../design-system/Toast';
import { createFeedbackHandlers } from '../../../mocks/feedback';
import { TurnFeedback } from './TurnFeedback';

const server = setupServer();
const posted: unknown[] = [];
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  posted.length = 0;
  onReported.mockClear();
  server.events.on('request:start', async ({ request }) => {
    if (request.method === 'POST') posted.push(await request.clone().json());
  });
  server.use(...createFeedbackHandlers());
});
afterEach(() => {
  server.resetHandlers();
  server.events.removeAllListeners();
});
afterAll(() => server.close());

const onReported = vi.fn();
const renderFeedback = (
  initial: Parameters<typeof TurnFeedback>[0]['initial'] = null,
  reportPending = false,
) =>
  render(
    <ToastProvider>
      <TurnFeedback
        answerId="ans-1"
        initial={initial}
        reportPending={reportPending}
        onReported={onReported}
      />
    </ToastProvider>,
  );

const up = () => screen.getByRole('button', { name: 'Tốt' });
// An open popover hides the rest of the page from assistive tech (React Aria), its button too,
// and an aria-hidden element has no accessible name to find it by role.
const down = () => screen.getByLabelText('Chưa tốt', { selector: 'button' });

describe('TurnFeedback', () => {
  it('thumbs up sends up and stays pressed', async () => {
    renderFeedback();
    fireEvent.click(up());
    expect(up()).toHaveAttribute('aria-pressed', 'true');
    await waitFor(() => expect(posted).toEqual([{ rating: 'up' }]));
    expect(await screen.findByText('Cảm ơn phản hồi')).toBeInTheDocument();
    expect(up()).toHaveAttribute('aria-pressed', 'true');
  });

  it('thumbs down sends down at once and opens the reasons', async () => {
    renderFeedback();
    fireEvent.click(down());
    expect(await screen.findByRole('dialog', { name: 'Vì sao chưa tốt?' })).toBeVisible();
    await waitFor(() => expect(posted).toEqual([{ rating: 'down' }]));
    expect(down()).toHaveAttribute('aria-pressed', 'true');
  });

  it('sending a reason posts down with it', async () => {
    renderFeedback();
    fireEvent.click(down());
    await screen.findByRole('dialog', { name: 'Vì sao chưa tốt?' });
    fireEvent.click(screen.getByRole('radio', { name: 'Sai kỳ' }));
    fireEvent.change(screen.getByLabelText('Ghi chú'), {
      target: { value: 'Hỏi năm tài chính, không phải năm lịch' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    await waitFor(() =>
      expect(posted).toEqual([
        { rating: 'down' },
        {
          rating: 'down',
          error_kind: 'wrong_period',
          comment: 'Hỏi năm tài chính, không phải năm lịch',
        },
      ]),
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(onReported).not.toHaveBeenCalled();
  });

  it('sending to the steward posts wrong and needs a reason', async () => {
    renderFeedback();
    fireEvent.click(down());
    await screen.findByRole('dialog', { name: 'Vì sao chưa tốt?' });
    fireEvent.click(screen.getByRole('checkbox', { name: /Gửi người phụ trách dữ liệu xem/ }));
    fireEvent.change(screen.getByLabelText('Con số hoặc cách hiểu đúng'), {
      target: { value: '1,86%' },
    });
    expect(screen.getByRole('button', { name: 'Gửi' })).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    expect(posted.length).toBeLessThanOrEqual(1);

    fireEvent.click(screen.getByRole('radio', { name: 'Sai con số' }));
    expect(screen.getByRole('button', { name: 'Gửi' })).not.toHaveAttribute('aria-disabled');
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    await waitFor(() =>
      expect(posted).toEqual([
        { rating: 'down' },
        { rating: 'wrong', error_kind: 'wrong_number', expected_value: '1,86%' },
      ]),
    );
    await waitFor(() => expect(onReported).toHaveBeenCalledOnce());
  });

  it('says who reads the feedback under the steward checkbox', async () => {
    renderFeedback();
    fireEvent.click(down());
    await screen.findByRole('dialog', { name: 'Vì sao chưa tốt?' });
    expect(
      screen.getByText(
        'Người phụ trách dữ liệu thấy mọi phản hồi và ghi chú; đánh dấu để họ xem và sửa ngay.',
      ),
    ).toBeInTheDocument();
  });

  it('a pending report offers no second one', async () => {
    renderFeedback(
      { id: 'f-1', rating: 'wrong', error_kind: 'wrong_number', status: 'in_review' },
      true,
    );
    fireEvent.click(down());
    await screen.findByRole('dialog', { name: 'Vì sao chưa tốt?' });
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    expect(
      screen.getByText('Bạn đã báo sai câu trả lời này; đang chờ người phụ trách xem.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Sai kỳ' }));
    fireEvent.click(screen.getByRole('button', { name: 'Gửi' }));
    await waitFor(() => expect(posted).toEqual([{ rating: 'down', error_kind: 'wrong_period' }]));
    expect(onReported).not.toHaveBeenCalled();
  });

  it('Gửi waits for the silent down to land', async () => {
    let land: () => void = () => {};
    const landed = new Promise<void>((resolve) => (land = resolve));
    server.use(
      http.post('*/v1/answers/:id/feedback', async ({ request }) => {
        const body = (await request.clone().json()) as { error_kind?: string };
        if (!body.error_kind) await landed;
        return HttpResponse.json({ id: crypto.randomUUID(), status: 'open' }, { status: 201 });
      }),
    );
    renderFeedback();
    fireEvent.click(down());
    await screen.findByRole('dialog', { name: 'Vì sao chưa tốt?' });
    fireEvent.click(screen.getByRole('radio', { name: 'Sai kỳ' }));
    expect(screen.getByRole('button', { name: 'Gửi' })).toHaveAttribute('aria-disabled', 'true');
    land();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Gửi' })).not.toHaveAttribute('aria-disabled'),
    );
  });

  it('initial vote is shown', () => {
    renderFeedback({ id: 'f-1', rating: 'down', error_kind: null, status: 'open' });
    expect(down()).toHaveAttribute('aria-pressed', 'true');
    expect(up()).toHaveAttribute('aria-pressed', 'false');
    expect(posted).toEqual([]);
  });

  it('a failed vote reverts', async () => {
    server.use(
      http.post('*/v1/answers/:id/feedback', () =>
        HttpResponse.json(
          { title: 'unavailable', status: 503, detail: 'Dịch vụ tạm dừng.' },
          { status: 503, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    renderFeedback();
    fireEvent.click(up());
    expect(await screen.findByText(/Chưa gửi được phản hồi/)).toBeInTheDocument();
    expect(up()).toHaveAttribute('aria-pressed', 'false');
    expect(down()).toHaveAttribute('aria-pressed', 'false');
  });
});
