/**
 * Trung tâm thông báo against the v1 mock: grouping by day, the category filter, opening a row
 * (drops its unread outline, leads to the resource) and the channel summary from the user's preferences.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AppNotification } from '../../lib/v1/notifications';
import { notificationPreferencesFixture, prefsWire } from '../../mocks/adminPlatform';
import { createNotificationHandlers } from '../../mocks/notifications';
import { inboxFixture } from '../../mocks/fixtures';
import { requestHref } from '../inbox/subjectRoute';
import { NotificationDrawer } from './NotificationDrawer';
import backendLinks from './backendLinks.json';
import { dayGroupOf, routeOf } from './notificationRoute';

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() =>
  server.resetHandlers(
    ...createNotificationHandlers(),
    http.get('*/v1/me/notification-prefs', () =>
      HttpResponse.json(prefsWire(notificationPreferencesFixture())),
    ),
  ),
);
afterAll(() => server.close());

const drawer = (props: Partial<Parameters<typeof NotificationDrawer>[0]> = {}) =>
  render(<NotificationDrawer open onClose={() => {}} onOpenTarget={() => {}} {...props} />);

describe('NotificationDrawer', () => {
  it('groups the feed by day and outlines what is unread', async () => {
    drawer();
    const dialog = screen.getByRole('dialog', { name: 'Thông báo' });
    expect(await within(dialog).findByText('Hôm nay')).toBeInTheDocument();
    expect(within(dialog).getByText('Hôm qua')).toBeInTheDocument();
    expect(within(dialog).getAllByText('Chưa đọc:', { exact: false })).toHaveLength(2);
    expect(within(dialog).getByRole('radio', { name: 'Chờ bạn · 3' })).toBeInTheDocument();
  });

  it('filters by category', async () => {
    drawer();
    await screen.findByText('Hôm nay');
    fireEvent.click(screen.getByRole('radio', { name: 'Hệ thống' }));
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
    expect(screen.getByText(/mất kết nối DWH/)).toBeInTheDocument();
  });

  it('opening a row drops its unread outline and leads to its resource', async () => {
    const onOpenTarget = vi.fn();
    const onClose = vi.fn();
    drawer({ onOpenTarget, onClose });
    fireEvent.click(await screen.findByRole('button', { name: /duyệt 214 khoản vay/ }));
    expect(onClose).toHaveBeenCalled();
    expect(onOpenTarget).toHaveBeenCalledWith({
      area: 'home',
      query: { request: 'hitl-adjust-214' },
    });
  });

  it('closes on Esc and shows where each kind is delivered', async () => {
    const onClose = vi.fn();
    drawer({ onClose });
    expect(await screen.findByText('Kênh nhận')).toBeInTheDocument();
    expect(screen.getByText('Agent cần tôi quyết định').nextSibling).toHaveTextContent(
      'trong ứng dụng + Teams + Email',
    );
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });
});

describe('the bell tabs', () => {
  const pending = (id: string, subject: { kind: string; id: string } | null = null) => ({
    ...inboxFixture()[0],
    id,
    title: `Việc ${id}`,
    subject_kind: subject?.kind ?? null,
    subject_id: subject?.id ?? null,
  });

  it('has tabs Thông báo, Chờ bạn, Đã xử lý', async () => {
    drawer();
    const tabs = within(await screen.findByRole('tablist', { name: 'Ngăn thông báo' }));
    expect(tabs.getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Thông báo',
      expect.stringMatching(/^Chờ bạn/),
      'Đã xử lý',
    ]);
  });

  it('opens on the tab it is given', async () => {
    drawer({ tab: 'pending' });
    expect(await screen.findByRole('tab', { name: /Chờ bạn/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });

  it('a Chờ bạn row opens requestHref(row)', async () => {
    const row = pending('r1', { kind: 'metric', id: 'm-9' });
    server.use(
      http.get('*/v1/inbox', () => HttpResponse.json({ items: [row], next_page_token: '' })),
    );
    const onOpenTarget = vi.fn();
    const onClose = vi.fn();
    drawer({ onOpenTarget, onClose });
    fireEvent.click(await screen.findByRole('tab', { name: /Chờ bạn/ }));
    fireEvent.click(await screen.findByRole('button', { name: /Việc r1/ }));
    expect(onClose).toHaveBeenCalled();
    expect(onOpenTarget).toHaveBeenCalledWith({
      area: 'data',
      page: 'METRIC',
      id: 'm-9',
      query: { request: 'r1' },
    });
  });

  it('a report_publish request opens analyst/REPORTS', () => {
    const { href } = requestHref({
      id: 'r2',
      subject_kind: 'report_schedule',
      subject_id: 'sched-1',
    });
    expect(href).toMatch(/^\/analyst\/reports\/sched-1\?request=r2$/i);
  });
});

describe('notification routing', () => {
  const item = (link: string | null, request: string | null = null): AppNotification => ({
    id: 'n',
    category: 'agent',
    text: '',
    icon: 'check',
    created_at: '2026-10-10T08:00:00+07:00',
    read_at: null,
    request,
    link,
  });

  it('opens the request of a needs-you row, else the app page its link names', () => {
    expect(routeOf(item('/data/source/s1', 'x'))).toEqual({
      area: 'home',
      query: { request: 'x' },
    });
    expect(routeOf(item('/data/source/s1'))).toEqual({ area: 'data', page: 'SOURCE', id: 's1' });
    expect(routeOf(item('/analysis/alerts/a1'))).toEqual({
      area: 'analyst',
      page: 'ALERTS',
      id: 'a1',
    });
    expect(routeOf(item('/home?inbox=open'))).toMatchObject({
      area: 'home',
      query: { inbox: 'open' },
    });
  });

  it.each([null, '', '/data/no_such_page/1', '/nowhere/x', 'https://evil.example/data/source/1'])(
    'a row whose link is %s only informs',
    (link) => expect(routeOf(item(link))).toBeNull(),
  );

  it.each(backendLinks)('the backend link %s opens a page of the app', (template) => {
    const route = routeOf(item(template.replaceAll('<id>', 'id-1')));
    expect(route).not.toBeNull();
    if (template.split('?')[0].includes('<id>')) expect(route?.id).toBe('id-1');
  });

  it('names the day relative to now', () => {
    const now = new Date(2026, 9, 10, 9, 0);
    expect(dayGroupOf(new Date(2026, 9, 10, 1, 0).toISOString(), now)).toBe('Hôm nay');
    expect(dayGroupOf(new Date(2026, 9, 9, 23, 0).toISOString(), now)).toBe('Hôm qua');
    expect(dayGroupOf(new Date(2026, 9, 3, 12, 0).toISOString(), now)).toBe('03/10');
  });
});
