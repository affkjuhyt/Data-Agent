import { http, HttpResponse } from 'msw';
import type { AppNotification, NotificationWire } from '../lib/v1/notifications';

/*
 * The notification feed of "Trung tâm thông báo" (2072:3821), timed relative to now so the
 * Hôm nay / Hôm qua groups always hold the rows the design shows.
 */
function at(daysAgo: number, hour: number, minute: number): string {
  const d = new Date();
  d.setDate(d.getDate() - daysAgo);
  d.setHours(hour, minute, 0, 0);
  return d.toISOString();
}

function notificationsFixture(): AppNotification[] {
  return [
    {
      id: 'ntf-adjust-214',
      category: 'needs_you',
      text: 'Agent Đối soát cần bạn duyệt 214 khoản vay',
      icon: 'approve',
      created_at: at(0, 9, 48),
      read_at: null,
      request: 'hitl-adjust-214',
      link: '/home?inbox=open',
    },
    {
      id: 'ntf-npl-definition',
      category: 'needs_you',
      text: 'Agent Phân tích hỏi định nghĩa “nợ xấu”',
      icon: 'alert',
      created_at: at(0, 9, 52),
      read_at: null,
      request: 'hitl-npl-definition',
      link: '/home?inbox=open',
    },
    {
      id: 'ntf-bulletin-41',
      category: 'agent',
      text: 'Bản tin rủi ro tuần 41 đã gửi tới 32 người',
      icon: 'check',
      created_at: at(0, 7, 0),
      read_at: at(0, 7, 5),
      request: null,
      link: null,
    },
    {
      id: 'ntf-dq-paused',
      category: 'system',
      text: 'Agent Chất lượng dữ liệu tạm dừng · mất kết nối DWH',
      icon: 'alert',
      created_at: at(0, 2, 40),
      read_at: at(0, 8, 0),
      request: null,
      link: '/agents/run/run-409',
    },
    {
      id: 'ntf-skill-provision',
      category: 'agent',
      text: 'Agent đề xuất kỹ năng mới “Kiểm tra trích lập dự phòng”',
      icon: 'agent',
      created_at: at(1, 16, 20),
      read_at: at(1, 17, 0),
      request: null,
      link: null,
    },
    {
      id: 'ntf-npl-v5',
      category: 'needs_you',
      text: 'NPL_RATIO v5 (nháp) sẵn sàng để xem',
      icon: 'layers',
      created_at: at(1, 15, 5),
      read_at: at(1, 15, 30),
      request: 'hitl-npl-v5',
      link: '/home?inbox=open',
    },
  ];
}

export function createNotificationHandlers() {
  const notifications = notificationsFixture();
  return [
    // NotificationView as the api sends it, with the screen's fields alongside.
    http.get('*/v1/me/notifications', () =>
      HttpResponse.json({
        items: [...notifications]
          .sort((a, b) => b.created_at.localeCompare(a.created_at))
          .map(
            (n): NotificationWire => ({
              ...n,
              kind: n.category === 'needs_you' ? 'hitl' : 'system',
              title: n.text,
              body: null,
              priority: 'normal',
              source_ref: n.request,
              data_space_id: null,
              batched_into: null,
            }),
          ),
        next_page_token: '',
      }),
    ),
  ];
}
