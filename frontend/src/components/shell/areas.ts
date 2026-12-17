/*
 * The six areas of the v3.1 navigation (Figma "IA · Kiến trúc v3", "Điều hướng v3.1",
 * approved 08/10/2026) and the secondary rail of the areas that have one.
 * URL: /<area>/<page>, both kebab-case; an area's first page is its landing.
 */
import type { IconName } from '../../design-system/Icon';

export type AreaId = 'home' | 'needs-you' | 'agents' | 'analyst' | 'data' | 'admin' | 'account';

interface AreaDef {
  id: AreaId;
  label: string;
  /** One line shown in the app switcher. */
  description?: string;
  icon?: IconName;
  /** Stays in the top bar under 1280px; the others fold into "☰". */
  pinnedOnNarrow?: boolean;
  /** Not in the top bar: Cài đặt opens from the avatar menu (Figma "Popover · Tài khoản"). */
  hidden?: boolean;
}

export const AREAS: AreaDef[] = [
  { id: 'home', label: 'Trang chủ', pinnedOnNarrow: true },
  { id: 'needs-you', label: 'Cần bạn', pinnedOnNarrow: true },
  {
    id: 'agents',
    label: 'Agents',
    description: 'Xây dựng, điều phối và đánh giá agent',
    icon: 'agent',
  },
  {
    id: 'analyst',
    label: 'Phân tích',
    description: 'Hỏi đáp, dashboard, dự báo và theo dõi',
    icon: 'chart',
  },
  {
    id: 'data',
    label: 'Dữ liệu',
    description: 'Nguồn, tài liệu, ngữ nghĩa và chuẩn bị dữ liệu',
    icon: 'database',
  },
  {
    id: 'admin',
    label: 'Quản trị',
    description: 'Người dùng, quyền, hệ thống và tuân thủ',
    icon: 'settings',
  },
  { id: 'account', label: 'Cài đặt', hidden: true },
];

export interface RailItem {
  id: string;
  label: string;
  icon?: IconName;
  /**
   * A capability the viewer must hold for the item to show (a realm role in the token, e.g.
   * "exec_vault"); hidden otherwise. Only the rail entry: the page and the API still check.
   */
  requires?: Requires;
}

/** A capability, or several of which any one will do (Hệ thống: admin, or compliance's log). */
export type Requires = string | string[];

/** Whether `held` satisfies `requires` (nothing required: yes). */
export function holds(held: ReadonlySet<string>, requires: Requires | undefined): boolean {
  if (!requires) return true;
  return (typeof requires === 'string' ? [requires] : requires).some((c) => held.has(c));
}

export interface RailGroup {
  label: string;
  items: RailItem[];
}
