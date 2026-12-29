import { holds, type AreaId, type RailGroup, type Requires } from './components/shell/areas';

export { AREAS } from './components/shell/areas';

/*
 * The sidebar of each app (spec §5): sections of pages, drawn on every page of the app.
 * Page ids are upper-case internally and lower-case in the URL (/agents/runs ↔ RUNS);
 * routes.tsx maps every id below to a screen.
 */
export const AREA_RAILS: Partial<Record<AreaId, RailGroup[]>> = {
  agents: [
    {
      label: 'Xây dựng',
      items: [
        { id: 'TEAM', label: 'Agents', icon: 'agent' },
        { id: 'BUILDER', label: 'Prompt → Agent', icon: 'sparkles' },
        { id: 'HUB', label: 'Agent Hub', icon: 'layers' },
        { id: 'TOOLS', label: 'Tools', icon: 'plug' },
        { id: 'SKILLS', label: 'Skills', icon: 'layers' },
        { id: 'SKILL_SUGGESTIONS', label: 'Đề xuất kỹ năng', icon: 'bookmark' },
      ],
    },
    {
      label: 'Phối hợp & chất lượng',
      items: [
        { id: 'ORCHESTRATION', label: 'Agent → Agent', icon: 'stream' },
        { id: 'RUNS', label: 'Lượt chạy', icon: 'play' },
        { id: 'EVALUATE', label: 'Agent Review', icon: 'approve' },
        { id: 'SKILL_VERSIONS', label: 'Kỹ năng chờ duyệt', icon: 'clock' },
        { id: 'OPERATIONS', label: 'Vận hành', icon: 'sliders' },
      ],
    },
  ],
  analyst: [
    {
      label: 'Hỏi',
      items: [
        { id: 'ASK', label: 'Agent Chat', icon: 'chat' },
        { id: 'SESSIONS', label: 'Phiên làm việc', icon: 'message' },
      ],
    },
    {
      label: 'Phân tích',
      items: [
        { id: 'DASHBOARD', label: 'Dashboard', icon: 'chart' },
        { id: 'EXPLORE', label: 'Khám phá', icon: 'search' },
        { id: 'FORECAST', label: 'Dự báo', icon: 'trending-up' },
      ],
    },
    {
      label: 'Theo dõi & báo cáo',
      items: [
        { id: 'WATCH', label: 'Theo dõi', icon: 'eye' },
        { id: 'ALERTS', label: 'Cảnh báo', icon: 'alert' },
        { id: 'REPORTS', label: 'Báo cáo định kỳ', icon: 'calendar' },
        { id: 'DIGEST', label: 'Bản tin', icon: 'mail' },
      ],
    },
  ],
  data: [
    {
      label: 'Nguồn',
      items: [
        { id: 'SOURCES', label: 'Nguồn dữ liệu', icon: 'database', requires: 'admin_data' },
        { id: 'CONNECTIONS', label: 'Kết nối', icon: 'plug', requires: 'admin_data' },
        { id: 'CRAWL', label: 'Thu thập ngoài', icon: 'globe' },
        { id: 'UPLOAD', label: 'Tải tệp', icon: 'upload' },
        { id: 'JOBS', label: 'Lượt nạp', icon: 'refresh', requires: 'admin_data' },
      ],
    },
    {
      label: 'Tài liệu',
      items: [
        { id: 'COLLECTIONS', label: 'Thư viện', icon: 'folder' },
        { id: 'DOC_QUALITY', label: 'Hàng đợi chất lượng', icon: 'check' },
        {
          id: 'DOC_HEALTH',
          label: 'Sức khỏe kho tài liệu',
          icon: 'shield',
          requires: 'admin_data',
        },
        { id: 'EXTRACTION_SCHEMAS', label: 'Schema trích xuất', icon: 'sheet' },
      ],
    },
    {
      label: 'Ngữ nghĩa',
      items: [
        { id: 'ENTITIES', label: 'Semantic models', icon: 'directory' },
        { id: 'METRIC_CATALOG', label: 'Chỉ số', icon: 'trending-up' },
        { id: 'GLOSSARY', label: 'Thuật ngữ', icon: 'file' },
        { id: 'DATA_ELEMENTS', label: 'Chuẩn kiểu dữ liệu', icon: 'sheet' },
        { id: 'BUSINESS_CONDITIONS', label: 'Hạn định', icon: 'filter' },
        { id: 'KNOWLEDGE', label: 'Tri thức', icon: 'bookmark' },
        { id: 'EXAMPLES', label: 'Câu hỏi mẫu', icon: 'info' },
      ],
    },
    {
      label: 'Chuẩn bị',
      items: [
        { id: 'SQL', label: 'SQL', icon: 'table' },
        { id: 'PIPELINES', label: 'Pipelines', icon: 'stream' },
        { id: 'DATA_MARTS', label: 'Data mart', icon: 'server' },
        { id: 'DATA_PRODUCTS', label: 'Data products', icon: 'layers' },
        { id: 'QUALITY', label: 'Quy tắc chất lượng', icon: 'approve' },
        { id: 'LINEAGE', label: 'Lineage', icon: 'lineage' },
        { id: 'WRITEBACK', label: 'Ghi ngược', icon: 'rollback', requires: 'writeback' },
      ],
    },
    {
      label: 'Kỳ chốt',
      items: [{ id: 'PERIOD', label: 'Kỳ chốt', icon: 'calendar' }],
    },
  ],
  account: [
    {
      label: 'Cá nhân',
      items: [
        { id: 'PROFILE', label: 'Hồ sơ', icon: 'users' },
        { id: 'NOTIFICATIONS', label: 'Thông báo', icon: 'bell' },
        { id: 'RULES', label: 'Quy tắc tự trả lời', icon: 'approve' },
        { id: 'SHORTCUTS', label: 'Phím tắt', icon: 'key' },
      ],
    },
  ],
  admin: [
    {
      label: 'Người & quyền',
      items: [
        // GET /v1/admin/users is admin's; Data Space, policies and access requests answer any
        // member their own share, so a steward still reaches them here.
        { id: 'USERS', label: 'Người dùng & vai trò', icon: 'users', requires: 'admin' },
        { id: 'DATA_SPACES', label: 'Data Space', icon: 'database' },
        { id: 'POLICIES', label: 'Chính sách dữ liệu', icon: 'lock', requires: 'ask' },
        { id: 'ACCESS_REQUESTS', label: 'Yêu cầu quyền', icon: 'key' },
      ],
    },
    {
      label: 'Hệ thống',
      // Models, integrations and health are admin's (GET /v1/admin/*); compliance comes for the
      // model routing log (GET /v1/admin/model-route-decisions), a tab of Mô hình AI.
      items: [{ id: 'SYSTEM', label: 'Hệ thống', icon: 'cpu', requires: ['admin', 'compliance'] }],
    },
    {
      label: 'Tuân thủ',
      items: [
        // Separation of duties: the org admin holds `admin` only, so the audit log (audit_read)
        // and data-subject requests (compliance) are offered to the roles that may read them.
        { id: 'AUDIT', label: 'Kiểm toán', icon: 'eye', requires: 'audit_read' },
        { id: 'PRIVACY', label: 'Quyền riêng tư', icon: 'shield', requires: 'compliance' },
      ],
    },
  ],
};

export type Surface = 'ask' | 'prepare';

/** Whoever prepares data (admin_data, admin, compliance) sees every page; the rest ask. */
export function viewerOf(held: ReadonlySet<string>): {
  capabilities: string[];
  canPrepare: boolean;
  surface: Surface;
} {
  const canPrepare = held.has('admin_data') || held.has('admin') || held.has('compliance');
  return { capabilities: [...held], canPrepare, surface: canPrepare ? 'prepare' : 'ask' };
}

const ASKER_ANALYSIS_HIDDEN = new Set(['DASHBOARD', 'EXPLORE', 'FORECAST', 'ALERTS', 'REPORTS']);
// An asker sees in Dữ liệu what they saw before the sidebar grew: every page since listed is a preparer's.
const ASKER_DATA_HIDDEN = new Set([
  'CONNECTIONS',
  'CRAWL',
  'JOBS',
  'DOC_QUALITY',
  'DOC_HEALTH',
  'EXTRACTION_SCHEMAS',
  'ENTITIES',
  'METRIC_CATALOG',
  'GLOSSARY',
  'DATA_ELEMENTS',
  'BUSINESS_CONDITIONS',
  'KNOWLEDGE',
  'EXAMPLES',
  'SQL',
  'PIPELINES',
  'DATA_MARTS',
  'DATA_PRODUCTS',
  'QUALITY',
  'LINEAGE',
  'WRITEBACK',
  'PERIOD',
]);

/** The rail the shell draws. Someone who only asks sees a short list; whoever prepares data
 *  (admin_data, admin, compliance) sees every page, and capabilities still hide what they lack. */
export function visibleRails(area: AreaId, surface: Surface): RailGroup[] | undefined {
  const groups = AREA_RAILS[area];
  if (!groups) return undefined;
  const hidden = (id: string) => {
    if (surface === 'prepare') return false;
    if (area === 'analyst') return ASKER_ANALYSIS_HIDDEN.has(id);
    if (area === 'data') return ASKER_DATA_HIDDEN.has(id);
    return false;
  };
  const next = groups
    .map((group) => ({ ...group, items: group.items.filter((item) => !hidden(item.id)) }))
    .filter((group) => group.items.length > 0);
  return next.length > 0 ? next : undefined;
}

/** Areas that open on their own full-width page rather than on a sidebar page. */
export const AREA_LANDING: ReadonlySet<AreaId> = new Set(['home']);

/**
 * The page an app opens on: the first sidebar item the viewer sees (undefined = the area's
 * landing). Without `capabilities` none is checked, so the first item of the surface.
 */
export function firstPageOf(
  area: AreaId,
  surface: Surface = 'prepare',
  capabilities?: string[],
): string | undefined {
  if (AREA_LANDING.has(area)) return undefined;
  const groups = visibleRails(area, surface);
  return (capabilities ? railFor(groups, capabilities) : groups)?.[0]?.items[0]?.id;
}

/** Detail pages that live under a rail item: /agents/run/<id> keeps "Lượt chạy" selected. */
export const RAIL_PARENT: Partial<Record<AreaId, Record<string, string>>> = {
  agents: {
    RUN: 'RUNS',
    AGENT: 'TEAM',
    STUDIO: 'TEAM',
    SKILL_EDITOR: 'SKILLS',
    SKILL_RUN: 'SKILLS',
    SKILL_FROM_SESSION: 'SKILLS',
    SKILL_TESTS: 'SKILL_VERSIONS',
  },
  analyst: {
    REPORT: 'SESSIONS',
    ARTIFACT: 'ASK',
    FORECAST_JOB: 'SESSIONS',
    FORECAST_STUDIO: 'FORECAST',
    FORECAST_MODEL: 'FORECAST',
    FORECAST_MODEL_NEW: 'FORECAST',
    FORECAST_LEDGER: 'FORECAST',
    CONVERSATIONS: 'ASK',
    RECEIPT: 'ASK',
    DOC_ASK: 'ASK',
    WATCH_NEW: 'WATCH',
  },
  data: {
    SOURCE: 'SOURCES',
    TABLE: 'SOURCES',
    CONNECT: 'SOURCES',
    DRIFT: 'SOURCES',
    ERRORS: 'SOURCES',
    EXPLORE: 'SOURCES',
    CONNECT_API: 'SOURCES',
    CONNECTION_SETUP: 'CONNECTIONS',
    JOB_NEW: 'JOBS',
    CRAWL_NEW: 'CRAWL',
    CRAWL_SOURCE: 'CRAWL',
    CRAWL_DRIFT: 'CRAWL',
    CRAWL_RUN: 'CRAWL',
    CRAWL_MERGE: 'CRAWL',
    COLLECTION: 'COLLECTIONS',
    DOCUMENTS: 'COLLECTIONS',
    DOCUMENT: 'COLLECTIONS',
    DOC_VALIDITY: 'COLLECTIONS',
    PIPELINE: 'PIPELINES',
    PIPELINE_SAVE: 'PIPELINES',
    DATA_MART: 'DATA_MARTS',
    RETRO: 'PERIOD',
    COMPARE: 'PERIOD',
    CATALOG: 'METRIC_CATALOG',
    METRIC: 'METRIC_CATALOG',
    AUTHORITY: 'METRIC_CATALOG',
    RULE: 'METRIC_CATALOG',
    KNOWLEDGE_REVIEW: 'METRIC_CATALOG',
    CONTEXT_EVAL: 'METRIC_CATALOG',
    ANSWER_PRODUCTS: 'METRIC_CATALOG',
    ERROR_BOOK: 'METRIC_CATALOG',
    FEEDBACK: 'METRIC_CATALOG',
  },
  admin: {
    DATA_SPACE_NEW: 'DATA_SPACES',
    DATA_SPACE_SETUP: 'DATA_SPACES',
    PERMISSION_COMPARE: 'DATA_SPACES',
    MODELS: 'SYSTEM',
    INTEGRATIONS: 'SYSTEM',
    MONITORING: 'SYSTEM',
  },
  account: { CHANNEL_RULES: 'NOTIFICATIONS' },
};

/** The rail item a page highlights: itself, or the item its detail page belongs to. */
export const railItemOf = (area: AreaId, page: string | undefined): string | undefined =>
  page ? (RAIL_PARENT[area]?.[page] ?? page) : page;

/** Whether `page` of `area` sits in the area's rail, itself or through its parent (and so draws it). */
export const isRailPage = (area: AreaId, page: string | undefined): boolean => {
  const item = railItemOf(area, page);
  return Boolean(
    item && AREA_RAILS[area]?.some((group) => group.items.some((entry) => entry.id === item)),
  );
};

/** Pages that left the rail, listed on the door they now belong to. */
type DoorLink = { id: string; label: string; requires?: Requires };

export const DOOR_LINKS: Partial<Record<AreaId, Record<string, DoorLink[]>>> = {
  data: {
    SOURCES: [
      { id: 'DRIFT', label: 'Lệch cấu trúc' },
      { id: 'ERRORS', label: 'Bản ghi lỗi' },
    ],
    COLLECTIONS: [{ id: 'DOC_VALIDITY', label: 'Hiệu lực văn bản' }],
    METRIC_CATALOG: [
      { id: 'CATALOG', label: 'Danh mục' },
      { id: 'AUTHORITY', label: 'Thẩm quyền nguồn' },
      { id: 'RULE', label: 'Quy tắc từ quyết định' },
      { id: 'KNOWLEDGE_REVIEW', label: 'Rà soát tri thức' },
      { id: 'CONTEXT_EVAL', label: 'Đánh giá lớp ngữ cảnh' },
      { id: 'ANSWER_PRODUCTS', label: 'Data product' },
      { id: 'ERROR_BOOK', label: 'Error Book' },
      { id: 'FEEDBACK', label: 'Phản hồi câu trả lời', requires: 'approve' },
    ],
    PERIOD: [
      { id: 'RETRO', label: 'Thay đổi hồi tố' },
      { id: 'COMPARE', label: 'So sánh bản' },
    ],
  },
  admin: {
    SYSTEM: [
      { id: 'MODELS', label: 'Mô hình AI', requires: ['admin', 'compliance'] },
      { id: 'INTEGRATIONS', label: 'Tích hợp', requires: 'admin' },
      { id: 'MONITORING', label: 'Giám sát hệ thống', requires: 'admin' },
    ],
  },
};

/** The sibling pages of the door `page` belongs to, minus any the viewer may not open. */
export function doorLinksFor(
  area: AreaId,
  page: string | undefined,
  capabilities: string[],
): DoorLink[] {
  const door = railItemOf(area, page);
  if (!door) return [];
  const held = new Set(capabilities);
  return (DOOR_LINKS[area]?.[door] ?? []).filter((link) => holds(held, link.requires));
}

/**
 * The rail groups the viewer may see: items needing a capability they lack are left out.
 * Capabilities are A1.2's (`admin`, `compliance`, …): GET /v1/me's organisation-wide ones plus
 * what the chosen Data Space adds. The rail only hides links; the API still refuses on its own.
 */
export function railFor(
  groups: RailGroup[] | undefined,
  capabilities: string[],
): RailGroup[] | undefined {
  if (!groups) return undefined;
  const held = new Set(capabilities);
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => holds(held, item.requires)),
    }))
    .filter((group) => group.items.length > 0);
}
