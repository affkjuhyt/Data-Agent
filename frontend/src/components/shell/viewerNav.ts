import type { IconName } from '../../design-system/Icon';
import { railItemOf, type Surface } from '../../constants';
import type { AreaId } from './areas';

/** One door in the viewer sidebar. `page` omitted opens the area landing. */
export interface ShellDoor {
  id: string;
  label: string;
  area: AreaId;
  page?: string;
  icon: IconName;
  /** Section heading above the door. Consecutive doors with the same group share one heading. */
  group?: string;
}

/** What an asker sees. Ghim is the certified-metric list; Của tôi is their sessions. */
export const ASK_DOORS: ShellDoor[] = [
  { id: 'ask', label: 'Hỏi', area: 'analysis', page: 'ASK', icon: 'chat' },
  { id: 'pinned', label: 'Ghim', area: 'analysis', page: 'DASHBOARD', icon: 'bookmark' },
  { id: 'mine', label: 'Của tôi', area: 'analysis', page: 'SESSIONS', icon: 'users' },
  { id: 'digest', label: 'Bản tin', area: 'analysis', page: 'DIGEST', icon: 'file' },
];

/**
 * What Dữ liệu swaps the sidebar to. One door per data rail item, plus Khám phá
 * (the dataset explore). Detail screens stay under their parent. ⌘K still opens the rest.
 */
export const PREPARE_DOORS: ShellDoor[] = [
  { id: 'sources', label: 'Nguồn', area: 'data', page: 'SOURCES', icon: 'database', group: 'Kết nối' },
  { id: 'files', label: 'Tệp', area: 'data', page: 'UPLOAD', icon: 'upload', group: 'Kết nối' },
  {
    id: 'documents',
    label: 'Tài liệu',
    area: 'data',
    page: 'COLLECTIONS',
    icon: 'folder',
    group: 'Kết nối',
  },
  {
    id: 'metrics',
    label: 'Chỉ số',
    area: 'data',
    page: 'METRIC_CATALOG',
    icon: 'chart',
    group: 'Mô hình',
  },
  { id: 'sql', label: 'SQL', area: 'data', page: 'SQL', icon: 'table', group: 'Mô hình' },
  { id: 'period', label: 'Kỳ chốt', area: 'data', page: 'PERIOD', icon: 'calendar', group: 'Mô hình' },
  {
    id: 'explore',
    label: 'Khám phá',
    area: 'analysis',
    page: 'EXPLORE',
    icon: 'sliders',
    group: 'Mô hình',
  },
  { id: 'needs', label: 'Cần bạn', area: 'needs-you', icon: 'approve', group: 'Duyệt' },
];

const ASK_BY_PAGE: Record<string, string> = {
  ASK: 'ask',
  RECEIPT: 'ask',
  DOC_ASK: 'ask',
  DASHBOARD: 'pinned',
  SESSIONS: 'mine',
  REPORT: 'mine',
  ARTIFACT: 'mine',
  WATCH: 'pinned',
  WATCH_NEW: 'pinned',
  ALERTS: 'pinned',
  DIGEST: 'digest',
};

const PREPARE_BY_PARENT: Record<string, string> = {
  SOURCES: 'sources',
  UPLOAD: 'files',
  METRIC_CATALOG: 'metrics',
  COLLECTIONS: 'documents',
  SQL: 'sql',
  PERIOD: 'period',
  EXPLORE: 'explore',
};

/** The sidebar door the open page belongs to, if it belongs to one. */
export function doorId(
  surface: Surface,
  area: AreaId,
  page: string | undefined,
): string | undefined {
  if (surface === 'prepare') {
    if (area === 'needs-you') return 'needs';
    if (area === 'data') {
      const parent = railItemOf(area, page) ?? page;
      return parent ? PREPARE_BY_PARENT[parent] : undefined;
    }
    if (area === 'analysis' && (railItemOf(area, page) ?? page) === 'EXPLORE') return 'explore';
    return undefined;
  }
  if (area !== 'analysis') return undefined;
  if (!page) return 'ask';
  const parent = railItemOf(area, page) ?? page;
  return ASK_BY_PAGE[parent];
}

/**
 * Which mode a route belongs to for a steward. Routes outside both modes (admin, agents)
 * return undefined so the chosen mode stays put.
 */
export function surfaceOfRoute(area: AreaId, page: string | undefined): Surface | undefined {
  if (area === 'needs-you' || area === 'data') return 'prepare';
  if (area !== 'analysis') return undefined;
  const parent = railItemOf(area, page) ?? page;
  if (parent === 'EXPLORE') return 'prepare';
  if (!page || ASK_BY_PAGE[parent]) return 'ask';
  return undefined;
}

export function doorsFor(surface: Surface): ShellDoor[] {
  return surface === 'prepare' ? PREPARE_DOORS : ASK_DOORS;
}
