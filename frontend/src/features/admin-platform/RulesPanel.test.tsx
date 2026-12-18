import { render, screen } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { AREA_RAILS } from '../../constants';
import { createHandlers } from '../../mocks/handlers';
import { screenOf } from '../../routes';
import type { BehaviorPolicy } from '../../lib/v1/types';
import { RulesPanel } from './RulesPanel';
import RulesPage from './RulesPage';

const rule = (id: string, applied: number | null): BehaviorPolicy => ({
  id,
  scope: 'user',
  kind: 'auto_handle',
  description: `Quy tắc ${id}`,
  origin: 'hitl',
  status: 'active',
  applied_this_week: applied,
});

const state = (items: BehaviorPolicy[]) => ({
  data: { items, next_page_token: '' },
  error: undefined,
  loading: false,
  reload: () => {},
});

describe('RulesPanel', () => {
  it('counts the rules, not handled requests, while the api does not count their uses', () => {
    render(<RulesPanel rules={state([rule('a', null), rule('b', null)])} />);
    expect(screen.getByText('2 quy tắc')).toBeInTheDocument();
    expect(screen.queryByText(/việc$/)).toBeNull();
    expect(screen.queryByText(/lần$/)).toBeNull();
  });

  it('adds up what the rules handled this week when it is counted', () => {
    render(<RulesPanel rules={state([rule('a', 3), rule('b', 1)])} />);
    expect(screen.getByText('4 việc')).toBeInTheDocument();
    expect(screen.getByText('3 lần')).toBeInTheDocument();
  });
});

describe('account/RULES', () => {
  const server = setupServer();
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => server.resetHandlers(...createHandlers()));
  afterAll(() => server.close());

  it('is a routed page with a rail entry, named "Quy tắc tự trả lời"', () => {
    expect(screenOf('account', 'RULES')).toBeDefined();
    const items = AREA_RAILS.account?.flatMap((group) => group.items) ?? [];
    expect(items).toContainEqual(
      expect.objectContaining({ id: 'RULES', label: 'Quy tắc tự trả lời' }),
    );
  });

  it('renders the rules panel', async () => {
    render(<RulesPage />);
    expect(
      await screen.findByRole('complementary', { name: 'Quy tắc của bạn' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('Agent hỏi bạn khi nào?')).toBeInTheDocument();
  });
});
