import React from 'react';
import type { AreaId } from './components/shell/areas';

const HomePage = React.lazy(() => import('./features/home/HomePage'));
const LegacyRequest = React.lazy(() => import('./features/inbox/LegacyRequest'));
const AgentHubPage = React.lazy(() => import('./features/agents/AgentHubPage'));
const PromptStudioPage = React.lazy(() => import('./features/agents/PromptStudioPage'));
const AgentTeamPage = React.lazy(() => import('./features/agents/AgentTeamPage'));
const RunsPage = React.lazy(() => import('./features/agents/RunsPage'));
const RunDetailPage = React.lazy(() => import('./features/agents/RunDetailPage'));
const DashboardPage = React.lazy(() => import('./features/analysis/DashboardPage'));
const SystemPage = React.lazy(() => import('./features/admin/SystemPage'));
const AskDataPage = React.lazy(() => import('./features/ask/AskDataPage'));
const ConversationsPage = React.lazy(() => import('./features/ask/ConversationsPage'));
const UsersPage = React.lazy(() => import('./features/admin-access/UsersPage'));
const DataSpacesPage = React.lazy(() => import('./features/admin-access/DataSpacesPage'));
const CreateDataSpacePage = React.lazy(() => import('./features/admin-access/CreateDataSpacePage'));
const DataSpaceSetupPage = React.lazy(() => import('./features/admin-access/DataSpaceSetupPage'));
const PermissionComparePage = React.lazy(
  () => import('./features/admin-access/PermissionComparePage'),
);
const PoliciesPage = React.lazy(() => import('./features/admin-access/PoliciesPage'));
const AccessRequestsPage = React.lazy(() => import('./features/admin-access/AccessRequestsPage'));
const AuditPage = React.lazy(() => import('./features/admin-access/AuditPage'));
const PrivacyPage = React.lazy(() => import('./features/admin-access/PrivacyPage'));
const ModelsPage = React.lazy(() => import('./features/admin-platform/ModelsPage'));
const IntegrationsPage = React.lazy(() => import('./features/admin-platform/IntegrationsPage'));
const MonitoringPage = React.lazy(() => import('./features/admin-platform/MonitoringPage'));
const CreateAgentPage = React.lazy(() => import('./features/agent-builder-v3/CreateAgentPage'));
const AgentConfigPage = React.lazy(() => import('./features/agent-builder-v3/AgentConfigPage'));
const EvaluatePage = React.lazy(() => import('./features/agent-ops/EvaluatePage'));
const OrchestrationPage = React.lazy(() => import('./features/agent-ops/OrchestrationPage'));
const AgentOperationsPage = React.lazy(
  () => import('./features/admin-platform/AgentOperationsPage'),
);
const SessionsPage = React.lazy(() => import('./features/sessions/SessionsPage'));
const ReportReviewPage = React.lazy(() => import('./features/sessions/ReportReviewPage'));
const SourcesPage = React.lazy(() => import('./features/data-sources/SourcesPage'));
const ConnectionsPage = React.lazy(() => import('./features/data-sources/ConnectionsPage'));
const ConnectionSetupPage = React.lazy(() => import('./features/data-sources/ConnectionSetupPage'));
const SourceDetailPage = React.lazy(() => import('./features/data-sources/SourceDetailPage'));
const TableProfilePage = React.lazy(() => import('./features/data-sources/TableProfilePage'));
const CatalogPage = React.lazy(() => import('./features/data/CatalogPage'));
const ConnectPage = React.lazy(() => import('./features/data-sources/ConnectPage'));
const JobsPage = React.lazy(() => import('./features/data-sources/JobsPage'));
const UploadPage = React.lazy(() => import('./features/data-sources/UploadPage'));
const PeriodClosePage = React.lazy(() => import('./features/periods/PeriodClosePage'));
const RetroChangePage = React.lazy(() => import('./features/periods/RetroChangePage'));
const CompareVersionsPage = React.lazy(() => import('./features/periods/CompareVersionsPage'));
const MetricPage = React.lazy(() => import('./features/semantics/MetricPage'));
const ExamplesPage = React.lazy(() => import('./features/semantics/ExamplesPage'));
const SourceAuthorityPage = React.lazy(() => import('./features/semantics/SourceAuthorityPage'));
const KnowledgePageView = React.lazy(() => import('./features/knowledge/KnowledgePageView'));
const KnowledgeReviewPage = React.lazy(() => import('./features/knowledge/KnowledgeReviewPage'));
const CrawlSourcesPage = React.lazy(() => import('./features/crawl/CrawlSourcesPage'));
const CrawlRegisterPage = React.lazy(() => import('./features/crawl/CrawlRegisterPage'));
const CrawlSchemaPage = React.lazy(() => import('./features/crawl/CrawlSchemaPage'));
const CrawlDriftPage = React.lazy(() => import('./features/crawl/CrawlDriftPage'));
const CrawlReviewPage = React.lazy(() => import('./features/crawl/CrawlReviewPage'));
const CrawlConsolidationPage = React.lazy(() => import('./features/crawl/CrawlConsolidationPage'));
const EntityModelPage = React.lazy(() => import('./features/semantics/EntityModelPage'));
const MetricCatalogPage = React.lazy(() => import('./features/semantics/MetricCatalogPage'));
const GlossaryPage = React.lazy(() => import('./features/semantics/GlossaryPage'));
const DataElementsPage = React.lazy(() => import('./features/semantics/DataElementsPage'));
const BusinessConditionsPage = React.lazy(
  () => import('./features/semantics/BusinessConditionsPage'),
);
const ContextEvalPage = React.lazy(() => import('./features/semantics/ContextEvalPage'));
const AnswerProductsPage = React.lazy(
  () => import('./features/answer-products/AnswerProductsPage'),
);
const ErrorBookPage = React.lazy(() => import('./features/error-book/ErrorBookPage'));
const FeedbackPage = React.lazy(() => import('./features/feedback/FeedbackPage'));
const DecisionRulePage = React.lazy(() => import('./features/rules/DecisionRulePage'));
const ProfilePage = React.lazy(() => import('./features/admin-platform/ProfilePage'));
const NotificationsPage = React.lazy(() => import('./features/admin-platform/NotificationsPage'));
const ChannelRulesPage = React.lazy(() => import('./features/admin-platform/ChannelRulesPage'));
const RulesPage = React.lazy(() => import('./features/admin-platform/RulesPage'));
const ShortcutsPage = React.lazy(() => import('./features/admin-platform/ShortcutsPage'));

const SkillLibraryPage = React.lazy(() => import('./features/skills/SkillLibraryPage'));
const SkillSuggestionsPage = React.lazy(() => import('./features/skills/SkillSuggestionsPage'));
const SkillVersionsPage = React.lazy(() => import('./features/skills/SkillVersionsPage'));
const SkillsToolsPage = React.lazy(() => import('./features/skills/SkillsToolsPage'));
const SkillEditorPage = React.lazy(() => import('./features/skill-authoring/SkillEditorPage'));
const SkillFromSessionPage = React.lazy(
  () => import('./features/skill-authoring/SkillFromSessionPage'),
);
const SkillTestsPage = React.lazy(() => import('./features/skill-authoring/SkillTestsPage'));
const SkillRunPage = React.lazy(() => import('./features/skill-authoring/SkillRunPage'));
const ExplorePage = React.lazy(() => import('./features/explore/ExplorePage'));
const AnswerReportPage = React.lazy(() => import('./features/ask/report/AnswerReportPage'));
const HowItWorksPage = React.lazy(() => import('./features/onboarding/HowItWorksPage'));
const ForecastPage = React.lazy(() => import('./features/forecast/ForecastPage'));
const CreateForecastModelPage = React.lazy(
  () => import('./features/forecast/CreateForecastModelPage'),
);
const ForecastJobPage = React.lazy(() => import('./features/forecast/ForecastJobPage'));
const ForecastStudioPage = React.lazy(() => import('./features/forecast/ForecastStudioPage'));
const ForecastModelPage = React.lazy(() => import('./features/forecast/ForecastModelPage'));
const ForecastLedgerPage = React.lazy(() => import('./features/forecast/ForecastLedgerPage'));
const AnswerReceiptPage = React.lazy(() => import('./features/answer-receipt/AnswerReceiptPage'));
const WatchListPage = React.lazy(() => import('./features/monitoring/WatchListPage'));
const WatchCreatePage = React.lazy(() => import('./features/monitoring/WatchCreatePage'));
const AlertPage = React.lazy(() => import('./features/monitoring/AlertPage'));
const ReportSetupPage = React.lazy(() => import('./features/monitoring/ReportSetupPage'));
const DigestPage = React.lazy(() => import('./features/monitoring/DigestPage'));
const RedirectToAsk = React.lazy(() => import('./features/ask/RedirectToAsk'));
const DocumentsPage = React.lazy(() => import('./features/documents/DocumentsPage'));
const DocumentViewerPage = React.lazy(() => import('./features/documents/DocumentViewerPage'));
const QualityQueuePage = React.lazy(() => import('./features/documents/QualityQueuePage'));
const CorpusHealthPage = React.lazy(() => import('./features/documents/CorpusHealthPage'));
const ValidityPage = React.lazy(() => import('./features/documents/ValidityPage'));
const ExtractionSchemaPage = React.lazy(() => import('./features/documents/ExtractionSchemaPage'));
const SourceDriftPage = React.lazy(() => import('./features/data-sources/SourceDriftPage'));
const ErrorRecordsPage = React.lazy(() => import('./features/data-sources/ErrorRecordsPage'));
const JobSetupPage = React.lazy(() => import('./features/data-sources/JobSetupPage'));
const TableExplorePage = React.lazy(() => import('./features/data-sources/TableExplorePage'));
const ApiConnectPage = React.lazy(() => import('./features/data-sources/ApiConnectPage'));
const SqlPage = React.lazy(() => import('./features/data-prep/SqlPage'));
const PipelinesPage = React.lazy(() => import('./features/data-prep/PipelinesPage'));
const PipelinePage = React.lazy(() => import('./features/data-prep/PipelinePage'));
const PipelineSavePage = React.lazy(() => import('./features/data-prep/PipelineSavePage'));
const WritebackPage = React.lazy(() => import('./features/data-prep/WritebackPage'));
const LineagePage = React.lazy(() => import('./features/data-prep/LineagePage'));
const DataMartPage = React.lazy(() => import('./features/data-products/DataMartPage'));
const DataProductsPage = React.lazy(() => import('./features/data-products/DataProductsPage'));
const QualityRulesPage = React.lazy(() => import('./features/data-products/QualityRulesPage'));

type RouteEntry = { render: () => React.ReactNode };

/** Page key for areas that have a single screen and no rail. */
export const SINGLE_SCREEN = '_';

/**
 * area → page → screen, for the apps and Cài đặt (constants.ts AREA_RAILS, AREA_LANDING).
 * SINGLE_SCREEN is an area's landing.
 * Nothing here is a placeholder: every entry is a real screen.
 */
export const ROUTE_MAP: Record<AreaId, Record<string, RouteEntry>> = {
  home: {
    [SINGLE_SCREEN]: { render: () => <HomePage /> },
    // "Data Agent hoạt động thế nào", opened after onboarding and from the guide link.
    HOW_IT_WORKS: { render: () => <HowItWorksPage /> },
    // /home/request/<source_ref>: where an old /needs-you/proposal link lands (appHosts.ts).
    REQUEST: { render: () => <LegacyRequest /> },
  },

  agents: {
    TEAM: { render: () => <AgentTeamPage /> },
    // Off the rail, under "Đội agent": P13 Tạo agent từ mô tả and one agent's page (/agents/agent/<id>).
    HUB: { render: () => <AgentHubPage /> },
    STUDIO: { render: () => <PromptStudioPage /> },
    BUILDER: { render: () => <CreateAgentPage /> },
    AGENT: { render: () => <AgentConfigPage /> },
    RUNS: { render: () => <RunsPage /> },
    // /agents/run/<id>, under the "Lượt chạy" rail item.
    RUN: { render: () => <RunDetailPage /> },
    EVALUATE: { render: () => <EvaluatePage /> },
    ORCHESTRATION: { render: () => <OrchestrationPage /> },
    OPERATIONS: { render: () => <AgentOperationsPage /> },
    // Kỹ năng (P03): the library pages are rail items; the editor, tests and runs sit under them.
    SKILLS: { render: () => <SkillLibraryPage /> },
    SKILL_SUGGESTIONS: { render: () => <SkillSuggestionsPage /> },
    SKILL_VERSIONS: { render: () => <SkillVersionsPage /> },
    TOOLS: { render: () => <SkillsToolsPage /> },
    SKILL_EDITOR: { render: () => <SkillEditorPage /> },
    SKILL_FROM_SESSION: { render: () => <SkillFromSessionPage /> },
    SKILL_TESTS: { render: () => <SkillTestsPage /> },
    SKILL_RUN: { render: () => <SkillRunPage /> },
  },

  analyst: {
    ASK: { render: () => <AskDataPage /> },
    CONVERSATIONS: { render: () => <ConversationsPage /> },
    DASHBOARD: { render: () => <DashboardPage /> },
    // /analyst/sessions lists sessions, /analyst/sessions/<id> opens one as a notebook.
    SESSIONS: { render: () => <SessionsPage /> },
    // /analyst/report/<id>, under "Phiên làm việc"; report_publish requests open it.
    REPORT: { render: () => <ReportReviewPage /> },
    // P15's fuel price forecast screen, unrouted for its 501 pre-period bulletin, was deleted;
    // its ledger stays.
    EXPLORE: { render: () => <ExplorePage /> },
    // /analyst/artifact/<answer id>: one turn's answer as a report (ui.md §5.9).
    ARTIFACT: { render: () => <AnswerReportPage /> },
    FORECAST: { render: () => <ForecastPage /> },
    FORECAST_MODEL_NEW: { render: () => <CreateForecastModelPage /> },
    // A forecast question answered asynchronously; it belongs to a session.
    FORECAST_JOB: { render: () => <ForecastJobPage /> },
    FORECAST_STUDIO: { render: () => <ForecastStudioPage /> },
    FORECAST_MODEL: { render: () => <ForecastModelPage /> },
    // The forecast ledger, under "Dự báo".
    FORECAST_LEDGER: { render: () => <ForecastLedgerPage /> },
    // /analyst/receipt/<answer id>: an answer's receipt on its own page (shared link, notification);
    // from Hỏi đáp it opens as a drawer over the conversation.
    RECEIPT: { render: () => <AnswerReceiptPage /> },
    // Legacy bookmark: document Q&A lives on Ask (search_documents / citations panel).
    DOC_ASK: { render: () => <RedirectToAsk /> },
    WATCH: { render: () => <WatchListPage /> },
    WATCH_NEW: { render: () => <WatchCreatePage /> },
    // /analyst/alerts opens the newest open alert, /analyst/alerts/<id> one alert.
    ALERTS: { render: () => <AlertPage /> },
    REPORTS: { render: () => <ReportSetupPage /> },
    DIGEST: { render: () => <DigestPage /> },
  },

  data: {
    SOURCES: { render: () => <SourcesPage /> },
    SOURCE: { render: () => <SourceDetailPage /> },
    // /data/connections/<id> opens one beside the list.
    CONNECTIONS: { render: () => <ConnectionsPage /> },
    // /data/connection_setup makes a connection, /data/connection_setup/<id> edits it.
    CONNECTION_SETUP: { render: () => <ConnectionSetupPage /> },
    TABLE: { render: () => <TableProfilePage /> },
    CATALOG: { render: () => <CatalogPage /> },
    CONNECT: { render: () => <ConnectPage /> },
    JOBS: { render: () => <JobsPage /> },
    UPLOAD: { render: () => <UploadPage /> },
    COLLECTIONS: { render: () => <DocumentsPage /> },
    COLLECTION: { render: () => <DocumentsPage /> },
    // Thu thập ngoài (P14): the list, registering a source, one source's schema (/data/crawl_source/<id>).
    CRAWL: { render: () => <CrawlSourcesPage /> },
    CRAWL_NEW: { render: () => <CrawlRegisterPage /> },
    CRAWL_SOURCE: { render: () => <CrawlSchemaPage /> },
    CRAWL_DRIFT: { render: () => <CrawlDriftPage /> },
    CRAWL_RUN: { render: () => <CrawlReviewPage /> },
    CRAWL_MERGE: { render: () => <CrawlConsolidationPage /> },
    // /data/entities/<id> opens the model on that entity (an inbox request about it).
    ENTITIES: { render: () => <EntityModelPage /> },
    METRIC_CATALOG: { render: () => <MetricCatalogPage /> },
    GLOSSARY: { render: () => <GlossaryPage /> },
    DATA_ELEMENTS: { render: () => <DataElementsPage /> },
    BUSINESS_CONDITIONS: { render: () => <BusinessConditionsPage /> },
    CONTEXT_EVAL: { render: () => <ContextEvalPage /> },
    // P07 data product (context.data_product), not P06's shared DATA_PRODUCTS; /data/answer_products/<id>.
    ANSWER_PRODUCTS: { render: () => <AnswerProductsPage /> },
    ERROR_BOOK: { render: () => <ErrorBookPage /> },
    FEEDBACK: { render: () => <FeedbackPage /> },
    // Kỳ chốt: /data/period/<id>, /data/retro/<id>; without an id each opens its first item.
    PERIOD: { render: () => <PeriodClosePage /> },
    RETRO: { render: () => <RetroChangePage /> },
    COMPARE: { render: () => <CompareVersionsPage /> },
    // Ngữ nghĩa (lớp ngữ cảnh): /data/metric/<id>, /data/rule/<id>.
    METRIC: { render: () => <MetricPage /> },
    EXAMPLES: { render: () => <ExamplesPage /> },
    // /data/knowledge lists the pages, /data/knowledge/<id> reads one.
    KNOWLEDGE: { render: () => <KnowledgePageView /> },
    AUTHORITY: { render: () => <SourceAuthorityPage /> },
    RULE: { render: () => <DecisionRulePage /> },
    KNOWLEDGE_REVIEW: { render: () => <KnowledgeReviewPage /> },
    // P04 rest.
    DRIFT: { render: () => <SourceDriftPage /> },
    ERRORS: { render: () => <ErrorRecordsPage /> },
    JOB_NEW: { render: () => <JobSetupPage /> },
    EXPLORE: { render: () => <TableExplorePage /> },
    CONNECT_API: { render: () => <ApiConnectPage /> },
    // P05 Tài liệu; /data/document/<id> is the viewer.
    DOCUMENTS: { render: () => <DocumentsPage /> },
    DOCUMENT: { render: () => <DocumentViewerPage /> },
    DOC_QUALITY: { render: () => <QualityQueuePage /> },
    DOC_HEALTH: { render: () => <CorpusHealthPage /> },
    DOC_VALIDITY: { render: () => <ValidityPage /> },
    EXTRACTION_SCHEMAS: { render: () => <ExtractionSchemaPage /> },
    // P06 Chuẩn bị.
    SQL: { render: () => <SqlPage /> },
    PIPELINES: { render: () => <PipelinesPage /> },
    PIPELINE: { render: () => <PipelinePage /> },
    PIPELINE_SAVE: { render: () => <PipelineSavePage /> },
    DATA_MARTS: { render: () => <DataMartPage /> },
    DATA_MART: { render: () => <DataMartPage /> },
    DATA_PRODUCTS: { render: () => <DataProductsPage /> },
    QUALITY: { render: () => <QualityRulesPage /> },
    WRITEBACK: { render: () => <WritebackPage /> },
    LINEAGE: { render: () => <LineagePage /> },
  },

  admin: {
    USERS: { render: () => <UsersPage /> },
    DATA_SPACES: { render: () => <DataSpacesPage /> },
    DATA_SPACE_NEW: { render: () => <CreateDataSpacePage /> },
    DATA_SPACE_SETUP: { render: () => <DataSpaceSetupPage /> },
    PERMISSION_COMPARE: { render: () => <PermissionComparePage /> },
    POLICIES: { render: () => <PoliciesPage /> },
    ACCESS_REQUESTS: { render: () => <AccessRequestsPage /> },
    SYSTEM: { render: () => <SystemPage /> },
    MODELS: { render: () => <ModelsPage /> },
    INTEGRATIONS: { render: () => <IntegrationsPage /> },
    MONITORING: { render: () => <MonitoringPage /> },
    AUDIT: { render: () => <AuditPage /> },
    PRIVACY: { render: () => <PrivacyPage /> },
  },

  // Cài đặt: the user's own settings, opened from the avatar menu.
  account: {
    PROFILE: { render: () => <ProfilePage /> },
    NOTIFICATIONS: { render: () => <NotificationsPage /> },
    CHANNEL_RULES: { render: () => <ChannelRulesPage /> },
    RULES: { render: () => <RulesPage /> },
    SHORTCUTS: { render: () => <ShortcutsPage /> },
  },
};

/**
 * The screen of /<area>/<page>, or undefined when there is none. No fallback to the area's
 * landing: an unknown page (a typo, a bookmark of a removed screen) showed the landing as if
 * the link had worked; App shows "Không có màn hình này" instead.
 */
export function screenOf(area: AreaId, page: string): RouteEntry | undefined {
  const routes = ROUTE_MAP[area];
  return routes && Object.hasOwn(routes, page) ? routes[page] : undefined;
}
