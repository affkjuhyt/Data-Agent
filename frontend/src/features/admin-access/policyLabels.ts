import type { AccessPolicy } from '../../lib/v1/adminAccess';

/** The api names the missing directory attribute in English; the screen says it in Vietnamese. */
const UNKNOWN_ATTRIBUTE = /attribute\(s\) \[([^\]]+)\]/;

export function rejectedAttribute(detail: string): string | null {
  const found = UNKNOWN_ATTRIBUTE.exec(detail);
  if (!found) return null;
  const names = found[1].replace(/'/g, '');
  return `Thuộc tính ${names} không có trong danh tính. Chính sách không được lưu.`;
}

export const POLICY_KIND: Record<AccessPolicy['kind'], string> = {
  row: 'Chính sách theo dòng',
  column: 'Chính sách theo cột',
  mask: 'Che giá trị',
};

export const POLICY_STATUS: Record<
  AccessPolicy['status'],
  { tone: 'success' | 'idle' | 'neutral'; label: string }
> = {
  active: { tone: 'success', label: 'Đang bật' },
  draft: { tone: 'idle', label: 'Nháp' },
  disabled: { tone: 'neutral', label: 'Đã tắt' },
};
