import { holds, type AreaId, type RailGroup, type Requires } from './components/shell/areas';

export { AREAS } from './components/shell/areas';

/*
 * Secondary rail per area (v3.1). The rail is drawn on its pages only: an area with a landing
 * (AREA_LANDING) opens on that full-width page and shows the rail once one of its pages is open,
 * as in Figma, where "v3.1 · Phân tích" has no rail and the detail screens do.
 * Page ids are upper-case internally and lower-case in the URL (/agents/runs ↔ RUNS);
 * routes.tsx maps every id below to a screen.
 * Rail items follow the Figma rails, minus the items that have no screen yet.
 */
export const AREA_RAILS: Partial<Record<AreaId, RailGroup[]>> = {
  agents: [
    {
      label: 'Agents',
      items: [
        { id: 'TEAM', label: 'Đội agent' },
        { id: 'RUNS', label: 'Lượt chạy' },
        { id: 'EVALUATE', label: 'Đánh giá & triển khai' },
        { id: 'ORCHESTRATION', label: 'Điều phối' },
        { id: 'OPERATIONS', label: 'Vận hành' },
      ],
    },
    {
      label: 'Kỹ năng',
      items: [
        { id: 'SKILLS', label: 'Thư viện' },
        { id: 'SKILL_SUGGESTIONS', label: 'Đề xuất từ agent' },
        { id: 'SKILL_VERSIONS', label: 'Đang chờ duyệt' },
        { id: 'TOOLS', label: 'Công cụ' },
      ],
    },
  ],
  analysis: [
    {
      label: 'Phân tích',
      items: [
        { id: 'ASK', label: 'Hỏi đáp' },
        { id: 'DASHBOARD', label: 'Dashboard' },
        { id: 'EXPLORE', label: 'Khám phá' },
        // P16 Kho riêng is out of navigation: publishing a thesis answers 501 until its page
        // drafter exists (deferred, docs/blueprint/STRATEGY.md §6, PL-03); features/vault stays.
        // Hub of models + latest forecasts; create lives on the hub empty state, not the rail.
        { id: 'FORECAST', label: 'Dự báo' },
        { id: 'SESSIONS', label: 'Phiên làm việc' },
      ],
    },
    {
      label: 'Theo dõi & báo cáo',
      items: [
        { id: 'WATCH', label: 'Theo dõi' },
        { id: 'ALERTS', label: 'Cảnh báo' },
        { id: 'REPORTS', label: 'Báo cáo định kỳ' },
        { id: 'DIGEST', label: 'Bản tin' },
      ],
    },
  ],
  data: [
    {
      label: 'Cơ sở dữ liệu',
      items: [{ id: 'SOURCES', label: 'Nguồn', requires: 'admin_data' }],
    },
    {
      label: 'Tệp số',
      items: [{ id: 'UPLOAD', label: 'Tải tệp' }],
    },
    {
      label: 'Tài liệu',
      items: [{ id: 'COLLECTIONS', label: 'Bộ sưu tập' }],
    },
    {
      label: 'Trên dữ liệu đã có',
      items: [
        { id: 'SQL', label: 'SQL' },
        { id: 'METRIC_CATALOG', label: 'Chỉ số' },
        { id: 'PERIOD', label: 'Kỳ chốt' },
      ],
    },
  ],
  account: [
    {
      label: 'Cá nhân',
      items: [
        { id: 'PROFILE', label: 'Hồ sơ' },
        { id: 'NOTIFICATIONS', label: 'Thông báo' },
        { id: 'SHORTCUTS', label: 'Phím tắt' },
      ],
    },
  ],
  admin: [
    {
      label: 'Người & quyền',
      items: [
        // GET /v1/admin/users is admin's; Data Space, policies and access requests answer any
        // member their own share, so a steward still reaches them here.
        { id: 'USERS', label: 'Người dùng & vai trò', requires: 'admin' },
        { id: 'DATA_SPACES', label: 'Data Space' },
        { id: 'POLICIES', label: 'Chính sách dữ liệu', requires: 'ask' },
        { id: 'ACCESS_REQUESTS', label: 'Yêu cầu quyền' },
      ],
    },
    {
      label: 'Hệ thống',
      // Models, integrations and health are admin's (GET /v1/admin/*); compliance comes for the
      // model routing log (GET /v1/admin/model-route-decisions), a tab of Mô hình AI.
      items: [{ id: 'SYSTEM', label: 'Hệ thống', requires: ['admin', 'compliance'] }],
    },
    {
      label: 'Tuân thủ',
      items: [
        // Separation of duties: the org admin holds `admin` only, so the audit log (audit_read)
        // and data-subject requests (compliance) are offered to the roles that may read them.
        { id: 'AUDIT', label: 'Kiểm toán', requires: 'audit_read' },
        { id: 'PRIVACY', label: 'Quyền riêng tư', requires: 'compliance' },
      ],
    },
  ],
};

export type Surface = 'ask' | 'prepare';

const ASKER_ANALYSIS_HIDDEN = new Set(['DASHBOARD', 'EXPLORE', 'FORECAST', 'ALERTS', 'REPORTS']);
const ASKER_DATA_HIDDEN = new Set(['SQL', 'METRIC_CATALOG', 'PERIOD']);
const PREPARE_AGENTS = new Set(['TEAM', 'RUNS']);

/** The rail the shell draws. Askers see the four analysis doors and the three data doors.
 *  Chuẩn bị adds SQL, Chỉ số, Kỳ chốt and keeps only Đội agent and Lượt chạy. */
export function visibleRails(area: AreaId, surface: Surface): RailGroup[] | undefined {
  const groups = AREA_RAILS[area];
  if (!groups) return undefined;
  const hidden = (id: string) => {
    if (surface === 'prepare') return area === 'agents' && !PREPARE_AGENTS.has(id);
    if (area === 'analysis') return ASKER_ANALYSIS_HIDDEN.has(id);
    if (area === 'data') return ASKER_DATA_HIDDEN.has(id);
    return false;
  };
  const next = groups
    .map((group) => ({ ...group, items: group.items.filter((item) => !hidden(item.id)) }))
    .filter((group) => group.items.length > 0);
  return next.length > 0 ? next : undefined;
}

/** Areas that open on a landing page (route key SINGLE_SCREEN) rather than on a rail page. */
export const AREA_LANDING: ReadonlySet<AreaId> = new Set([
  'home',
  'needs-you',
  'analysis',
  'data',
  'admin',
]);

/** The page an area opens on: undefined = its landing; otherwise the first rail item. */
export const firstPageOf = (area: AreaId): string | undefined =>
  AREA_LANDING.has(area) ? undefined : AREA_RAILS[area]?.[0]?.items[0]?.id;

/** Detail pages that live under a rail item: /agents/run/<id> keeps "Lượt chạy" selected. */
const RAIL_PARENT: Partial<Record<AreaId, Record<string, string>>> = {
  agents: {
    RUN: 'RUNS',
    AGENT: 'TEAM',
    BUILDER: 'TEAM',
    SKILL_EDITOR: 'SKILLS',
    SKILL_RUN: 'SKILLS',
    SKILL_FROM_SESSION: 'SKILLS',
    SKILL_TESTS: 'SKILL_VERSIONS',
  },
  analysis: {
    REPORT: 'SESSIONS',
    ARTIFACT: 'SESSIONS',
    FORECAST_JOB: 'SESSIONS',
    FORECAST_STUDIO: 'FORECAST',
    FORECAST_MODEL: 'FORECAST',
    FORECAST_MODEL_NEW: 'FORECAST',
    FORECAST_LEDGER: 'FORECAST',
    RECEIPT: 'ASK',
    DOC_ASK: 'ASK',
    WATCH_NEW: 'WATCH',
  },
  data: {
    SOURCE: 'SOURCES',
    TABLE: 'SOURCES',
    CONNECT: 'SOURCES',
    JOBS: 'SOURCES',
    JOB_NEW: 'SOURCES',
    DRIFT: 'SOURCES',
    ERRORS: 'SOURCES',
    CRAWL: 'SOURCES',
    CRAWL_NEW: 'SOURCES',
    CRAWL_SOURCE: 'SOURCES',
    CRAWL_DRIFT: 'SOURCES',
    CRAWL_RUN: 'SOURCES',
    CRAWL_MERGE: 'SOURCES',
    EXPLORE: 'SOURCES',
    CONNECT_API: 'SOURCES',
    COLLECTION: 'COLLECTIONS',
    DOCUMENTS: 'COLLECTIONS',
    DOCUMENT: 'COLLECTIONS',
    DOC_QUALITY: 'COLLECTIONS',
    // RG-09: GET /v1/document-health is admin_data's, as the quality queue it opens.
    DOC_HEALTH: 'COLLECTIONS',
    DOC_VALIDITY: 'COLLECTIONS',
    EXTRACTION_SCHEMAS: 'COLLECTIONS',
    PIPELINES: 'SQL',
    PIPELINE: 'SQL',
    PIPELINE_SAVE: 'SQL',
    DATA_MARTS: 'SQL',
    DATA_MART: 'SQL',
    DATA_PRODUCTS: 'SQL',
    QUALITY: 'SQL',
    WRITEBACK: 'SQL',
    LINEAGE: 'SQL',
    RETRO: 'PERIOD',
    COMPARE: 'PERIOD',
    CATALOG: 'METRIC_CATALOG',
    ENTITIES: 'METRIC_CATALOG',
    METRIC: 'METRIC_CATALOG',
    GLOSSARY: 'METRIC_CATALOG',
    EXAMPLES: 'METRIC_CATALOG',
    KNOWLEDGE: 'METRIC_CATALOG',
    AUTHORITY: 'METRIC_CATALOG',
    RULE: 'METRIC_CATALOG',
    KNOWLEDGE_REVIEW: 'METRIC_CATALOG',
    CONTEXT_EVAL: 'METRIC_CATALOG',
    ANSWER_PRODUCTS: 'METRIC_CATALOG',
    ERROR_BOOK: 'METRIC_CATALOG',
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

const DOOR_LINKS: Partial<Record<AreaId, Record<string, DoorLink[]>>> = {
  data: {
    SOURCES: [
      { id: 'JOBS', label: 'Job nạp', requires: 'admin_data' },
      { id: 'DRIFT', label: 'Lệch cấu trúc' },
      { id: 'ERRORS', label: 'Bản ghi lỗi' },
      { id: 'CRAWL', label: 'Thu thập ngoài' },
    ],
    COLLECTIONS: [
      { id: 'DOCUMENTS', label: 'Tệp & tài liệu' },
      { id: 'DOC_QUALITY', label: 'Hàng chờ chất lượng' },
      { id: 'DOC_HEALTH', label: 'Sức khoẻ kho tài liệu', requires: 'admin_data' },
      { id: 'DOC_VALIDITY', label: 'Hiệu lực văn bản' },
      { id: 'EXTRACTION_SCHEMAS', label: 'Lược đồ trích xuất' },
    ],
    SQL: [
      { id: 'PIPELINES', label: 'Pipeline' },
      { id: 'DATA_MARTS', label: 'Data mart' },
      { id: 'DATA_PRODUCTS', label: 'Sản phẩm dữ liệu' },
      { id: 'QUALITY', label: 'Chất lượng' },
      { id: 'WRITEBACK', label: 'Ghi ngược', requires: 'writeback' },
      { id: 'LINEAGE', label: 'Dòng dữ liệu' },
    ],
    METRIC_CATALOG: [
      { id: 'CATALOG', label: 'Danh mục' },
      { id: 'ENTITIES', label: 'Mô hình thực thể' },
      { id: 'GLOSSARY', label: 'Từ điển nghiệp vụ' },
      { id: 'EXAMPLES', label: 'Câu hỏi mẫu' },
      { id: 'KNOWLEDGE', label: 'Trang tri thức' },
      { id: 'AUTHORITY', label: 'Thẩm quyền nguồn' },
      { id: 'RULE', label: 'Quy tắc từ quyết định' },
      { id: 'KNOWLEDGE_REVIEW', label: 'Rà soát tri thức' },
      { id: 'CONTEXT_EVAL', label: 'Đánh giá lớp ngữ cảnh' },
      { id: 'ANSWER_PRODUCTS', label: 'Data product' },
      { id: 'ERROR_BOOK', label: 'Error Book' },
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
 * Capabilities are A1.2's (`exec_vault`, `admin`, …): GET /v1/me's organisation-wide ones plus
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
