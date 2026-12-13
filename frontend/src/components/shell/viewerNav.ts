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
}

/** What an asker sees. Ghim is the certified-metric list; Của tôi is their sessions. */
export const ASK_DOORS: ShellDoor[] = [
  { id: 'ask', label: 'Hỏi', area: 'analysis', page: 'ASK', icon: 'chat' },
  { id: 'pinned', label: 'Ghim', area: 'analysis', page: 'DASHBOARD', icon: 'bookmark' },
  { id: 'mine', label: 'Của tôi', area: 'analysis', page: 'SESSIONS', icon: 'users' },
  { id: 'digest', label: 'Bản tin', area: 'analysis', page: 'DIGEST', icon: 'file' },
];

/** What Chuẩn bị swaps the sidebar to. The other steward pages stay in ⌘K. */
export const PREPARE_DOORS: ShellDoor[] = [
  { id: 'sources', label: 'Nguồn', area: 'data', page: 'SOURCES', icon: 'database' },
  { id: 'metrics', label: 'Chỉ số', area: 'data', page: 'METRIC_CATALOG', icon: 'chart' },
  { id: 'documents', label: 'Tài liệu', area: 'data', page: 'COLLECTIONS', icon: 'folder' },
  { id: 'pipeline', label: 'Pipeline', area: 'data', page: 'SQL', icon: 'layers' },
  { id: 'needs', label: 'Cần bạn', area: 'needs-you', icon: 'approve' },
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
  UPLOAD: 'sources',
  METRIC_CATALOG: 'metrics',
  COLLECTIONS: 'documents',
  SQL: 'pipeline',
};

/** The sidebar door the open page belongs to, if it belongs to one. */
export function doorId(
  surface: Surface,
  area: AreaId,
  page: string | undefined,
): string | undefined {
  if (surface === 'prepare') {
    if (area === 'needs-you') return 'needs';
    if (area !== 'data') return undefined;
    const parent = railItemOf(area, page) ?? page;
    return parent ? PREPARE_BY_PARENT[parent] : undefined;
  }
  if (area !== 'analysis') return undefined;
  if (!page) return 'ask';
  const parent = railItemOf(area, page) ?? page;
  return ASK_BY_PAGE[parent];
}

export function doorsFor(surface: Surface): ShellDoor[] {
  return surface === 'prepare' ? PREPARE_DOORS : ASK_DOORS;
}
