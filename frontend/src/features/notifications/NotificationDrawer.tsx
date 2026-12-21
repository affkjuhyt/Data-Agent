import { useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Drawer } from '../../design-system/Drawer';
import { EmptyState } from '../../design-system/EmptyState';
import { FilterChips } from '../../design-system/FilterChips';
import { Icon } from '../../design-system/Icon';
import { Tabs } from '../../design-system/Tabs';
import { formatTime } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  getNotificationPreferences,
  type NotificationChannel,
  type NotificationPreferences,
} from '../../lib/v1/adminPlatform';
import {
  listNotifications,
  type AppNotification,
  type NotificationCategory,
} from '../../lib/v1/notifications';
import { listInbox } from '../../lib/v1/api';
import { listResolvedThisWeek } from '../../lib/v1/inbox';
import type { HitlRequest } from '../../lib/v1/types';
import { useV1 } from '../../lib/v1/useV1';
import { RequestList } from '../inbox/RequestList';
import { ResolvedList } from '../inbox/ResolvedList';
import { requestTarget } from '../inbox/subjectRoute';
import { dayGroupOf, routeOf, type NotificationRoute } from './notificationRoute';

/*
 * "v3.1 · Chi tiết · Trung tâm thông báo" (2072:3821, UC-08-02): a 440px drawer from the right
 * on the shared Drawer, opened from the bell. Head, category filter, rows grouped by day (unread
 * ones outlined), and pinned at the bottom where each kind of notification is delivered. Esc, the
 * scrim and ✕ close it; focus returns to the bell. "Chờ bạn" lists every request pending for the
 * viewer and opens one on its object's page; "Đã xử lý" what was settled this week.
 */
type BellTab = 'feed' | 'pending' | 'resolved';
type Filter = 'all' | NotificationCategory;

const CHANNEL_LABEL: Record<NotificationChannel, string> = {
  in_app: 'trong ứng dụng',
  teams: 'Teams',
  zalo: 'Zalo',
  email: 'Email',
  digest: 'bản tổng hợp',
};

export function NotificationDrawer({
  open,
  tab = 'feed',
  onClose,
  onOpenTarget,
}: {
  open: boolean;
  /** The tab it opens on. */
  tab?: BellTab;
  onClose: () => void;
  onOpenTarget: (route: NotificationRoute) => void;
}) {
  if (!open) return null;
  return <DrawerBody key={tab} initialTab={tab} onClose={onClose} onOpenTarget={onOpenTarget} />;
}

function DrawerBody({
  initialTab,
  onClose,
  onOpenTarget,
}: {
  initialTab: BellTab;
  onClose: () => void;
  onOpenTarget: (route: NotificationRoute) => void;
}) {
  const [tab, setTab] = useState<BellTab>(initialTab);
  const preferences = useV1(['getNotificationPreferences'], getNotificationPreferences);
  return (
    <Drawer
      open
      width="md"
      title="Thông báo"
      description="Từ agent, yêu cầu HITL và hệ thống. Chọn kênh nhận cho từng loại."
      onClose={onClose}
      footer={
        tab === 'feed' &&
        preferences.data && (
          <div className="w-full">
            <ChannelSummary preferences={preferences.data} />
          </div>
        )
      }
    >
      <div className="flex flex-col gap-da-lg">
        <Tabs<BellTab>
          label="Ngăn thông báo"
          value={tab}
          onChange={setTab}
          items={[
            { value: 'feed', label: 'Thông báo' },
            { value: 'pending', label: 'Chờ bạn' },
            { value: 'resolved', label: 'Đã xử lý' },
          ]}
        />
        {tab === 'feed' && <FeedTab onClose={onClose} onOpenTarget={onOpenTarget} />}
        {tab === 'pending' && <PendingTab onClose={onClose} onOpenTarget={onOpenTarget} />}
        {tab === 'resolved' && <ResolvedTab />}
      </div>
    </Drawer>
  );
}

function PendingTab({
  onClose,
  onOpenTarget,
}: {
  onClose: () => void;
  onOpenTarget: (route: NotificationRoute) => void;
}) {
  const inbox = useV1(['listInbox', 'pending'], () => listInbox());
  const open = (request: HitlRequest) => {
    onClose();
    onOpenTarget(requestTarget(request));
  };
  return (
    <AsyncRegion
      state={inbox}
      what="việc cần bạn"
      isEmpty={(page) => page.items.length === 0}
      empty={
        <EmptyState
          icon="bell"
          title="Không có việc nào cần bạn"
          description="Khi agent cần bạn quyết định, việc hiện ở đây."
        />
      }
    >
      {(page) => <RequestList requests={page.items} onOpen={open} />}
    </AsyncRegion>
  );
}

function ResolvedTab() {
  const resolved = useV1(['listResolvedThisWeek'], listResolvedThisWeek);
  return (
    <AsyncRegion state={resolved} what="việc đã xử lý">
      {(page) => <ResolvedList items={page.items} />}
    </AsyncRegion>
  );
}

function FeedTab({
  onClose,
  onOpenTarget,
}: {
  onClose: () => void;
  onOpenTarget: (route: NotificationRoute) => void;
}) {
  const feed = useV1(['listNotifications'], listNotifications);
  const [filter, setFilter] = useState<Filter>('all');
  // Rows opened in this sitting lose their unread outline. A2 has no call that sets read_at,
  // so the server still counts them unread.
  const [readHere, setReadHere] = useState<Set<string>>(new Set());
  const open = (item: AppNotification) => {
    if (!item.read_at && !readHere.has(item.id)) setReadHere((ids) => new Set(ids).add(item.id));
    const route = routeOf(item);
    if (route) {
      onClose();
      onOpenTarget(route);
    }
  };

  const items = feed.data?.items ?? [];
  const needsYou = items.filter((n) => n.category === 'needs_you').length;

  return (
    <>
      <FilterChips<Filter>
        label="Lọc thông báo"
        value={filter}
        onChange={setFilter}
        items={[
          { value: 'all', label: 'Tất cả' },
          { value: 'needs_you', label: needsYou > 0 ? `Chờ bạn · ${needsYou}` : 'Chờ bạn' },
          { value: 'agent', label: 'Agent' },
          { value: 'system', label: 'Hệ thống' },
        ]}
      />

      <AsyncRegion
        state={feed}
        what="thông báo"
        isEmpty={(page) => page.items.every((n) => filter !== 'all' && n.category !== filter)}
        empty={
          <EmptyState
            icon="bell"
            title="Không có thông báo"
            description="Khi agent cần bạn hoặc có việc xong, thông báo hiện ở đây."
          />
        }
      >
        {(page) => (
          <NotificationGroups
            items={page.items.filter((n) => filter === 'all' || n.category === filter)}
            readHere={readHere}
            onOpen={open}
          />
        )}
      </AsyncRegion>
    </>
  );
}

function NotificationGroups({
  items,
  readHere,
  onOpen,
}: {
  items: AppNotification[];
  readHere: Set<string>;
  onOpen: (item: AppNotification) => void;
}) {
  const now = new Date();
  const groups: { label: string; items: AppNotification[] }[] = [];
  for (const item of items) {
    const label = dayGroupOf(item.created_at, now);
    const last = groups[groups.length - 1];
    if (last?.label === label) last.items.push(item);
    else groups.push({ label, items: [item] });
  }

  return (
    <>
      {groups.map((group) => (
        <section key={group.label} className="flex flex-col gap-da-lg">
          <h3 className="uppercase text-muted-foreground da-overline">{group.label}</h3>
          <ul className="flex flex-col gap-da-lg">
            {group.items.map((item) => {
              const unread = !item.read_at && !readHere.has(item.id);
              return (
                <li key={item.id}>
                  <Button
                    wrap
                    kind="ghost"
                    onClick={() => onOpen(item)}
                    className={cn(
                      'h-auto w-full items-start justify-start gap-da-md rounded-md border px-da-md py-da-sm text-left hover:bg-subtle',
                      unread ? 'border-border' : 'border-transparent',
                    )}
                  >
                    <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-full text-foreground">
                      <Icon name={item.icon} />
                    </span>
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="text-foreground da-body-small">
                        {unread && <span className="sr-only">Chưa đọc: </span>}
                        {item.text}
                      </span>
                      <span className="text-muted-foreground da-caption">
                        {formatTime(item.created_at)}
                      </span>
                    </span>
                  </Button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </>
  );
}

/** "Kênh nhận": the channels each kind of notification goes to, from the user's preferences. */
function ChannelSummary({ preferences }: { preferences: NotificationPreferences }) {
  return (
    <div className="flex flex-col gap-da-xs rounded-md border border-border p-da-md">
      <p className="text-muted-foreground da-label">Kênh nhận</p>
      <dl className="flex flex-col gap-da-xs">
        {preferences.events.map((event) => {
          const channels = (Object.keys(CHANNEL_LABEL) as NotificationChannel[]).filter(
            (channel) => event.channels[channel],
          );
          return (
            <div key={event.key} className="flex items-start gap-da-md">
              <dt className="w-[140px] shrink-0 text-muted-foreground da-caption">{event.label}</dt>
              <dd className="min-w-0 flex-1 text-foreground da-body-small">
                {channels.length > 0
                  ? channels.map((channel) => CHANNEL_LABEL[channel]).join(' + ')
                  : 'Tắt'}
              </dd>
            </div>
          );
        })}
      </dl>
    </div>
  );
}
