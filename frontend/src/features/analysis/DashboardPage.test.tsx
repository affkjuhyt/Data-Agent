/**
 * Dashboard lists the Data Space's certified metrics. It does not invent a value: the metric
 * page holds the definition, and pinning a result is a later API.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { createHandlers } from '../../mocks/handlers';
import DashboardPage from './DashboardPage';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId: '' }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.resetHandlers(...createHandlers()));
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

describe('DashboardPage', () => {
  it('lists certified metrics and opens one', async () => {
    render(<DashboardPage />);
    const card = await screen.findByRole('button', { name: /Tỷ lệ nợ xấu/ });
    expect(card).toHaveTextContent('NPL_RATIO');
    expect(
      screen.queryByRole('button', { name: /Chi phí rủi ro tín dụng/ }),
    ).not.toBeInTheDocument();
    fireEvent.click(card);
    expect(navigate).toHaveBeenCalledWith('data', 'METRIC', 'metric-npl-ratio');
  });
});
