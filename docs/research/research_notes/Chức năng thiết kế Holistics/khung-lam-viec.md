# Holistics product information architecture (4.0 docs)

Research date: 13 December 2026. Site studied: Holistics Docs (4.0), starting at https://docs.holistics.io/docs/. The docs homepage says this site covers 4.0 and points older installs at separate 2.0 and 3.0 doc sites. Those older sites were not used.

Dated pages in this slice: [New navigation](https://docs.holistics.io/release-notes/new-navigation) is dated **16 September 2026**. [View item's metadata from sidebar](https://docs.holistics.io/release-notes/2025-11-07-view-item-metadata-from-sidebar) is dated **7 November 2025** (before the new-navigation note). The other pages fetched did not show an updated date in the page body. Where an older page and the 16 September 2026 note disagree about chrome (header vs sidebar), both are recorded.

A modeling language and a query language exist in the product. The docs say the query language compiles to warehouse SQL. This note does not treat either language as something to add beside an existing compiler.

## What is the top-level container, and what sits inside it?

### Takeaway

The tenant is one Holistics workspace. Inside it, people see three content areas (Public workspace, Personal workspace, Shared with me), while analysts author one Git-backed project of models, datasets, and dashboards. A data source is a warehouse connection managed under Settings, not the container those objects live in.

### Cited Findings

- The admin section describes operating “your Holistics workspace.” User management is “the users in your Holistics tenant.” — [Administration overview](https://docs.holistics.io/docs/admin); [Manage users](https://docs.holistics.io/docs/admin/manage-users)
- Permission checks run in this order: (1) signed-in role Admin / Analyst / Explorer / Viewer, (2) workspace boundary, (3) object-level access to a data source or dashboard, (4) row, column, and date access inside a dataset. A deny at a higher layer stops the lower checks. — [Permission system](https://docs.holistics.io/docs/admin/permission-system)
- Three content areas, with those exact names: **Public workspace** (company shared space; “certain accounts” in the tenant have access); **Shared with me** (personal folders, dashboards, and reports others shared; non-admins are view-only); **Personal workspace** (own folders, dashboards, and reports; visible to the owner and to admins until shared; people you share with can view and cannot modify). — [Permission system](https://docs.holistics.io/docs/admin/permission-system)
- A second page names two workspace types and what they hold: **Public workspace** = shared dashboards, datasets, and models; **Personal workspace** = each member’s private dashboards and experiments. Admins browse every personal workspace through **Members' Spaces** in Reporting. Day-to-day create, edit, and delete of dashboards happens in Reporting; Holistics commits that to the underlying branch. Development is for work Reporting cannot do (example given: renaming a metric used by many dashboards). — [Workspace management in Development](https://docs.holistics.io/docs/development/workspace-management)
- Git mapping on that page: Public `master` is production and is what end users see in Reporting (dashboards, datasets, and models). Dev branches merge into `master` on publish. Personal `members-spaces/prod` is read-only, dashboards only, and is what members see in Reporting. Personal `members-spaces/dev` is where personal dashboards are edited in Development. `members-spaces` branches contain only dashboards; the datasets and models they use live on `master`. — [Workspace management in Development](https://docs.holistics.io/docs/development/workspace-management)
- Quickstart layers, in order: **Data Sources** (database connections) → **Modeling** (data models, datasets) → **Reporting** (explorations, ad-hoc reports, dashboards). Publishing makes models, datasets, and dashboards available in the Reporting tab. — [Quickstart](https://docs.holistics.io/docs/quickstart)
- A **project** is “a collection of files” for the modeling layer (data models, datasets, relationships) and the reporting layer (dashboard, visualization). Each project has one Git repository (Holistics-managed by default, or an external provider). Typical tree: `models/*.model.aml`, `datasets/*.dataset.aml`, `dashboards/*.page.aml`, `README.md`. A suggested layout puts a `data_source` folder around `datasets` and `models` so different connections stay in different parent folders. — [Project structure](https://docs.holistics.io/docs/development/project)
- File-to-object map in the Development workspace: `model_name.model.aml` = Data Model; `dataset_name.dataset.aml` = Dataset; `dashboard_name.page.aml` = Canvas Dashboard; `relationships.aml` = Model Relationships; `schedules.aml` = Query Model Persistence Scheduling; `file_name.md` = Markdown. Other extensions can exist as files and have no product meaning. — [Development workspace](https://docs.holistics.io/docs/development/aml-studio)
- Concept table: **Data Source** = a connection to a SQL database (examples named: Snowflake, BigQuery, Redshift, Databricks); Holistics queries it and does not copy raw data. **Data Model** types named: Table, Query, Import. **Dataset** = curated models plus relationships; “the unit of self-service”; dashboards and charts build on datasets. **Dashboard** = charts and content blocks; also stored as code. **Relationship**, **Dimension**, and **Measure** sit on models. A metric is defined at dataset level. The query language compiles deterministically to warehouse-native SQL. — [Key concepts](https://docs.holistics.io/docs/key-concepts)
- All charts are created from a dataset. A dataset is created in Development (`+` next to a folder → **Add Dataset**), then appears as `my_dataset_name.dataset.aml`. Dataset parts named on that page: metadata (labels, descriptions, owners, data source), included models, relationships, metrics, cross-model dimensions, and a dataset view that groups how the dataset looks. Datasets are shared one by one; folders can share many dashboards or reports at once, and that folder-share does not apply to datasets. — [Dataset](https://docs.holistics.io/docs/datasets)
- Data connections are managed at **Setting > Data Sources** (page title: Data Connection Management). The screen is a Data Source Dashboard with `+New Data Source`, columns **Share With**, **Used In**, and **Status**, plus a default schema. Admins have access to every data source and must share a source with analyst users before those analysts can build from it. Analysts cannot edit a data source. A source cannot be deleted while models, imports, transforms, reports, filters, or the default flag still use it. — [Data Connection Management](https://docs.holistics.io/docs/data-source-management); sharing data sources “from the Manage Data Sources page” is also stated in [Permission system](https://docs.holistics.io/docs/admin/permission-system)
- Quickstart names two model types in the UI: **Table Model** (maps to a table) and **Query Model** (custom SQL). Models can be made in a visual GUI or in the Development workspace. — [Quickstart](https://docs.holistics.io/docs/quickstart)
- Two dashboard types: **Canvas dashboard** (current) and **Quick dashboard** (legacy). Quick dashboard is deprecated for accounts created since **10 February 2026**. Existing accounts can turn it off in Administration settings. After that, existing quick dashboards can still be viewed, edited, and deleted, and new ones cannot be created. Converting a quick dashboard makes a second dashboard; the original stays. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Canvas dashboard parts: blocks (Text, Visualization, Control such as Filter / Period Comparison / Date Drill, AI Block, Reused block) and three layouts (**Canvas layout**, **Tab layout**, **HTML layout**). Calculators and what-if views are a separate object: a data app. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- User Management is not the Settings gear. Path given: **Team Profile Dropdown → Users**. Statuses: Active, Pending, Deleted, and **Public** (a non-person user for embedded dashboards and shareable links; can only view those; cannot use Holistics functions). Groups: **Menu → Groups**. — [Manage users](https://docs.holistics.io/docs/admin/manage-users)

### Inferences

- “Workspace” is used for two different containers. Admin pages mean the tenant. Content pages mean Public vs Personal (and Shared with me). The project is a third container: the file tree inside Development, one Git repo, holding models, datasets, and dashboards for the public production branch.
- The role matrix says “team workspace” and “between personal and team workspace” ([User roles](https://docs.holistics.io/docs/admin/user-roles)). Other pages say “Public workspace.” The docs never state that those two strings are the same area.
- Data sources sit beside the project, referenced by name from a dataset (`data_source_name` in the dataset example), and are administered from Settings. They are not a sidebar root for viewers.

### Gaps

- No page states whether one tenant holds one project or many. Every project page speaks of “a project” / “your project” and one Git repository.
- No page draws the tenant → project → data source diagram in one place. The nesting above is assembled from the pages cited.
- [Workspace management](https://docs.holistics.io/docs/development/workspace-management) and [Canvas Dashboard](https://docs.holistics.io/docs/dashboards) say personal canvas dashboards live on `members-spaces` branches and are edited in Development on `members-spaces/dev`. [Quickstart](https://docs.holistics.io/docs/quickstart) FAQ says the opposite: “Personal Canvas dashboards can only be viewed and edited in Reporting, not in Development,” and that support for them in Development is still under consideration, with a support-email workaround. Neither page shows an updated date. Both claims are left standing.
- No fetched page lists every object that can appear inside a personal workspace versus a public one beyond dashboards (personal branch is “dashboards only”) versus the permission page’s “folders, dashboards, and reports.”

## What does the left sidebar show in each mode, with the exact labels from the docs?

### Takeaway

As of the 16 September 2026 note, one sidebar stays on screen and its contents swap between two modes named **Reporting** and **Development**. The note names the bottom tools **SQL editor**, **Embedded analytics**, and **Resources** for admins and analysts. It does not publish a full item-by-item sidebar for either mode. Older pages still tell you to open Development from a header button and SQL Editor from the top navigation bar.

### Cited Findings

- 16 September 2026: one universal sidebar; “the black header is gone.” “The sidebar is where you browse content, switch tabs, and find the key actions.” For data builders, **Reporting** and **Development** are “two clear modes in the sidebar.” The sidebar stays put; its content changes with the mode. Version 4.0 workspaces get this navigation by default. Earlier versions keep the previous navigation. — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- Same note, role split of what the sidebar shows:
  - Admins and analysts: both environments, with **SQL editor**, **Embedded analytics**, and **Resources** in the bottom section.
  - Explorers: datasets and dashboards, with favorites, search, and create in the top row.
  - Viewers: the dashboards they have access to, with favorites and search in the top row.
  — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- Development workspace, opened on an older page “via the Development button in the header.” Panels named there: **Mode toggle** (Production, read-only, vs Development); **Branch selector**; **Code action button** (Pull, Commit, Publish); **Project Explore** (navigation tree on the left, file content on the right); **Project Settings** (link the project to an external Git provider); **Source Control** (review changes, restore versions, delete branches). — [Development workspace](https://docs.holistics.io/docs/development/aml-studio)
- Inside the Development page, **Development Mode** and **Production Mode** are two views of the code, toggled on that page. Production Mode is read-only. Publish is “on top top right corner.” Published `master` changes “are automatically applied to the Reports, Dashboards (in Reporting tab).” — [Development Mode, Production Mode and Deployment](https://docs.holistics.io/docs/development/dev-prod-mode)
- Quickstart: switch the toggle from **Production Mode** to **Development Mode** inside the Development workspace. After publish, datasets “appear in the Reporting tab.” — [Quickstart](https://docs.holistics.io/docs/quickstart)
- **Members' Spaces**: “in the left sidebar in Reporting environment.” It lists personal workspaces of all users. Default filter: active users whose personal workspaces contain content. Three-dot menu next to Members' Spaces can enable **Deleted users** and **Empty member spaces**. — [Manage users' personal content](https://docs.holistics.io/docs/admin/manage-users-personal-content)
- **Home** keeps URL `/home` and “its usual … nav item.” Home sections, exact names: **Ask AI or Search** (always on; Ask AI if AI is enabled, otherwise a search box; cannot be hidden or moved); **Pinned dashboards** (on by default); **Recents and favorites** (on by default); **Browse** (on by default; “your organization's content, to browse by workspaces”). Hiding a Home section does not remove it from the product: “Users can still reach their recents, favorites, and folders from the left navigation.” — [Custom homepage](https://docs.holistics.io/docs/admin/custom-homepage)
- Search matches title and description, or title only. Type filters, exact labels: **Dashboard**, **Report/Widget**, **Dataset**, **Folder**. Also filter by tags. **Endorsed** items sort to the top. **Archived** items are hidden unless **Show archived items** is on. **Favorites**: items with a star icon, saved in “your Favorites section.” — [Search & Bookmark](https://docs.holistics.io/docs/find-organize/search-and-bookmark)
- 7 November 2025 (before the new-navigation note): hovering an item in the **Reporting sidebar** shows dashboard/dataset metadata without opening the item. — [View item's metadata from sidebar](https://docs.holistics.io/release-notes/2025-11-07-view-item-metadata-from-sidebar)
- SQL Editor page: “accessed from the top Navigation Bar.” Callout: “only available to analysts role.” Later on the same page, non-SELECT SQL is available to “all account types that has access to Query Editor (i.e Admin & Analyst).” — [SQL Editor](https://docs.holistics.io/docs/query-editor)
- Settings chrome, not the content sidebar: “top-right gear icon, or Menu → Settings.” Groups inside that panel: **General Settings**, **Cache**, **Persistence**, **Job Queuing**, **Maintenance Mode**, **Security**, **Single Sign-On**, **IP Whitelisting**. General Settings contents named: organization timezone, week start day, color palettes, data delivery sender/failure recipients, miscellaneous UI toggles. — [Administration overview](https://docs.holistics.io/docs/admin)
- Custom homepage setup path: **Admin settings → Custom homepage**. Pin-from-dashboard action: ellipsis → **Pin to Org homepage as button**. Full-view pin is only in Admin settings. — [Custom homepage](https://docs.holistics.io/docs/admin/custom-homepage)

### Inferences

- Reporting and Development are modes of one sidebar (16 September 2026), not two apps. Development Mode vs Production Mode is a second switch that lives inside the Development workspace and is not the same pair as Reporting vs Development.
- The explorer top row is the only place the docs put the word “create” as a sidebar control. Viewers are explicitly not given create in that note.
- “Favorites” is a section. “Search” is both a top-row control (new navigation) and the fallback contents of the Home block **Ask AI or Search**.
- Pages that still say “header,” “top Navigation Bar,” and “Reporting tab” were not dated. They disagree with the 16 September 2026 note that the black header is gone and that SQL editor sits in the sidebar bottom section. Treat the September 2026 note as the later chrome description, and the header/top-bar sentences as possibly stale.

### Gaps

- No page lists the Reporting tree’s node labels in order (for example whether the roots are literally “Public workspace,” “Personal workspace,” and “Shared with me,” or folders of dashboards). Those three names are workspace areas on the permission page, and only **Members' Spaces** is explicitly “left sidebar.”
- No page lists what is inside **Resources**.
- No page lists the Development-mode sidebar after the September 2026 change (whether Project Explore replaced the old header panels, or those panels stayed above the tree).
- No screenshot in the fetched text enumerates viewer sidebar rows beyond “dashboards they have access to” plus favorites and search.

## Which objects are always visible to end users, and which appear only in development / modeling mode?

### Takeaway

Viewers are described as seeing shared dashboards, favorites, and search. Explorers also see datasets and a create control. Models, the project file tree, Git branches, and code editing are Development-workspace objects for analysts and admins. Data sources, user admin, and most workspace settings are under Settings or the profile menu, not in the viewer tree.

### Cited Findings

- Viewer sidebar, 16 September 2026: dashboards they have access to; favorites and search in the top row. Explorer sidebar: datasets and dashboards; favorites, search, and create. The viewer bullet does not mention datasets or create. — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- Role matrix, “this matrix reflects Holistics 4.0”:
  - Viewer cannot access the Development workspace, cannot CRUD data models, cannot view/explore/build from a dataset, cannot create a dashboard, cannot access SQL Editor.
  - Viewer can view a shared folder and its child folders and dashboards, and can view, filter, cross-filter, drill, and export a shared dashboard.
  - Explorer can view/explore a shared dataset and create widgets, filters, and business calculations; can create a dashboard in the personal workspace or in a folder shared with Edit; cannot access Development; cannot access SQL Editor; cannot CRUD datasets.
  - Analyst and Admin can access Development, CRUD models, integrate Git, restore a version, deploy to production, and access “the Data Modeling layer.”
  — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Home nav item stays for users of the organization. Left navigation still exposes recents, favorites, and folders if those Home sections are turned off. — [Custom homepage](https://docs.holistics.io/docs/admin/custom-homepage)
- Pinned dashboards on Home: only admins pin them; they must sit in the Public Workspace; a user who lacks access does not see that pin. Full view is one Canvas dashboard inside Home. Link buttons can be Canvas or Quick. — [Custom homepage](https://docs.holistics.io/docs/admin/custom-homepage)
- Search type list includes Dataset and Report/Widget as findable types, not only dashboards. The page does not say viewers are excluded from those filters. — [Search & Bookmark](https://docs.holistics.io/docs/find-organize/search-and-bookmark)
- Once published, datasets “appear in the Reporting tab” for drag-and-drop exploration. — [Quickstart](https://docs.holistics.io/docs/quickstart)
- Dataset explore action on a widget: click the widget and choose **Explore Data**. — [Dataset](https://docs.holistics.io/docs/datasets)
- Reporting can edit a canvas dashboard with the visual editor only, “for all authorized users, except for viewers.” Development (admins / analysts) has both a code editor and a visual editor. Saving an explore from Development can only target canvas dashboards. Saving from Reporting can target quick dashboards and canvas dashboards. Public canvas dashboards are “accessible in both Development and Reporting.” — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Development-only file objects (not described as Reporting sidebar roots): data model, relationships file, persistence schedules, markdown. Dataset files are created in Development even though published datasets show up in Reporting. — [Development workspace](https://docs.holistics.io/docs/development/aml-studio); [Dataset](https://docs.holistics.io/docs/datasets)
- SQL Editor is a second explore surface “beside the Dataset,” with its own visualization panel. It is not described as a dataset or a dashboard. Placement conflict: top navigation bar on the SQL page vs bottom sidebar section on the 16 September 2026 note. Audience conflict on the SQL page itself: “analysts role” in the callout vs “Admin & Analyst” in the non-SELECT section. The role matrix gives SQL Editor access to Analyst and Admin only. — [SQL Editor](https://docs.holistics.io/docs/query-editor); [New navigation](https://docs.holistics.io/release-notes/new-navigation); [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Data sources: CRUD and credential management is Admin only. — [User roles](https://docs.holistics.io/docs/admin/user-roles); [Data Connection Management](https://docs.holistics.io/docs/data-source-management)
- Embedded analytics CRUD is Admin only in the role matrix. The 16 September 2026 note still lists **Embedded analytics** in the bottom section for both admins and analysts. — [User roles](https://docs.holistics.io/docs/admin/user-roles); [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- Holistics AI access: Viewer no; Explorer, Analyst, and Admin yes. AI follows the user’s existing permissions. Admins turn AI on or off per user in “Who Can Use AI” (that settings page was not opened). — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Analyst widget data on a dashboard the analyst can open is hidden unless the underlying data source or dataset is shared. Viewer dashboard access is conditioned on the dashboard being shared; the matrix does not repeat the data-source condition on the viewer cell. Folder view for an analyst: widget data hidden unless the data source is shared. — [User roles](https://docs.holistics.io/docs/admin/user-roles)

### Inferences

- End-user navigation that the docs keep even for a viewer is: Home, shared dashboards (including via shared folders), Favorites, and Search. Datasets are an explorer-and-above Reporting object, and models are a Development object.
- A published dataset is one object with two surfaces: the file in Development, and the explore entry in Reporting. Hiding it from a viewer sidebar does not delete it; the role matrix already refuses viewers the explore permission.
- SQL Editor, Embedded analytics, and Resources are builder tools in the bottom of the sidebar (September 2026), not Reporting content nodes. They are absent from the viewer and explorer bullets.

### Gaps

- The November 2025 hover note says the Reporting sidebar shows dataset metadata, and does not say “except viewers.” The September 2026 viewer bullet omits datasets. Whether a viewer sidebar can still contain a dataset node is not spelled out.
- No page says whether viewers see **Browse**, **Members' Spaces**, personal workspace, or **Shared with me** as labeled rows. Members' Spaces is documented as an admin path.
- “Who Can Use AI” was named and not opened, so the control’s exact menu label is unverified.
- No page says Reports/Widgets are their own sidebar nodes. They appear as search types and as children of dashboards. The folder permission talks about “folders, dashboards” and, in the edit row, “folders, reports, and dashboards.”

## How do permissions change what the sidebar shows?

### Takeaway

Role picks the mode and the tool row: viewers and explorers never get Development; only admins and analysts get both modes plus the bottom tools. Object sharing then filters which dashboards, folders, and datasets remain inside Reporting. Admins additionally get Members' Spaces and the Settings gear.

### Cited Findings

- Four roles, exact product names: **Admin**, **Analyst**, **Explorer**, **Viewer (Business User)**. Admin adds user management, data sources, billing, and impersonation. Analyst builds reports, dashboards, models, and datasets on shared data sources, and cannot manage users or connect new data sources. Explorer views and explores shared datasets and dashboards, and can create or edit a dashboard with permission or in the personal workspace. Viewer only views shared reports and dashboards. — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Sidebar consequence of role, 16 September 2026, quoted in the previous section (both modes vs datasets+dashboards+create vs dashboards+favorites+search). — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- Sharing a dashboard or folder: **Share → Share by Users/Groups**. Publishing to the whole org uses the **All users** tag. — [Permission system](https://docs.holistics.io/docs/admin/permission-system)
- Folder visibility: viewer and explorer see a folder and its child folders and dashboards only if the folder is shared. Explorer can create, update, and delete a folder and its children only with Edit on that folder. — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Dashboard create for an explorer: personal workspace, or a folder shared with Edit. Share-with-others for an explorer: personal workspace only. Copy/move for an explorer: personal workspace, or Edit on both the dashboard and the destination folder. Analyst/admin copy between personal and team workspace. — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Dataset explore for explorer: only if the dataset is shared. Analyst dataset CRUD: only if the underlying data source is shared. Analyst explore/build: data source shared, or the dataset shared. — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Personal content visibility: owner and admins, until shared. Shared-with-me is view-only for non-admins. Admins open other people’s spaces from **Members' Spaces**, including other admin accounts. Admins there can view, edit, and delete existing items, create widgets, and share existing items. They cannot create new items (except widgets) or move/copy items into another user’s workspace. The capability is every Admin; it cannot be narrowed in product. — [Permission system](https://docs.holistics.io/docs/admin/permission-system); [Manage users' personal content](https://docs.holistics.io/docs/admin/manage-users-personal-content)
- Home pins are filtered per user: no access, no pin. Row-level permissions still apply to the data inside a pin. One Home layout for the whole org, set by admins; no per-user Home layout. — [Custom homepage](https://docs.holistics.io/docs/admin/custom-homepage)
- Impersonation: Admin yes. Analyst yes with a condition that points at a section not opened (“when the impersonator is an analyst”). The personal-content page says impersonation cannot reach other admin accounts, which is why direct Members' Spaces exists. — [User roles](https://docs.holistics.io/docs/admin/user-roles); [Manage users' personal content](https://docs.holistics.io/docs/admin/manage-users-personal-content)
- Export can be turned off per viewer or explorer on a Security Compliance or Enterprise plan. Admins and analysts always can export. Default text says explorers and viewers can export CSV or Excel from a dashboard or a dataset explore. — [Manage users](https://docs.holistics.io/docs/admin/manage-users)
- Public users (embed and shareable links) “can only view them and are not able to access Holistics functionalities.” — [Manage users](https://docs.holistics.io/docs/admin/manage-users)
- Workspace settings, billing, invite/manage users and user attributes: Admin only. — [User roles](https://docs.holistics.io/docs/admin/user-roles)

### Inferences

- A viewer sidebar is the Reporting mode with the dataset and create controls removed, then further reduced to shared folders and dashboards. Restoring a hidden dashboard for a viewer is a share (folder, dashboard, or All users), not a second screen.
- An explorer who “cannot see datasets” may be missing a per-dataset share. Folder share does not grant datasets. That is a permission fact, not a missing nav product.
- Analysts can open Reporting and still see empty widget data when the data source was not shared. The sidebar can show the dashboard while the numbers stay hidden.

### Gaps

- No page shows a before/after sidebar for the same user after a share is added or a role changes.
- Analyst impersonation limits were not opened (the matrix only cross-links them).
- Row-level, column-level, and date-based access are named as a lower layer and their dedicated pages were not opened. They change result rows, not the sidebar inventory, on the evidence in the permission overview.
- Whether explorers see their own personal workspace under a label other than Members' Spaces is not stated. Members' Spaces is documented for admins listing everyone.

## What screens does Holistics treat as one object with tabs, rather than separate products?

### Takeaway

A tabbed dashboard is one dashboard (`TabLayout`), including cross-tab filters and synced blocks. Reporting vs Development is one sidebar with two modes. Visual vs Code is two views of one file. Home is one page with sections. Quick dashboard and Canvas dashboard are two dashboard types and can exist side by side as separate objects.

### Cited Findings

- Tabs are a layout of one canvas dashboard, type name `TabLayout` / “Tab layout.” The intro also says tabs “combine multiple related dashboards into a single, organized interface,” and the same page then says this is one asset: audience-specific views are “separate tabs … within a single asset.” A one-tab TabLayout looks like a CanvasLayout dashboard; the difference is syntax and purpose. Blocks in a tabbed dashboard stay connected. A filter in one tab can target a chart in another tab. By default, interactions stay inside the same tab until cross-tab interactions are turned on. Only opened tabs load. — [Tabs](https://docs.holistics.io/docs/dashboards/tabs); layout list also in [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- GUI control: **New Tab** button, or Plus (+) “at the top pane of your dashboard, next to the dashboard title.” Adding a tab to an existing dashboard keeps current content as the first tab. Code edit of the dashboard (`TabLayout {}`) is only in Development. No hard cap; the page recommends under 10 tabs and no more than 100 blocks. — [Tabs](https://docs.holistics.io/docs/dashboards/tabs)
- **Sync block** exists only on tabbed dashboards. Paste options when copying a block between tabs: **Paste as copy** and **Paste and sync**. Synced instances are equal; deleting one tab removes only that tab’s copies. — [Tabs](https://docs.holistics.io/docs/dashboards/tabs)
- Canvas, Tab, and HTML are three layouts of a canvas dashboard, not three products. A data app is the escape hatch “for custom logic that a layout can't express.” — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Each Development file has **Code mode** and **Visual mode**. Both write the same file. — [Development workspace](https://docs.holistics.io/docs/development/aml-studio)
- Reporting vs Development: “two clear modes in the sidebar. The sidebar stays in place while its content changes.” — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- The same canvas dashboard in the public workspace is reachable in both Development and Reporting. Reporting edits are visual-only; Development adds the code editor. — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Home is one URL `/home` with reorderable sections, not separate apps. — [Custom homepage](https://docs.holistics.io/docs/admin/custom-homepage)
- A dataset is one container: metadata, models, relationships, metrics, dimensions, and a view that only changes how that dataset is presented. Explore is drag-and-drop on that dataset, and the result is saved as a widget on a dashboard. — [Dataset](https://docs.holistics.io/docs/datasets)
- Quick → canvas conversion “doesn't affect your original quick dashboard. You'll have two separate dashboards.” — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)
- Dashboard gallery wording (not a product screen): finished examples are “shown tab by tab.” — [Canvas Dashboard](https://docs.holistics.io/docs/dashboards)

### Inferences

- For navigation design, dashboard tabs are not extra sidebar entries. The sidebar item is the dashboard. Tabs, blocks, and the visual/code pair are inside it.
- Development Mode and Production Mode are views of one project, switched inside Development. They are not a third product next to Reporting.
- “Report/Widget” in search is a findable part of a dashboard, not a product the docs give its own sidebar mode.

### Gaps

- No page says the in-app dashboard URL changes per tab, or stays one URL with tab state.
- Dataset “views” (the `view { group … }` block) are a presentation inside one dataset. No page was opened that shows whether the explore screen has its own tabs for those groups.
- Data app was named as a different object from a dashboard layout. Its navigation place was not opened (`/docs/data-apps` is in the docs index only).
- Mobile tab settings point at a mobile canvas page that was not opened.

## What did you not find a doc page for?

### Takeaway

There is no single page that inventories the Reporting sidebar label by label after 16 September 2026. **Resources** is a label with no contents page. Several admin and organize pages exist in the docs index and were not opened. Conflicts between undated pages and the September 2026 note are unresolved.

### Cited Findings

- The docs index (`llms.txt`) is a table of contents of documentation, not the in-app sidebar. It confirms pages exist for archive, endorsement, tags, jobs, authentication, and row/column permissions. Those URLs were not fetched. — [llms.txt](https://docs.holistics.io/llms.txt)
- **Resources** appears only in the 16 September 2026 navigation note, with no link to a child page. — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- The homepage “Where to start” links include How Holistics works, Key concepts, Product philosophy, Walkthrough, Playground, AI, Open Semantic Layer, Embedded Analytics, and Release notes. Of those, Key concepts was fetched. How Holistics works appeared in search results and was not fetched in full. Product philosophy, the walkthrough, Playground, and the embedded-analytics section were not opened. — [Holistics Docs](https://docs.holistics.io/docs/)
- Find-and-organize pages listed and not opened: Content Archiving, Content Endorsement, Tags. Search & Bookmark was opened. — [llms.txt](https://docs.holistics.io/llms.txt)
- Admin pages listed and not opened include maintenance mode, row limits, user attributes, impersonation, dashboard themes, and “Who Can Use AI.” Administration overview, user roles, permission system, manage users, custom homepage, and manage users' personal content were opened. — [llms.txt](https://docs.holistics.io/llms.txt); [User roles](https://docs.holistics.io/docs/admin/user-roles)

### Inferences

- A complete click-path of the September 2026 sidebar cannot be reconstructed from docs alone. The release note is the authority for mode names and the three bottom labels; everything else is partial labels from feature pages.
- Archive and endorsement change search ranking and default visibility (endorsed on top, archived hidden). Their effect on the sidebar tree was not documented on the pages opened.

### Gaps

- No fetched page is a sitemap of in-app routes (`/home` is the only route stated).
- No page defines the contents of **Resources**, or whether it is a menu of admin links (data sources, jobs, usage) or a content library.
- No page, after 16 September 2026, restates Members' Spaces, Public workspace, Personal workspace, or Shared with me as sidebar headings. They may still be inside Reporting, but that is not written.
- No updated dates on project, permission, roles, dataset, dashboard, quickstart, dev/prod, or SQL Editor pages, so staleness vs the 16 September 2026 chrome change cannot be measured per page.
- Not opened, though named: row-level permission, column-level permission, date-based access, database passthrough, impersonation details, data apps, embedded analytics suite, archive, tags, jobs queue UI, and the 2.0/3.0 doc sites.
- Docs do not say how many projects a workspace can contain.

### URLs opened

Full page fetches:

- https://docs.holistics.io/docs/
- https://docs.holistics.io/llms.txt
- https://docs.holistics.io/release-notes/new-navigation
- https://docs.holistics.io/release-notes/2025-11-07-view-item-metadata-from-sidebar
- https://docs.holistics.io/docs/key-concepts
- https://docs.holistics.io/docs/quickstart
- https://docs.holistics.io/docs/datasets
- https://docs.holistics.io/docs/dashboards
- https://docs.holistics.io/docs/dashboards/tabs
- https://docs.holistics.io/docs/development/project
- https://docs.holistics.io/docs/development/aml-studio
- https://docs.holistics.io/docs/development/workspace-management
- https://docs.holistics.io/docs/development/dev-prod-mode
- https://docs.holistics.io/docs/query-editor
- https://docs.holistics.io/docs/data-source-management
- https://docs.holistics.io/docs/find-organize/search-and-bookmark
- https://docs.holistics.io/docs/admin
- https://docs.holistics.io/docs/admin/user-roles
- https://docs.holistics.io/docs/admin/permission-system
- https://docs.holistics.io/docs/admin/manage-users
- https://docs.holistics.io/docs/admin/manage-users-personal-content
- https://docs.holistics.io/docs/admin/custom-homepage

Seen in search snippets or the docs index and not fetched in full: https://docs.holistics.io/docs/how-holistics-works, https://docs.holistics.io/docs/dashboards/create-from-exploration, https://docs.holistics.io/docs/data-apps, https://docs.holistics.io/best-practices/modeling/organize-project, plus the admin, access-control, and find-organize URLs listed in https://docs.holistics.io/llms.txt.
