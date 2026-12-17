# App switcher, one sidebar and one subdomain per app — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the six-area top bar with four apps (Agents, Dữ liệu, Phân tích, Quản trị) chosen from an app switcher, each with its own sectioned sidebar and, in production, its own subdomain.

**Architecture:** Inside the SPA every address stays `/<area>/<page>/<id>`. A runtime host table (`VITE_APP_HOSTS`) is read by one module, `frontend/src/appHosts.ts`; when set, TanStack Router's `rewrite` adds the host's area to the incoming path and strips it from outgoing ones, and a link to another app's area becomes a full-page load to that host. Without the table (local, tests) nothing changes. The shell's top bar becomes a 56px icon column with the switcher; the sidebar gets the app's name, the Data Space picker and the new sections.

**Tech Stack:** React 19, TanStack Router 1.170 (`rewrite`), Tailwind 4 + `frontend/src/design-system/` (shadcn look, React Aria overlays), vitest + fast-check 4, Kustomize, Ansible.

**Spec:** `docs/superpowers/specs/2026-12-18-app-switcher-nav-design.md`

## Global Constraints

- Work in a git worktree on a branch (`superpowers:using-git-worktrees`); another session edits the main checkout. Merge to `main` only when every gate passes (CLAUDE.md §8).
- App ids and hosts, verbatim: `agents` → `agents.<domain>`, `data` → `data.<domain>`, `analyst` → `analyst.<domain>`, `admin` → `admin.<domain>`; `home`, `account`, `needs-you` live on `<domain>`. `analysis` is renamed `analyst` and stays accepted as a legacy alias.
- `VITE_APP_HOSTS` is JSON `{"root":"<domain>","agents":"…","data":"…","analyst":"…","admin":"…"}`; empty or invalid = prefix mode, exactly today's behaviour.
- Backend is not changed.
- UI copy is Vietnamese; comments short and only for why (CLAUDE.md §4); no new UI kit (Tailwind 4 + `design-system/`, icons from lucide).
- Gates per task: `make frontend-lint` and the task's vitest files; at the end `make frontend-test`, `make deadcode` (knip part), `make k8s-render`, `make design-checklist` if it reports the docs stale.
- Stage explicit paths only; never `git add -A` (deploy/ holds symlinked secrets).
- Report lines before/after for the shell files (CLAUDE.md §8b.1).

## Review Focus

1. **Keycloak's return `?code=&state=`** on a subdomain: the rewrite must keep the query string, or login loops. Test in Task 3.
2. **A link from a page to another app's detail page** (`navigate('agents', 'RUN', id)` from Phân tích) must full-load the other host with `?space=`, not push a bad path into this host's router. Test in Task 3.
3. **Upper-case or legacy paths on an app host** (`agents.<domain>/RUN/1`, `agents.<domain>/agents/run/1`, `analyst.<domain>/analysis/ask`) must land on the right page. Test in Task 3.
4. **An asker (no `admin_data`/`admin`/`compliance`)** opening Dữ liệu must not see the preparer-only sections, and the Admin app must not be in the switcher. Test in Task 4 and Task 5.
5. **Sidebar collapsed + no rail** (Trang chủ) must still leave a way to switch apps. Test in Task 5.

---

### Task 1: Host table and address functions

**Files:**
- Create: `frontend/src/appHosts.ts`
- Modify: `frontend/src/lib/runtimeConfig.ts` (add `'VITE_APP_HOSTS'` to `SettingName`), `frontend/scripts/write-runtime-config.mjs` (add to `NAMES`)
- Test: `frontend/src/__tests__/appHosts.test.ts`

**Interfaces:**
- Consumes: `routePath(module, sub?, id?)` from `routePath.ts`, `setting()` from `lib/runtimeConfig.ts`, `AreaId` from `components/shell/areas.ts` (after Task 2 it contains `'analyst'`; write Task 1 against the string `'analyst'` in `APP_AREAS`).
- Produces:
  - `type AppKey = 'root' | 'agents' | 'data' | 'analyst' | 'admin'`
  - `type AppHosts = Partial<Record<AppKey, string>> & { root: string }`
  - `const APP_AREAS: readonly AppKey[]` = `['agents','data','analyst','admin']`
  - `parseAppHosts(raw: string | undefined): AppHosts | null` — null on empty, invalid JSON, or missing `root`
  - `appHosts(): AppHosts | null` — `parseAppHosts(setting('VITE_APP_HOSTS'))`
  - `appOfHost(hostname: string, hosts: AppHosts | null): AppKey | null` — null in prefix mode or unknown host
  - `appOfArea(area: string): AppKey` — `agents|data|analyst|admin` → itself, anything else → `'root'`
  - `LEGACY_ALIASES` and `canonicalArea(area: string): string` — `'analysis'` → `'analyst'`
  - `hrefOf(area: string, page?: string, id?: string, ctx?: { hosts?: AppHosts | null; hostname?: string; space?: string }): { href: string; external: boolean }`
  - `resolveLegacy(path: string, ctx?: { hosts?: AppHosts | null; hostname?: string }): { href: string; external: boolean } | null` — null when `path` names no known area

- [ ] **Step 1: Write the failing tests** in `appHosts.test.ts`:

```ts
const hosts = { root: 'x.com', agents: 'agents.x.com', data: 'data.x.com', analyst: 'analyst.x.com', admin: 'admin.x.com' };
test('parseAppHosts rejects empty, bad JSON and a missing root', () => {
  expect(parseAppHosts(undefined)).toBeNull();
  expect(parseAppHosts('{')).toBeNull();
  expect(parseAppHosts('{"agents":"a.x.com"}')).toBeNull();
  expect(parseAppHosts(JSON.stringify(hosts))).toEqual(hosts);
});
test('prefix mode keeps today’s paths', () => {
  expect(hrefOf('agents', 'RUN', 'r 1', { hosts: null })).toEqual({ href: '/agents/run/r%201', external: false });
});
test('same host drops the area', () => {
  expect(hrefOf('agents', 'RUN', '1', { hosts, hostname: 'agents.x.com' })).toEqual({ href: '/run/1', external: false });
  expect(hrefOf('agents', undefined, undefined, { hosts, hostname: 'agents.x.com' })).toEqual({ href: '/', external: false });
});
test('other app host is absolute and carries the space', () => {
  expect(hrefOf('data', 'SOURCES', undefined, { hosts, hostname: 'agents.x.com', space: 'ds1' }))
    .toEqual({ href: 'https://data.x.com/sources?space=ds1', external: true });
});
test('root areas go to the root host with their prefix', () => {
  expect(hrefOf('account', 'PROFILE', undefined, { hosts, hostname: 'agents.x.com' }))
    .toEqual({ href: 'https://x.com/account/profile', external: true });
  expect(hrefOf('home', undefined, undefined, { hosts, hostname: 'x.com' })).toEqual({ href: '/home', external: false });
});
test('analysis is an alias of analyst', () => {
  expect(hrefOf('analysis', 'ASK', undefined, { hosts: null }).href).toBe('/analyst/ask');
});
test.each([
  ['/agents/run/7', 'x.com', { href: 'https://agents.x.com/run/7', external: true }],
  ['/analysis/alerts/3', 'x.com', { href: 'https://analyst.x.com/alerts/3', external: true }],
  ['/needs-you/proposal/9', 'x.com', { href: '/needs-you/proposal/9', external: false }],
  ['/admin/access/policies/5', 'x.com', { href: 'https://admin.x.com/policies', external: true }],
  ['/data/datasets/5', 'x.com', { href: 'https://data.x.com/catalog', external: true }],
  ['/agents/run/7', 'agents.x.com', { href: '/run/7', external: false }],
])('resolveLegacy(%s) on %s', (path, hostname, want) => {
  expect(resolveLegacy(path, { hosts, hostname })).toEqual(want);
});
test('resolveLegacy in prefix mode only renames aliases', () => {
  expect(resolveLegacy('/analysis/ask', { hosts: null })).toEqual({ href: '/analyst/ask', external: false });
  expect(resolveLegacy('/nope/x', { hosts: null })).toBeNull();
});
```

Plus a fast-check property: for every `area` in `Object.keys(ROUTE_MAP)` (import from `routes.tsx`), every `page` key of it other than `'_'`, and `id` from `fc.string({ minLength: 1 })`, `hrefOf(area, page, id, { hosts, hostname: hostOf(area) })` is non-external and equals `routePath(area, page, id)` minus the `/<area>` prefix when the area has its own host. (`hostOf` is a local helper in the test.)

- [ ] **Step 2: Run them to see them fail**

Run: `cd frontend && npx vitest run src/__tests__/appHosts.test.ts`
Expected: FAIL, `Cannot find module '../appHosts'`.

- [ ] **Step 3: Implement `frontend/src/appHosts.ts`** with the interfaces above. `hrefOf` builds the path with `routePath(canonicalArea(area), page, id)`, then: no hosts → as is; target app = `appOfArea`; target host = `hosts[app] ?? hosts.root` (an app missing from the table lives on root with its prefix); same host as `ctx.hostname` → strip `/<area>` when the app is not `'root'` (empty → `/`); else `https://<host><path>` plus `?space=` when given. `resolveLegacy` splits the path, applies `LEGACY_ALIASES` and the two page aliases fixed by the spec (`admin/access/policies[/*]` → `admin/POLICIES` without id; `data/datasets/*` → `data/CATALOG` without id), checks the area is a `ROUTE_MAP` key, then defers to `hrefOf`. `ctx.hostname` defaults to `window.location.hostname`, `ctx.hosts` to `appHosts()`.

- [ ] **Step 4: Add `'VITE_APP_HOSTS'`** to `SettingName` in `runtimeConfig.ts` and to `NAMES` in `write-runtime-config.mjs`.

- [ ] **Step 5: Run the tests and tsc**

Run: `cd frontend && npx vitest run src/__tests__/appHosts.test.ts && cd .. && make frontend-lint`
Expected: PASS; tsc clean.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/appHosts.ts frontend/src/__tests__/appHosts.test.ts frontend/src/lib/runtimeConfig.ts frontend/scripts/write-runtime-config.mjs
git commit -m "feat(ui): app host table and cross-app addresses"
```

### Task 2: Rename `analysis` to `analyst`, type every area argument

**Files:**
- Modify: `frontend/src/components/shell/areas.ts` (`AreaId`, `AREAS`), `frontend/src/constants.ts`, `frontend/src/routes.tsx`, `frontend/src/AppStateContext.tsx` (`navigate(moduleId: AreaId, …)`, `landingFor` → `{ module: 'analyst', sub: 'ASK' }`), `frontend/src/components/shell/AppLink.tsx` (`Target.area: AreaId`), every caller tsc then reports; `frontend/src/router.tsx` (legacy redirect)
- Test: `frontend/src/__tests__/router.test.tsx`, existing tests that name `'analysis'`

**Interfaces:**
- Consumes: `canonicalArea`, `resolveLegacy` (Task 1).
- Produces: `AreaId = 'home' | 'needs-you' | 'agents' | 'analyst' | 'data' | 'admin' | 'account'`; `navigate(area: AreaId, page?: string, id?: string)`; `AppLink`/`LinkButton` `area: AreaId`.

- [ ] **Step 1: Write the failing router test** in `router.test.tsx`: with a memory history at `/analysis/ask?x=1`, the router ends at `/analyst/ask?x=1`; at `/analysis/alerts/3` it ends at `/analyst/alerts/3`.
- [ ] **Step 2: Run it** — `cd frontend && npx vitest run src/__tests__/router.test.tsx` — Expected: FAIL (stays on `/analysis/...`).
- [ ] **Step 3: Type the area parameters** (`navigate`, `AppLink`, `LinkButton`, `NotificationRoute.area` already is) as `AreaId` and rename the `AreaId` member; let `make frontend-lint` list every `'analysis'` area literal, fix each. Do not touch strings that are not areas (`with_analysis`, API kinds, copy). Then `grep -rn "'analysis'" frontend/src` must show no area use.
- [ ] **Step 4: Add the legacy redirect** in `router.tsx`'s `areaRoute`/`pageRoute`/`recordRoute` `beforeLoad`: when `canonicalArea(params.area) !== params.area`, `throw redirect({ href: routePath(canonical, page?.toUpperCase(), id) + search, replace: true })`.
- [ ] **Step 5: Run** `make frontend-lint && make frontend-test` — Expected: PASS.
- [ ] **Step 6: Commit** `refactor(ui): analysis area is analyst; area arguments typed` (stage the files tsc made you touch, by path).

### Task 3: Router on app hosts, cross-host navigation, Data Space across apps, logout to root

**Files:**
- Modify: `frontend/src/router.tsx`, `frontend/src/AppStateContext.tsx`, `frontend/src/components/shell/AppLink.tsx`, `frontend/src/components/shell/useInitialSpace.ts` (or `AppShell.tsx` where `candidateId` is computed), `frontend/src/lib/AuthProvider.tsx`, `frontend/src/features/auth/NoAccount.tsx`
- Test: `frontend/src/__tests__/router.test.tsx`, `frontend/src/__tests__/navigation.test.ts`, `frontend/src/components/shell/useInitialSpace.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`appHosts`, `appOfHost`, `hrefOf`, `resolveLegacy`), Task 2 (`AreaId`).
- Produces: `createAppRouter({ history?, layout?, hosts?, hostname? })` — the two new options default to `appHosts()` / `window.location.hostname` and exist for tests; `spaceFromUrl(search: string): string | null` exported from `useInitialSpace.ts`.

- [ ] **Step 1: Write the failing tests** (router built with `hosts` and `hostname: 'agents.x.com'`, memory history):
  - `/run/1` → internal location `/agents/run/1`, `RunDetailPage` key resolved (assert via the layout reading `useRouterState().location.pathname === '/agents/run/1'`).
  - `/` → `/agents/team` (first sidebar item of Agents).
  - `/RUN/1?code=a&state=b` → browser history at `/run/1?code=a&state=b` (query kept).
  - `/agents/run/1` → history `/run/1` (doubled prefix stripped).
  - On `hostname: 'x.com'`: `/` → `/home`; `/agents/run/7` → `window.location.assign` called with `https://agents.x.com/run/7` (stub `assign`).
  - Prefix mode (`hosts: null`): `/` still redirects to `landingFor()`.
  - `navigation.test.ts`: on `agents.x.com`, `navigate('data', 'SOURCES')` with Data Space `ds1` calls `window.location.assign('https://data.x.com/sources?space=ds1')` and does not push router history; `navigate('agents', 'RUNS')` pushes `/runs`.
  - `useInitialSpace.test.tsx`: `spaceFromUrl('?space=ds2&x=1') === 'ds2'`; with `?space=ds2` in the URL and `ds1` in localStorage, the shell applies `ds2` and the URL loses `space`; an unknown `space` falls back to today's candidate silently.
- [ ] **Step 2: Run them** — `cd frontend && npx vitest run src/__tests__/router.test.tsx src/__tests__/navigation.test.ts src/components/shell/useInitialSpace.test.tsx` — Expected: FAIL.
- [ ] **Step 3: Router.** When `appOfHost(hostname, hosts)` is an app (not root/null), pass `rewrite: { input, output }` to `createRouter`: input prepends `/<app>` unless the path already starts with it; output removes a leading `/<app>`. Keep `url.search` untouched. Index route: app host → first rail item of the app (`firstPageOf`, which Task 4 makes return the first visible item); root host with hosts → `/home`; prefix mode → `landingFor()`. On the root host, a path whose area belongs to another app → `resolveLegacy` and `window.location.replace(href)`.
- [ ] **Step 4: `navigate`.** Compute `hrefOf(area, page, id, { space: dataSpace?.id })`; `external` → `window.location.assign(href)`; else today's `routerNavigate` on the internal `routePath` (the rewrite produces the visible URL). `AppLink`'s `href` attribute = `hrefOf(...).href` so copy/new-tab gives the real address; its plain click still calls `navigate`.
- [ ] **Step 5: Data Space.** `candidateId` reads `spaceFromUrl(window.location.search)` first; once applied, `history.replaceState` removes `space` from the query.
- [ ] **Step 6: Logout.** `AuthProvider.logout` and `NoAccount` use `redirectUri: appHosts() ? 'https://' + appHosts()!.root : window.location.origin`.
- [ ] **Step 7: Run** `make frontend-lint && make frontend-test` — Expected: PASS.
- [ ] **Step 8: Commit** `feat(ui): app hosts: router rewrite, cross-app navigation, space carried`.

### Task 4: Sidebars per app

**Files:**
- Modify: `frontend/src/constants.ts` (`AREA_RAILS`, `DOOR_LINKS`, `RAIL_PARENT`, `AREA_LANDING`, `ASKER_*_HIDDEN`, `firstPageOf`), `frontend/src/components/shell/areas.ts` (`AREAS` gains `description` and `icon`; `RailItem` gains `icon: IconName`)
- Delete (only if the grep in Step 5 finds no other entry): `features/data/DataPage.tsx`, `features/analysis/AnalysisPage.tsx`, `features/admin/AdminPage.tsx` and their `ROUTE_MAP` `'_'` entries
- Test: `frontend/src/components/shell/railCapabilities.test.tsx`, new `frontend/src/components/shell/sidebars.test.ts`

**Interfaces:**
- Consumes: `ROUTE_MAP` (`routes.tsx`).
- Produces: `AREAS: { id; label; description?; icon?; pinnedOnNarrow?; hidden? }[]`, the switcher's four apps being `agents`, `data`, `analyst`, `admin` with labels `Agents`, `Dữ liệu`, `Phân tích`, `Quản trị`; `firstPageOf(area, surface?, capabilities?)` returns the first item the viewer sees.

Sections and items, verbatim from the spec §5 (labels as written there):

| App | Section → items (route keys) |
| --- | --- |
| agents | Xây dựng → TEAM "Agents", BUILDER "Prompt → Agent", TOOLS "Tools", SKILLS "Skills", SKILL_SUGGESTIONS "Đề xuất kỹ năng"; Phối hợp & chất lượng → ORCHESTRATION "Agent → Agent", RUNS "Lượt chạy", EVALUATE "Agent Review", SKILL_VERSIONS "Kỹ năng chờ duyệt", OPERATIONS "Vận hành" |
| data | Nguồn → SOURCES "Cơ sở dữ liệu" (admin_data), CRAWL "Thu thập ngoài", UPLOAD "Tải tệp", JOBS "Lượt nạp" (admin_data); Tài liệu → COLLECTIONS "Thư viện", DOC_QUALITY "Hàng đợi chất lượng", DOC_HEALTH "Sức khỏe kho tài liệu" (admin_data), EXTRACTION_SCHEMAS "Schema trích xuất"; Ngữ nghĩa → ENTITIES "Semantic models", METRIC_CATALOG "Chỉ số", GLOSSARY "Thuật ngữ", KNOWLEDGE "Tri thức", EXAMPLES "Câu hỏi mẫu"; Chuẩn bị → SQL, PIPELINES "Pipelines", DATA_MARTS "Data mart", DATA_PRODUCTS "Data products", QUALITY "Quy tắc chất lượng", LINEAGE "Lineage", WRITEBACK "Ghi ngược" (writeback); Kỳ chốt → PERIOD "Kỳ chốt" |
| analyst | Hỏi → ASK "Agent Chat", SESSIONS "Phiên làm việc"; Phân tích → DASHBOARD, EXPLORE "Khám phá", FORECAST "Dự báo"; Theo dõi & báo cáo → WATCH, ALERTS, REPORTS, DIGEST (labels as today) |
| admin | unchanged |

Capabilities in parentheses are the `requires` the items carry today in `AREA_RAILS`/`DOOR_LINKS`; keep them. Asker-hidden (`visibleRails` surface `'ask'`, spec §5: today's list stays, every newly listed page is a preparer's): an asker sees in Dữ liệu only what they see today, UPLOAD and COLLECTIONS (SOURCES needs admin_data), so `ASKER_DATA_HIDDEN` holds every other data rail id; analyst keeps today's set (`DASHBOARD, EXPLORE, FORECAST, ALERTS, REPORTS`).

- [ ] **Step 1: Write the failing tests** in `sidebars.test.ts`:
  - every key of `ROUTE_MAP[area]` except `'_'` is reachable: a rail item, a `DOOR_LINKS` entry, or a `RAIL_PARENT` child;
  - no id is both a rail item and a `DOOR_LINKS` entry of the same area;
  - the ids of `visibleRails('data','ask')` are exactly `['SOURCES','UPLOAD','COLLECTIONS']` (SOURCES is then dropped by `railFor` without admin_data);
  - `firstPageOf('agents') === 'TEAM'`, `firstPageOf('analyst') === 'ASK'`, `firstPageOf('data', 'ask', []) === 'UPLOAD'` (an asker without admin_data skips SOURCES).
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/components/shell/sidebars.test.ts` — Expected: FAIL.
- [ ] **Step 3: Rewrite `AREA_RAILS`** to the table; remove from `DOOR_LINKS` every id now in a rail; remove from `RAIL_PARENT` the entries of pages that are now rail items; `AREA_LANDING` keeps only `home` and `needs-you`.
- [ ] **Step 4: Add `description` and `icon`** to the four app entries of `AREAS` (one-line Vietnamese description each, lucide icon names from `design-system/Icon`) and `icon` to every rail item (implementer picks icons).
- [ ] **Step 5: Landing pages.** For each of `DataPage`, `AnalysisPage`, `AdminPage`: `grep -rn "<Name>\b\|'<path>'" frontend/src` (component and import path); delete the file, its tests and its `'_'` route only if nothing else uses it. List what was kept and why in the commit body.
- [ ] **Step 6: Run** `make frontend-lint && make frontend-test` — Expected: PASS (fix `railCapabilities.test.tsx` and `shell.test.tsx` expectations to the new items).
- [ ] **Step 7: Commit** `feat(ui): one sectioned sidebar per app`.

### Task 5: Shell — icon column, app switcher, sidebar header

**Files:**
- Create: `frontend/src/components/shell/AppRail.tsx`, `frontend/src/components/shell/AppSwitcher.tsx`
- Modify: `frontend/src/components/shell/AppShell.tsx`, `AreaSidebar.tsx`, `MobileTabBar.tsx` (routes use `analyst`), `CommandPalette.tsx`
- Delete: `frontend/src/components/shell/AppTopBar.tsx` (and its tests' references); keep `SideRail.tsx` (used by `ProposalPage.tsx`)
- Test: `frontend/src/components/shell/shell.test.tsx`

**Interfaces:**
- Consumes: `AREAS` with `description`/`icon` (Task 4), `navigate` (Task 3), `holds`, `ADMIN_CAPABILITIES`.
- Produces:
  - `AppSwitcher({ apps: AreaDef[]; active: AreaId; onPick: (app: AreaId) => void })` — a React Aria popover (design-system overlay) titled "Chuyển app", one row per app: label + description, active marked `aria-current`.
  - `AppRail({ apps, active, needsYouCount, onPickApp, onHome, onOpenCommand, onOpenNotifications, agentOpen, onToggleAgent, userName, onOpenAccount, onLogout })` — the 56px column: switcher button and Trang chủ on top; ⌘K, notifications (count), Agent toggle, account menu (the one `AppTopBar` has today) at the bottom.
  - `AreaSidebar` gains `appLabel: string` and the Data Space picker props `AppTopBar` took (`workspaceName`, `workspaces`, `onWorkspace`), rendered above the sections; section titles small uppercase; items show their `icon`.

- [ ] **Step 1: Write the failing tests** in `shell.test.tsx`:
  - the switcher button (`aria-label="Chuyển app"`) opens a list of `Agents`, `Dữ liệu`, `Phân tích`, and `Quản trị` only for a user holding `admin`;
  - picking `Dữ liệu` calls `navigate('data', firstPageOf('data', …))`;
  - on `/home` (no rail) the switcher button is still present;
  - the sidebar shows the app name and the Data Space picker; the old top bar (`role="banner"` of `AppTopBar`) is gone.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/components/shell/shell.test.tsx` — Expected: FAIL.
- [ ] **Step 3: Implement** `AppSwitcher`, `AppRail`; move the Data Space picker and account menu out of `AppTopBar` into `AreaSidebar`/`AppRail`; `AppShell` lays out `AppRail | AreaSidebar | main | AgentPanel` and drops `AppTopBar`; delete `AppTopBar.tsx`.
- [ ] **Step 4: Run** `make frontend-lint && make frontend-test` — Expected: PASS.
- [ ] **Step 5: Look at it.** With the screenshot harness (vite + MSW + fake Keycloak, see memory `screenshot-harness`), capture each app, the open switcher, Trang chủ, and a 390px phone width; check against the spec §4 sketch and the ClickHouse/Databricks references; fix what differs.
- [ ] **Step 6: Commit** `feat(ui): app switcher and icon column replace the top bar` (body: shell lines before/after).

### Task 6: Production ingress and install values

**Files:**
- Create: `deploy/k8s/production/ingress.yaml`
- Modify: `deploy/k8s/production/kustomization.yaml` (resource), `deploy/k8s/production/service/frontend.yaml` (`VITE_APP_HOSTS: '__APP_HOSTS__'` in its ConfigMap), `deploy/k8s/overlays/production/kustomization.yaml` (example patches), `deploy/rollout/roles/k8s_common/defaults/main.yml` (`app_domain`, `ingress_class`, `tls_cluster_issuer`, `manifest_values` entries), `deploy/rollout/roles/k8s_preflight/tasks/main.yml` (require them for production), `deploy/k8s/production/networkpolicy-service.yaml` (comments only), `deploy/k8s/README.md` §Ingress, `deploy/rollout/README.md`, `docs/RUNBOOK.md`

**Interfaces:**
- Install values (placeholders `__NAME__`, filled by `manifest_values_sed`): `APP_DOMAIN` (e.g. `data-agent.example.com`), `APP_HOSTS` (JSON built from `app_domain`: root = domain, others = `<app>.<domain>`), `INGRESS_CLASS` (default in overlay example `nginx`), `TLS_CLUSTER_ISSUER`.
- `frontend_origins` default becomes the five `https://` origins derived from `app_domain` when the inventory does not list them.

- [ ] **Step 1: Write `ingress.yaml`**: one `networking.k8s.io/v1` Ingress in `dataagent-service`, `ingressClassName: __INGRESS_CLASS__`, annotation `cert-manager.io/cluster-issuer: __TLS_CLUSTER_ISSUER__`, one `tls` entry (secret `data-agent-tls`) listing the seven hosts; rules: `__APP_DOMAIN__`, `agents.`, `data.`, `analyst.`, `admin.` → service `frontend` port 8280; `api.__APP_DOMAIN__` → `kong` 8100; `auth.__APP_DOMAIN__` → `keycloak` 8110. No rule for `kong-admin`.
- [ ] **Step 2: Wire the values** (frontend ConfigMap, defaults, preflight, overlay example patches with `example.com` values). `public_api_url` and `keycloak_public_url` examples become `https://api.<domain>` and `https://auth.<domain>`.
- [ ] **Step 3: Run** `make k8s-render` — Expected: `ok: N objects`, one more than before (the Ingress), no unfilled value. Then `grep -A3 'kind: Ingress' $(K8S_RENDER_OUT)` shows the class and hosts.
- [ ] **Step 4: Run** `cd deploy/rollout && ansible-playbook -i inventories/k8s-local deploy.yml --syntax-check` — Expected: no error. The local inventory sets no `app_domain`, so dev stays prefix mode.
- [ ] **Step 5: Docs**: `deploy/k8s/README.md` §Ingress describes the new file and the two values a cluster changes; `docs/RUNBOOK.md` gets "Subdomain theo app" (what to set in the inventory, DNS for seven hosts).
- [ ] **Step 6: Commit** `feat(deploy): ingress with one host per app` (stage each path explicitly).

### Task 7: Design doc and final gates

**Files:**
- Modify: `docs/v3/05-ui-v3.md` §2 "Khung trang" (rewrite to the spec §4 frame and §1 app table; delete the old top-bar text), `docs/v3/10-design-checklist.md` only if `make design-checklist` regenerates it

- [ ] **Step 1: Rewrite §2** of `docs/v3/05-ui-v3.md`; grep `docs/v3` for "thanh trên" and "Cần bạn kèm số đếm" and fix any statement this work made false.
- [ ] **Step 2: Run the gates**: `make frontend-lint`, `make frontend-test`, `make deadcode`, `make k8s-render`, `make design-checklist` — Expected: all pass; knip reports no new unused export from `appHosts.ts` or the shell.
- [ ] **Step 3: Cleanup and supervisor** (CLAUDE.md §8b.4–5): a cleanup agent over the branch diff, then a supervisor agent checking the diff against the spec and the gates; relay its notice.
- [ ] **Step 4: Commit and merge**: commit the docs; `graphify update .`; merge the branch into `main`; push.
