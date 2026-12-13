# Holistics reporting and end-user experience (docs 4.0)

Research date: 13 December 2026. Scope is official Holistics documentation at `docs.holistics.io`, current site labeled **Holistics Docs (4.0)**. The docs home says this site covers 4.0 and points at separate docs for Holistics 2.0 and 3.0; those older sites were not opened, and the home page fetch did not include their URLs. Pages and release notes that describe chrome from before the 16 September 2026 navigation change are labeled below.

Version labels used in these notes:

- **4.0 current:** pages titled "Holistics Docs (4.0)" fetched in full on this pass.
- **4.0, dated release note:** a release-note page with its own date. Treat it as a point-in-time change, not as the whole product.
- **Possibly pre–September 2026 chrome:** a 4.0 page that still says "app header" or "Tools icon". The 16 September 2026 navigation note says the black header was removed and tools moved into one sidebar. Those older labels may still be in the docs.
- **Search snippet only:** the URL appeared in search results and was not fetched in full. Facts from those snippets are marked.

## What are the end-user objects, and what is the documented layout of a dashboard, an explore, and an answer?

### Takeaway

In 4.0 the thing an end user opens is a **canvas dashboard** in **Reporting** (public workspace, personal workspace, or Shared with me). A dashboard is a page of blocks on a canvas, in tabs, or in author-written HTML. A chart is a **visualization block** (also called a report/widget in search and export). **Explore** is a drag-and-drop mode on a dataset or on that same report, not a second product. **Favorites** are a personal star list. There is no object named "personal collection"; the private store is the **personal workspace** (folders, dashboards, reports). **Scheduled delivery** is an export of that same dashboard, and only Admin or Analyst can create one.

### Cited Findings

**Product frame (4.0 current)**

- The docs home describes Holistics as an AI analytics platform on a programmable semantic layer (AML) and a composable query language (AQL). Code in Git is the source of truth. Business users are said to answer questions inside that layer. — [Holistics Docs](https://docs.holistics.io/docs/)
- Two environments: **Development** (admins/analysts: code editor and visual editor, version control) and **Reporting** (authorized users except viewers: visual editor only, for exploration and minor changes). End users in Reporting see what has been published. Canvas dashboards in the Public workspace are reachable in both environments. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Public production content is the Git branch `master`. Personal dashboards that members see in Reporting are `members-spaces/prod` (read-only there, dashboards only). Datasets and models stay on `master`; personal dashboards read them directly. — [Workspace management in Development](https://docs.holistics.io/docs/development/workspace-management) (search snippet)

**Dashboard (4.0 current)**

- Two dashboard types. **Canvas dashboard** is the current one. **Quick dashboard** is legacy, deprecated for accounts created since 10 February 2026. Existing accounts can still view, edit, and delete quick dashboards and can turn the type off in Administration; they cannot create new ones after that deprecation. Converting quick → canvas (⬆️ button) copies into a new canvas dashboard and leaves the original. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- A canvas dashboard is **blocks** plus a **layout**. Block types: **Text block** (Markdown, images, embedded videos); **Visualization block** (charts, including custom charts); **Control block** (Filter, Period Comparison, Date Drill); **AI Block** (written content from a prompt, kept in sync as data changes); **Reused block** (one main block referenced from many dashboards). — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Three layouts: **Canvas layout** (default; one free-form page, blocks at pixel coordinates); **Tab layout** (same idea, split into tabs); **HTML layout** (author HTML/CSS, blocks placed with a web component). Calculators and what-if views that a layout cannot express go to a **data app**, a different surface. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- AML: a dashboard file is `*.page.aml`. `view` is `CanvasLayout`, `TabLayout`, or `HTMLLayout`. Canvas parameters include `label` (tab label when several views exist), `width`, `height`, optional `margin`, optional `grid_size`. Each block is `pos(left, top, width, height)` from the top-left. Optional `mobile` stacks blocks in one column (`auto`, `manual`, or `none`). — [AML Canvas Layout](https://docs.holistics.io/reference/aml/canvas-layout) (search snippet); [AML Dashboard](https://docs.holistics.io/reference/aml/dashboard) (search snippet)
- Tabs: the GUI control is **"New Tab"** or a **Plus (+)** at the top pane, next to the dashboard title. One tab looks like a canvas page; the difference is syntax. Interactions (filters) default to the same tab; cross-tab mapping is manual. Only opened tabs load. Sync block (tabbed dashboards only): on paste, **Paste as copy** vs **Paste and sync**. Recommendation in the FAQ: under 10 tabs and no more than 100 blocks. — [Tabs](https://docs.holistics.io/docs/dashboards/tabs)
- Filter controls are blocks on the canvas, not a fixed strip. The end-user handbook says to place filters anywhere on the canvas, not only at the top. Author path: **Add → Add Filter**. Field filters auto-map to visualization blocks in the same tab from the same dataset. A block-level filter is ANDed with the dashboard filter and is not overridden by it. — [Filter Controls](https://docs.holistics.io/docs/filters); [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)
- Filters dragged off the canvas in Edit (or, for shareable links, in Development) are hidden from viewers. The docs say this is visual only: viewers can still change URL parameters or reveal the control. Data restriction is row-level permission. — [Filter Controls](https://docs.holistics.io/docs/filters); [Shareable Links](https://docs.holistics.io/docs/delivery/shareable-links) (search snippet)
- Changed filters are stored in the URL as `_fstate` (example path shape `dashboard/sales-overview?_fstate=…`). Defaults are not stored. Refreshing the browser does not restore defaults; the user goes back or deletes `fstate`. Changed filters show as **purple dots** in the controls and filters panel. — [Filter Data](https://docs.holistics.io/docs/filter-data); [Filter Controls](https://docs.holistics.io/docs/filters)
- **Controls & filters panel** (canvas dashboards, 4.0; release note 20 September 2025): one place to see controls across tabs, jump to a control, see current vs other tabs, see unmapped controls, apply filters, reset the current tab, specific tabs, or the whole dashboard. The note and the filter pages do not name the button that opens the panel. — [Controls & filters panel](https://docs.holistics.io/release-notes/2025-09-controls-filters-panel); [Filter Data](https://docs.holistics.io/docs/filter-data)
- Dashboard chrome named in the docs: **Export** at the top right (whole dashboard as PDF, PNG, or Excel); widget **context menu → Export**; **Refresh** / **Refresh Now** next to the title (also shows when results were last cached); per-widget refresh from the widget more-options menu; **info icon** on a widget (hover) for the metric definition maintained by the BI team; ellipsis **(…)** → **Pin to Org homepage as button** (admins). Drill-through arrival: left/right arrows at the top right, plus share, download, or "go to the main dashboard view" on the top-right corner. — [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data); [End Users Handbook](https://docs.holistics.io/docs/guides/end-users); [Search & Bookmark](https://docs.holistics.io/docs/find-organize/search-and-bookmark); [Drill-through](https://docs.holistics.io/docs/interactions/drill-through) (search snippet)
- Edit-mode canvas settings (author, not the published view): snap to grid, grid size, prioritize non-overlap (hold 2 seconds to layer), smart trimming, smart shifting, auto-expand canvas, zoom in/out, 100%, fit to width, fit to page, custom zoom percent, **Make current zoom default**. — [Canvas Settings](https://docs.holistics.io/docs/dashboards/settings) (search snippet)

**Report / widget / explore (4.0 current)**

- Search filters object types as **Dashboard, Report/Widget, Dataset, Folder**. Export copy still says "widget". The canvas authoring term is visualization block. The same chart is therefore a block on the dashboard, a report the user can enter exploration mode on, and a widget in export. — [Search & Bookmark](https://docs.holistics.io/docs/find-organize/search-and-bookmark); [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data)
- Explore starts from a **dataset**. The user drags fields; Holistics generates AQL, then SQL, runs it on the database, and renders with the visualization settings. — [Explore Data](https://docs.holistics.io/docs/data-exploration)
- Documented explore regions:
  - **Dataset fields Panel:** dimensions in black (any type, not aggregated); measures in blue with a sigma icon.
  - **Visualization settings Panel** (handbook label: **Configure panel**): chart type; field slots that change with the chart (column: X, Y, optional Breakdown; pie: Values and Labels; pivot: Rows, Columns, Values); format; **Conditions** (drag a field, pick an operator, set a value); row limit.
  - **STYLE > Others:** at least **Show rows with no data** lives here (closed style subsection, not the main field list).
  - **Result Panel:** the rendered visualization.
  - Handbook steps for the visualization interface: chart selector; open Configure; toolbar actions **Analyze, Ask AI, filters, and sort**; **Run** to preview. — [Explore Data](https://docs.holistics.io/docs/data-exploration); [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)
- Row cap with no explicit limit: 1,000,000 rows for exploration / report creation, 100,000 for modeling preview. A set row limit is applied on the query; the docs say the limit is applied before the sort. — [Explore Data](https://docs.holistics.io/docs/data-exploration)
- A field-search release note calls the same field list the **Field panel in Explore modal / dataset explore**. Search matches label or name (case-insensitive, partial), including a name pasted from an AI answer. — [Search fields by label or name](https://docs.holistics.io/release-notes/search-fields-by-label-or-name) (search snippet; date not in the snippet)
- Exploration of an existing report: **enter exploration mode**, add or remove fields, save into the personal workspace. The browser URL updates as fields and filters change; copying that URL shares the unsaved view. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)
- Saving an explore result goes to an existing dashboard or a new one. Development can save only to canvas dashboards. Reporting can save to quick dashboards and canvas dashboards. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- SQL exploration is a separate **SQL editor**, not the dataset drag-and-drop. Admins and analysts see SQL editor in the sidebar bottom section under the September 2026 navigation. — [Explore Data](https://docs.holistics.io/docs/data-exploration); [New navigation](https://docs.holistics.io/release-notes/new-navigation)

**Answer (AI result on the same objects)**

- The handbook's "getting answers" path is **Ask AI**: type a question, review a suggested chart or dashboard, open the related report to explore. Follow-ups: open the chart or AI result, open the **AI side panel**, ask, read the explanation. Dashboard summary: select widgets, ask AI to summarize. An AI-generated chart is hovered, clicked, then opened as a report where filter and drill apply. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)
- AI chat, before writing a new query, searches existing visualizations and dashboards. It can then generate a chart the user refines or saves to a dashboard. It asks for approval before changing any files, and suggests follow-ups. Scope is an @mention (one question) or a pin (whole conversation) of a dataset, dashboard, or visualization. — [Ask questions about your data](https://docs.holistics.io/docs/ai/capabilities)
- An **AI Block** on the canvas is generated prose kept on the dashboard, not a separate answer page. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- The docs do not specify a pixel layout of an AI answer (no named regions such as a fixed chart-plus-narrative card). The behavioral sequence above is what is written down.

**Favorite, personal workspace, pin, schedule**

- **Favorites:** star icon; items land in a **Favorites** section. **Pin dashboards to Homepage** is org-wide and admin-only: ellipsis → **Pin to Org homepage as button**, or Admin settings → **Custom homepage** for a full view of the dashboard inside Home. — [Search & Bookmark](https://docs.holistics.io/docs/find-organize/search-and-bookmark)
- Three workspace areas: **Public workspace** (shared); **Shared with me** (others' personal folders, dashboards, and reports; non-admins view-only; admins have extra management); **Personal workspace** (own folders, dashboards, and reports; visible to the owner and admins until shared; share recipients can view but not modify). — [Permission system](https://docs.holistics.io/docs/admin/permission-system)
- Admins open other people's personal workspaces via **Members' Spaces** in the left sidebar in Reporting. — [Manage users' personal content](https://docs.holistics.io/docs/admin/manage-users-personal-content) (search snippet)
- The pages opened do not use the label "personal collection".
- Roles, in order of the permission check: Admin, Analyst, Explorer, Viewer. Then workspace boundary, then object access (data source, dashboard), then row/column/date data access. Share inside the app is **Share → Share by Users/Groups**, or an **All users** tag. — [Permission system](https://docs.holistics.io/docs/admin/permission-system)
- Creating a schedule requires default role Admin or Analyst. The end-user handbook tells business users to ask the data team to set up schedule, shareable links, and alerts. — [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data); [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)

**Sidebar, dated 16 September 2026 (4.0 workspaces get it by default; earlier versions keep the previous navigation)**

- One sidebar for the app. Reporting and Development are modes; the sidebar stays put and its contents change. Admins and analysts: both modes, plus SQL editor, Embedded analytics, and Resources in the bottom section. Explorers: datasets and dashboards, with favorites, search, and create in the top row. Viewers: dashboards they can access, with favorites and search in the top row. — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- A 5 February 2024 release note documents `Ctrl+\` / `Cmd+\` to toggle the sidebar. That note is older than the September 2026 navigation. — [Toggle sidebar using hotkey](https://docs.holistics.io/release-notes/2024-02-hotkey-open-panel) (search snippet)

**Always on the surface vs opened**

- On the published dashboard, the docs put these on the page itself: the canvas (or the active tab), filter/control blocks the author left on the canvas, tab labels, Export, Refresh near the title, the widget info icon, and the sidebar (role-dependent: favorites and search in the top row).
- On hover or right-click, not painted as page chrome: visualization **toolbar** (filter icon on hover; handbook also names Analyze, Ask AI, filters, sort); right-click on a data point, axis label, legend, or table cell.
- Opened rather than always shown: **Configure** / visualization settings (including **STYLE > Others**), the **controls & filters panel**, the **AI side panel**, filter-block settings, Calculation Builder vs Formula, the Export and Share menus, and Development-only code. The controls-panel opener is not named in the pages fetched.

### Inferences

- A viewer’s primary screen is one dashboard canvas. Explore, Ask AI, underlying data, and export are modes or menus on that dashboard or on the report inside it. A second route that redraws the same chart as a different "answer screen" would duplicate what these docs already hang off the chart and the report.
- "Personal collection" in another product maps here to personal workspace plus Favorites, which are different: one is a private folder of objects, the other is a star list. Pin-to-home is a third, org-wide, full-view or button on Home.
- The September 2026 sidebar makes Reporting vs Development a mode switch, so an analyst does not need a separate app shell to build. Viewers never see Development, datasets, or create.

### Gaps

- Exact control that opens the controls & filters panel.
- Pixel layout of an Ask AI answer (regions, always-visible vs collapsed).
- Whether Configure stays open during exploration mode or is a drawer. The handbook only says "open" it.
- URLs of the Holistics 2.0 and 3.0 doc sites (linked from the 4.0 home, not expanded in the fetch).
- Whether "Report/Widget" in search is a stored object type or a label for a visualization block. Both words are used; the canvas model is the block.

## How does exploration work from a chart, and where does a missing definition go?

### Takeaway

From a chart the user right-clicks or uses **Analyze** to break down or drill down, hovers the toolbar to filter that widget, and chooses **view underlying data** for the rows behind a number. Drill-through is a separate, pre-built jump to another dashboard. A calculation the dataset does not have is an **ad-hoc field** on the report (purple). An analyst in Development reviews it and can **Promote** it to a dataset metric or dimension. The ad-hoc fields FAQ still says that conversion is impossible; that contradicts the promotion page.

### Cited Findings

**From a chart, no extra dashboard (4.0 current)**

- **Break down:** split a metric by any dimension. Right-click the chart or use **Analyze** in the toolbar. **Drill down:** a filtered breakdown of one data point; right-click, select drill-down, chart filters to that item and breaks down by the chosen dimension; another click goes one level deeper. Both work with zero configuration. Supported: line, column, bar, area, combination; pie, donut, pyramid, funnel; pivot table; conversion funnel is break down only. Access: users who can explore the dataset (typically Explorer, Analyst, Admin). Analyst or Admin can customize or disable. Not supported in shareable links. — [Drill down & break down](https://docs.holistics.io/docs/interactions/drill-down)
- Default dimension list is every dimension on the dataset. Analysts can group and order them in Development at dataset `context > analysis > breakdown > group` or, overriding that, on the viz block. Group order is the drill hierarchy (example: continent → country → city). The most restrictive of dataset and visualization settings wins. The same groups are context for AI suggestions. — [Drill down & break down](https://docs.holistics.io/docs/interactions/drill-down)
- **Local conditions** affect one visualization and reset on refresh. Right-click axis labels, legend dimension values, or table rows to include/exclude. Right-click metric legend items or table headers for Top N / Bottom N. Right-click a point or cell for comparisons such as greater-than. Hover the widget and use the **filter icon** for several conditions. Local conditions AND dashboard filters. They can target a field that is not drawn on the chart. — [Filter Data](https://docs.holistics.io/docs/filter-data)
- **Cross-filter** (handbook): click a value or segment; related charts filter; click again to clear. The filter-state URL includes cross-filters. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users); [Filter Data](https://docs.holistics.io/docs/filter-data)
- **View underlying data:** click the metric or chart element, choose "view underlying data", inspect a record-level table, export only if permitted. Zero setup. Supported: the drill chart types plus KPI, table, gauge; custom charts need setup. Same explore permission. Shareable-link viewers are Viewer role and do not get it. Multiple named views per metric (example labels **List of Orders**, **List of Users**) are configured in Development under `context > analysis > underlying_data`; views contain dimensions only, not metrics. Visualization-level views override the dataset. Most restrictive enabled flag wins. Those views are also AI context. — [View underlying data](https://docs.holistics.io/docs/interactions/view-underlying-data); [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)
- Widget export includes ad-hoc interactions (block filters, date drill, breakdown). Dashboard-level export does not. — [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data)
- Explore-mode calculations on a metric, from the handbook, without leaving the report: period-over-period, running total, moving calculation, percent of total, trend line, reference line, nested AND/OR conditions, top/bottom N. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)

**Drill-through is the path that leaves the dashboard (search snippet, page not fetched in full)**

- Drill-through is configured on the **target** dashboard: create filters, toggle **Drill-through** on those filters. From the source, the user right-clicks a point; field values are passed as those filters. Source and target reports must come from the same dataset for the automatic case. After arrival, left/right arrows move between dashboards. Disabled on shareable links. Supported chart families listed on that page include table, pivot, line family, pie family, scatter/bubble, and custom charts with setup. KPI is not in that list. — [Drill-through](https://docs.holistics.io/docs/interactions/drill-through) (search snippet); [Shareable Links](https://docs.holistics.io/docs/delivery/shareable-links) (search snippet)

**Missing definition: ad-hoc on the report, then a human promotes it**

- If the formula is not in the dataset, the user creates an **ad-hoc field** on the report with **Calculation Builder** (GUI) or **Formula** (AQL). Switch anytime; some logic is Formula-only. Ad-hoc dimension: any model in the dataset tree. Ad-hoc metric: **Add** in the dataset tree, visualization settings, or the table. Ad-hoc fields are **purple** and typed **Ad-hoc Metric** or **Ad-hoc Dimension**. Dataset fields are **blue**, typed Metric or Dimension. Ad-hoc fields deploy with the canvas dashboard and stay ad-hoc and editable in production. Duplicating a report duplicates them without keeping them in sync. — [Ad-hoc Fields](https://docs.holistics.io/docs/ad-hoc-fields)
- Promotion page (4.0): business users propose a metric by creating the ad-hoc field; analysts review formula, filters, grain, and edge cases; in **Development**, open the dashboard, find the field in visualization settings or the data panel, **`...` → Promote**. It becomes a Dataset Metric or Dataset Dimension reusable on every report of that dataset. Steps: Explore, Create, Review, Promote. — [Promote Ad-hoc Fields](https://docs.holistics.io/docs/modeling/field-promotion)
- A 16 June 2025 release note points at the same promotion feature. Its URL slug is `2025-06-16-looker-holistics-migration`; the visible title in search is field promotion. — [Field promotion release note](https://docs.holistics.io/release-notes/2025-06-16-looker-holistics-migration) (search snippet)
- **Contradiction:** the ad-hoc fields FAQ asks "Can I connvert Ad-hoc Fields into Dataset Fields?" and answers "No, this is currently not possible, although we have plans to work on this in the future." The promotion page, on the same 4.0 docs, documents Promote. These notes do not resolve which page is stale. — [Ad-hoc Fields](https://docs.holistics.io/docs/ad-hoc-fields); [Promote Ad-hoc Fields](https://docs.holistics.io/docs/modeling/field-promotion)
- AI can draft the calculation in plain language ("Create metrics with AI"): the user sees how it was built in the chat, may open it in Calculation Builder, and saves when the logic is right. Example: a ratio reuses existing metrics or creates the pieces. The quick-start page does not say whether that save is ad-hoc or a dataset field. — [Calculation builder quick start](https://docs.holistics.io/docs/calculation-builder/quick-start) (search snippet)
- Dataset-building AI (Development) can define metrics, dimensions, relationships, and drill-down / underlying-data configuration. Chat "asks for your approval before changing any files." — [Build datasets](https://docs.holistics.io/docs/ai/capabilities/build-datasets) (search snippet, short page); [Ask questions about your data](https://docs.holistics.io/docs/ai/capabilities)
- Metric meaning shown to readers is the definition on the widget info icon and, in the dataset, the same definitions inline. That is display of an existing definition, not the promotion flow. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)

### Inferences

- The governed definition lives on the dataset. The report can carry a purple ad-hoc field without a second modeling screen for the business user. The human approval step the promotion page describes is an analyst action in Development (`...` → Promote), not an end-user button in Reporting.
- If the FAQ is the later text, promotion may have been withdrawn and the promotion page left up. If the promotion page is later, the FAQ is stale. A product should not treat either sentence as sole truth until that conflict is checked on a live 4.0 tenant.
- Drill down and underlying data are interactions on the chart. Drill-through is the one that navigates to another dashboard, so it is the case where a second screen is intentional.

### Gaps

- Whether AI "save" of a new metric writes an ad-hoc field or a dataset field.
- Which of the two ad-hoc conversion statements is current on 13 December 2026.
- The exact right-click menu labels for drill down vs break down vs view underlying data (handbook uses the words; the drill page says "select drill-down" without listing the full menu).
- Whether Viewers can use dashboard filter controls. Export scheduling is Admin/Analyst. Drill and underlying data require explore permission. The handbook still marks several filter tasks "All users".

## What does the AI analyst do, and what does it refuse to do?

### Takeaway

Holistics AI turns a natural-language question into **AQL against the governed semantic layer**, then Holistics compiles that AQL to SQL and runs it as the asking user. It can answer, reuse an existing chart or dashboard, edit Development files after approval, and summarize widgets. It does not get its own database login, and the provider is documented as unable to write or execute SQL. Viewers do not get AI. Embed Ask AI only sees datasets listed in the embed payload.

### Cited Findings

**What it does (4.0 current)**

- Chain written on the AI overview: people define logic once in AML and AQL; AI generates AQL, not SQL, reusing metric definitions; Holistics compiles AQL to SQL deterministically and runs it. The overview contrasts this with tools that emit SQL against raw tables and "guess" joins and metric meaning. — [What is Holistics AI](https://docs.holistics.io/docs/ai)
- Works in Reporting and Development. Capabilities listed: ask questions; search existing visualizations and dashboards before a new query; generate a visualization and save it to a dashboard; build or edit a dashboard from a prompt, sketch, or plan doc; edit Development files (datasets, dashboards, organization context, AI skills, AI tasks); call AI skills and AI tasks; @mention or pin context; attach files and images; clarify when ambiguous; **ask for approval before changing any files**; suggest follow-ups; how-to guidance. — [Ask questions about your data](https://docs.holistics.io/docs/ai/capabilities); [What is Holistics AI](https://docs.holistics.io/docs/ai)
- Handbook UI: **Ask AI**; suggested chart or dashboard; **AI side panel** on a chart; summarize selected widgets; org custom context shapes the answer; share an AI conversation by link inside the company. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)
- Context sources: semantic and reporting layers (admins, analysts, explorers); custom context in `context.aml` (admins and analysts; also Organization Settings > AI Settings); AI skills; conversation context (the user); built-in product knowledge, AQL foundations, and AI role and scope (Holistics Engineering). — [What AI Uses for Context](https://docs.holistics.io/docs/ai/context/overview) (search snippet); [Custom Context](https://docs.holistics.io/docs/ai/context/custom-context) (search snippet)
- Attachments release note: images (PNG, JPG, WebP, GIF, SVG) and text/code (TXT, MD, HTML, CSV, JSON, XML, SQL). Uses named there include rebuilding a dashboard from a screenshot, drafting metrics from a spec for a person to review and approve, and comparing to an attached budget. — [AI chat attachments](https://docs.holistics.io/release-notes/ai-chat-attachments) (search snippet; date not in the snippet)
- Build-datasets capability: natural language creates and modifies datasets, including relationships, metrics, dimensions, and drill-down and underlying-data configuration. — [Build datasets](https://docs.holistics.io/docs/ai/capabilities/build-datasets) (search snippet)

**Permissions and what it does not do (4.0 current unless noted)**

- Queries run as the requesting user. User roles, row-level permissions, and column-level permissions apply as in normal use. With **Redact data for AI**, the semantic layer can return less to AI than to the person (example label `Redacted for AI` on customer emails). — [AI Data Access & Policy](https://docs.holistics.io/docs/ai/data-access-and-policy)
- The AI provider "does not have direct access to your database" and "cannot write or execute SQL directly: it generates AQL only, which Holistics executes through standard permission controls." Sample data and result data go to the provider only if enabled under **Organization settings > AI settings > Data access**. — [AI Data Access & Policy](https://docs.holistics.io/docs/ai/data-access-and-policy)
- Data types: metadata (always, for data features: titles, labels, descriptions, text blocks, types, relationships, formulas, chart settings, AQL, git commit messages); sample data (optional); result data (optional, CSV or image). "Get instructions" uses none of the three. Conversations are stored 30 days, then deleted, encrypted at rest. Default provider is OpenAI with Zero Data Retention, no training, no API call logging. Bring-your-own LLM is offered. — [AI Data Access & Policy](https://docs.holistics.io/docs/ai/data-access-and-policy); [What is Holistics AI](https://docs.holistics.io/docs/ai)
- Who can use it: Viewer **not available** ("Coming soon" for Viewer access). Explorer and Analyst only if an admin grants it. Admin always, including MCP, and that cannot be turned off. Grants are **In-app only** (default) or **In-app & MCP**. Effective access is the broadest grant. Managed at Organization settings → AI settings → User access. — [Who Can Use AI](https://docs.holistics.io/docs/ai/user-access) (search snippet)
- Embed Ask AI: `settings.ai.enabled: true`, and at least one dataset in `objects.datasets`. It can query only those datasets. It runs as the embed user, so embed row-level permissions apply. The embed page says this is on select plans. A warning says that with no dataset, Ask AI cannot answer. — [Conversational analytics (AI) in embedding](https://docs.holistics.io/embedded/ask-ai) (search snippet); [Embed payload reference](https://docs.holistics.io/embedded/parameters-reference) (search snippet)
- File changes wait for user approval. The capabilities page does not say the model may publish to `master` by itself. — [Ask questions about your data](https://docs.holistics.io/docs/ai/capabilities)

**Not documented in those words**

- No fetched page says the product "refuses to write a whole new BI stack". What is written is that AI edits Holistics objects (datasets, dashboards, context, skills) and emits AQL that Holistics runs. A data app is mentioned only as the place for calculators and what-if views, not as something AI is forbidden to build.

### Inferences

- "Does not bypass permissions" is documented: same user, same row/column rules, optional redaction that only narrows AI, embed allow-list of datasets, Viewer excluded, provider has no SQL execution.
- "Does not write a second BI stack" is an inference from "it generates AQL only" plus "asks for approval before changing any files" inside Development. The docs do not describe a refusal message for an out-of-product request.

### Gaps

- The exact approval UI (button label, diff, who may approve a dataset change versus an ad-hoc field).
- Whether a Reporting user without Development can have AI create a dataset metric, or only an ad-hoc field / a personal dashboard.
- A documented refusal list (topics, SQL, permission errors shown to the user).

## Which delivery channels are documented, and which are add-ons rather than the workspace?

### Takeaway

The workspace is Reporting (and Development for builders). **Export** on the dashboard can download a file or send the same dashboard to **email, Slack, Google Sheets, SFTP, or Telegram**. Schedules are Admin/Analyst. Slack, Sheets, and SFTP need a connection first. Shareable links, public iframe embed, and Embedded Analytics are ways to show that dashboard outside the app. Embedded Analytics is a separate sidebar entry for admins and analysts, and several embed/AI options are plan-gated.

### Cited Findings

**On the dashboard (4.0 current)**

- **Export** (top right) saves the dashboard as PDF, PNG, or Excel, including dashboard filters and date-drill controls. A widget context menu exports PDF, Excel, CSV (raw), CSV (formatted), PNG, JPEG, SVG. On-demand export may use cache. Scheduled delivery bypasses cache and queries the database. — [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data)
- Destinations listed on that page: **Send to Email, Send to Slack, Send to Google Sheets, Send to SFTP, Send to Telegram**. Schedule permission: Admin or Analyst. — [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data)
- Download restriction is **Security Compliance Suite (SCS) and Enterprise**, turned on via support. Storing export files in the customer's own S3 is **Enterprise** (default is Holistics S3, encrypted, removed after 24 hours). — [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data)

**Email (4.0 page; setup path may predate the new sidebar)**

- Dashboard: **Export > Send to Email**. Form: Title, Recipients (comma-separated), optional Controls (existing Filters, Period Comparison, Date Drill only; does not change the dashboard; cannot add controls), export whole dashboard or tabs or widgets, frequency (every X hours, daily, weekly, monthly, …), attachments PNG, PDF, CSV, Excel (.xlsx), or inline widgets, HTML subject/body with variables such as `{{$dashboard_title}}` and `{{$today}}`, optional failure recipients. Also **Export > Manage Schedules**, **Settings > Data Schedules**, and **Tools icon > Schedules > Email Schedules** (the Tools-icon path is possibly pre–September 2026 chrome). Third-party email; up to 3 retries. A schedule on the 31st does not run in shorter months. — [Email Schedules](https://docs.holistics.io/docs/delivery/email-schedules) (search snippet)

**Slack (search snippet)**

- Prerequisite: workspace connected to Slack. **Export > Send to Slack**. Channel or a channel ID for unlisted/private channels. Optional skip when exported tabs have no data (text and filter blocks do not count). PNG or PDF of the dashboard or tabs. Same "existing controls only" rule. Slack markup in the message. — [Export to Slack](https://docs.holistics.io/docs/delivery/slack-schedules) (search snippet)

**Google Sheets (search snippet)**

- **Export > Send to Google Sheets**. First use authorizes Google Drive. Exports **underlying data only**, not charts or pivot tables. Cap 15,000 records per execution. Each widget maps to its own worksheet. — [Export to Google Sheets](https://docs.holistics.io/docs/delivery/google-sheets) (search snippet)

**SFTP (search snippet)**

- Connection is created on an **Integrations** page (host, port, root path, user/password or Holistics public key), not inside the dashboard. **Export > Send to SFTP**. One widget per schedule in the form description. CSV or Excel; destination file is overwritten. Writes via a temp path `$REMOTE_PATH/.holistics_tmp/` then moves. — [Export Reports to SFTP](https://docs.holistics.io/docs/delivery/sftp-schedules) (search snippet)

**Telegram**

- Named only as **Send to Telegram** on the export overview. No Telegram page was fetched, so schedule fields are unknown. — [Export & Sharing Data](https://docs.holistics.io/docs/delivery/export-data)

**Sharing that is not the logged-in workspace**

- In-app: **Share → Share by Users/Groups** (view or edit). — [Permission system](https://docs.holistics.io/docs/admin/permission-system)
- **Share → Shareable Link** (search snippet; the export page says recipients need no Holistics account). Password per link. Enforcing a password on every link is SCS-only, and while that is on, only Admins can create links. Each link can carry its own permission condition (row filter). Drill-through is disabled. Manage-all UI is **Tools > Shareable Links** on the app header (possibly pre–September 2026 chrome). — [Shareable Links](https://docs.holistics.io/docs/delivery/shareable-links) (search snippet)
- **Public embedding** is that shareable link in an iframe. The page says it is viewable without authentication and points secure/internal embedding at Embedded Analytics. — [Public Embedding](https://docs.holistics.io/docs/delivery/public-embedding) (search snippet)
- **Embedded Analytics** is its own area. September 2026 navigation puts it in the sidebar bottom section for admins and analysts, not in the viewer sidebar. Payload lists dashboards and optional datasets, or an Embed Portal. Adding datasets unlocks exploration, drill-down, and view underlying data, and lets Ask AI query them. Row rules in the payload can only narrow access. Self-serve exploration and embed Ask AI are "select plans". The frontend loads an iframe. — [New navigation](https://docs.holistics.io/release-notes/new-navigation); [Self-serve exploration](https://docs.holistics.io/embedded/self-serve-exploration) (search snippet); [Embedded Analytics](https://docs.holistics.io/embedded) (search snippet); [Embed payload reference](https://docs.holistics.io/embedded/parameters-reference) (search snippet)
- Handbook: alerts can target email, Slack, or webhook, and the business user is told to ask the data team. Schedule, shareable links, and "actions" into other systems are the same pattern. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users)
- Canvas settings also list shareable links and embedded analytics as dashboard settings sections. — [Canvas Settings](https://docs.holistics.io/docs/dashboards/settings) (search snippet)

### Inferences

- Core workspace for an end user is the sidebar plus the dashboard in Reporting. Email, Slack, Sheets, SFTP, and Telegram are export destinations of that dashboard. Sheets and SFTP need an integration record first, so they are optional plumbing, not a second place to browse reports.
- Embedded Analytics and public embed are optional surfaces outside the workspace. The docs still render the same dashboard (and, if datasets are included, the same explore). A product that builds a separate "embed app" with its own chart screen would duplicate the dashboard.
- The handbook's "ask your data team" is the end-user contract: viewers consume; analysts schedule.

### Gaps

- Telegram schedule form (no page fetched).
- Whether the Tools-icon and app-header entry points still exist after the 16 September 2026 navigation.
- A single page that ranks channels as "core" vs "add-on". Plan gates above are the documented split.

## Which UI patterns repeat, and what would be a duplicate screen?

### Takeaway

The repeating shell is one sidebar whose contents depend on role and on Reporting vs Development. The repeating canvas is blocks, optional tabs, and controls placed on that canvas. Explore, filters, drill, underlying data, and Ask AI open from the chart or from a mode on the report. A second screen that shows the same chart with the same controls would duplicate the dashboard. Holistics already treats the quick dashboard as that kind of legacy duplicate.

### Cited Findings

- Sidebar modes and role-based top row (favorites, search, create) and bottom section (SQL editor, Embedded analytics, Resources): [New navigation](https://docs.holistics.io/release-notes/new-navigation) (16 September 2026).
- Search is keywords against title and description, optional title-only, filters by type (Dashboard, Report/Widget, Dataset, Folder) and by tags. Endorsed items sort first. Archived items are hidden unless **Show archived items** is on. No page fetched describes a command palette or a `Cmd+K` launcher. — [Search & Bookmark](https://docs.holistics.io/docs/find-organize/search-and-bookmark)
- Tabs are a layout of one dashboard, with the tab control next to the title. A single tab looks like a canvas. — [Tabs](https://docs.holistics.io/docs/dashboards/tabs)
- The same drag-and-drop explore is documented for a dataset in the app, for exploration mode on a report, and for embed users when the payload includes the dataset. — [Explore Data](https://docs.holistics.io/docs/data-exploration); [End Users Handbook](https://docs.holistics.io/docs/guides/end-users); [Self-serve exploration](https://docs.holistics.io/embedded/self-serve-exploration) (search snippet)
- Ask AI is a chat, a side panel on a chart, a dashboard summarize action, an AI Block on the canvas, and an embed flag. The handbook's next step after an AI chart is to open the report. — [End Users Handbook](https://docs.holistics.io/docs/guides/end-users); [Ask questions about your data](https://docs.holistics.io/docs/ai/capabilities); [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Quick dashboard vs canvas dashboard is the documented overlapping pair. New accounts since 10 February 2026 do not get a new quick dashboard. Both can remain side by side on older accounts. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Home can show a pinned dashboard **in full view** inside Home, which is a second place that renders the same dashboard on purpose. — [Search & Bookmark](https://docs.holistics.io/docs/find-organize/search-and-bookmark)
- Development and Reporting can both open a public canvas dashboard. Development adds the code editor; Reporting is the visual editor only. Personal dashboards are edited on `members-spaces/dev`, not on a personal copy of the modeling UI. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards); [Workspace management](https://docs.holistics.io/docs/development/workspace-management) (search snippet)
- Data apps are called out only when the layout cannot express custom logic. That is a different surface, not a second copy of the dashboard. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)

### Inferences

- A duplicate screen, in this product's terms, would be: a standalone "answer" page that repeats the chart, the filters, and drill instead of opening the report; a separate explore app beside the dashboard; a viewer-facing Development; or a delivery channel that is its own report browser. The docs keep those as menus, a side panel, a mode, or an export of the dashboard.
- Patterns safe to share across "show data" and "show a report": sidebar with search and favorites; one canvas; tabs as views of that canvas; filter controls as blocks on it; chart toolbar and right-click for drill, filter, and underlying rows; Ask AI as a panel on that chart. Personal workspace is a folder scope, not a new layout.
- Command search: not found. The documented finder is sidebar search plus field search inside explore.

### Gaps

- No screenshot transcription of the September 2026 sidebar (item order below the top row, names of sections).
- No `Cmd+K` or command-palette page in the searches run.
- Mobile layout is described in AML (`mobile` block) and mentioned for tabs, but the mobile viewer chrome was not fetched.

## URLs

### Fetched in full

- https://docs.holistics.io/docs/
- https://docs.holistics.io/docs/dashboards
- https://docs.holistics.io/docs/data-exploration
- https://docs.holistics.io/docs/interactions/drill-down
- https://docs.holistics.io/docs/ai/capabilities
- https://docs.holistics.io/docs/find-organize/search-and-bookmark
- https://docs.holistics.io/docs/delivery/export-data
- https://docs.holistics.io/docs/guides/end-users
- https://docs.holistics.io/docs/filter-data
- https://docs.holistics.io/docs/interactions/view-underlying-data
- https://docs.holistics.io/docs/ai
- https://docs.holistics.io/docs/ai/data-access-and-policy
- https://docs.holistics.io/docs/modeling/field-promotion
- https://docs.holistics.io/docs/ad-hoc-fields
- https://docs.holistics.io/docs/admin/permission-system
- https://docs.holistics.io/docs/dashboards/tabs
- https://docs.holistics.io/release-notes/new-navigation
- https://docs.holistics.io/release-notes/2025-09-controls-filters-panel
- https://docs.holistics.io/docs/filters

### Seen as search snippets, not fetched in full

- https://docs.holistics.io/reference/aml/canvas-layout
- https://docs.holistics.io/reference/aml/dashboard
- https://docs.holistics.io/docs/dashboards/settings
- https://docs.holistics.io/docs/canvas-dashboard/build-similar-dashboards
- https://docs.holistics.io/embedded/self-serve-exploration
- https://docs.holistics.io/embedded/ask-ai
- https://docs.holistics.io/embedded/parameters-reference
- https://docs.holistics.io/embedded/row-level-permissions
- https://docs.holistics.io/embedded
- https://docs.holistics.io/docs/calculation-builder/quick-start
- https://docs.holistics.io/docs/guides/calculation-builder
- https://docs.holistics.io/release-notes/ai-chat-attachments
- https://docs.holistics.io/docs/ai/capabilities/build-datasets
- https://docs.holistics.io/docs/delivery/email-schedules
- https://docs.holistics.io/docs/delivery/sftp-schedules
- https://docs.holistics.io/docs/delivery/google-sheets
- https://docs.holistics.io/docs/delivery/slack-schedules
- https://docs.holistics.io/docs/development/workspace-management
- https://docs.holistics.io/docs/admin/manage-users-personal-content
- https://docs.holistics.io/docs/ai/context/overview
- https://docs.holistics.io/docs/ai/context/custom-context
- https://docs.holistics.io/docs/ai/user-access
- https://docs.holistics.io/docs/interactions/drill-through
- https://docs.holistics.io/release-notes/2025-06-16-looker-holistics-migration
- https://docs.holistics.io/release-notes/search-fields-by-label-or-name
- https://docs.holistics.io/release-notes/2024-02-hotkey-open-panel
- https://docs.holistics.io/docs/delivery/shareable-links
- https://docs.holistics.io/docs/delivery/public-embedding
- https://docs.holistics.io/docs/admin/user-attributes
- https://docs.holistics.io/docs/from-others/looker
