import { formatNumber, formatTime } from '../../lib/formatVN';

/** dd/MM, as the P11 tables write expiry dates ("31/12"). */
export function dayMonth(value: string | null | undefined): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '—';
  return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** "06:00" for a sync time. */
export const clock = (value: string | null | undefined) => (value ? formatTime(value) : '—');

/** Calendar days from `now` to `value`: 0 = today, negative when past. */
export function daysUntil(value: string, now: Date = new Date()): number {
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  return Math.round((day(new Date(value)) - day(now)) / 86_400_000);
}

/**
 * How many calendar days before an access-request grant ends the person is reminded.
 * 24/10 for a grant that ends 31/10 (AC-11-07-07). The day after valid_until the
 * membership no longer counts (identity.still_valid), so a new question is refused.
 */
export const RENEWAL_LEAD_DAYS = 7;

export type GrantNotice = { kind: 'renew' | 'revoked'; text: string };

/** Reminder or revocation for a grant that came from an access request. Other sources stay quiet. */
export function accessGrantNotice(
  validUntil: string | null | undefined,
  source: string,
  now: Date = new Date(),
): GrantNotice | null {
  if (source !== 'access_request' || !validUntil) return null;
  const left = daysUntil(validUntil, now);
  if (left < 0) {
    return {
      kind: 'revoked',
      text: `Đã hết hạn ${dayMonth(validUntil)} · quyền đã thu hồi, câu hỏi mới bị từ chối`,
    };
  }
  if (left <= RENEWAL_LEAD_DAYS) {
    return { kind: 'renew', text: `Nhắc gia hạn · hết hạn ${dayMonth(validUntil)}` };
  }
  return null;
}

/** YYYY-MM-DD in local time, for date-only fields. */
export function isoDay(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function addDays(days: number, from: Date = new Date()): Date {
  const d = new Date(from);
  d.setDate(d.getDate() + days);
  return d;
}

export const count = (n: number) => formatNumber(n);

export const EXPIRIES: { value: string; label: string }[] = [
  { value: 'none', label: 'Không' },
  { value: '30', label: '30 ngày' },
  { value: '90', label: '90 ngày' },
];
export const expiryValue = (value: string) =>
  value === 'none' ? null : isoDay(addDays(Number(value)));
