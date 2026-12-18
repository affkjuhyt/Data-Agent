# Holistics data layer (docs 4.0, read 13 December 2026)

Scope is the official docs at https://docs.holistics.io/docs/, which label themselves **Holistics Docs (4.0)**. The homepage points at older sites for Holistics 2.0 and 3.0; those older sites were not opened. Pages that describe 3.0 behavior from inside the 4.0 site are marked below.

AML and AQL are described only as a capability: a short formula on a named object, compiled to warehouse SQL, then promoted by a person. This note does not recommend copying either language into another product.

## What objects exist between a warehouse table and a number on a dashboard?

### Takeaway
In the 4.0 docs, the path is data source → data model (table or query) with dimensions and measures → dataset that names those models and holds relationships, dataset dimensions, and metrics → chart or widget on that dataset → dashboard. A query engine compiles the request to SQL; a job runs it; the warehouse returns the number. Git is the storage of those definitions, not another object in the path. A pipeline is not a documented object on this path.

### Cited Findings
- Holistics is “a thin client on top of your SQL data warehouse.” It does not store or process raw data. A question (drag-and-drop, AQL, or Holistics AI) is “resolved against the semantic layer, compiled to native SQL, and executed against your warehouse.” The BI tier is the semantic layer plus dashboards, AI, embedding, and self-service. Transformation is described as a native dbt integration; ingestion is “whatever EL/ETL tool you already run.” — [How Holistics works](https://docs.holistics.io/docs/how-holistics-works)
- Key concepts, in architecture order, name these objects. **Data source:** “A connection to your SQL database, typically a data warehouse… Holistics queries it directly; nothing is copied or stored on our side.” **Data model:** “An abstract object that sits on top of a database table or query, where business logic is added. Types: Table, Query, Import.” **Relationship:** “The link between data models… defined declaratively at the model level.” **Dimension:** “A non-aggregate field that references an underlying column or is derived using non-aggregate functions.” **Measure:** “An aggregating field created with aggregate functions (SUM, COUNT, etc.). Defined inside a model.” **Dataset:** “A curated collection of data models and their relationships. Datasets are the unit of self-service; business users explore datasets, and dashboards and charts build on top of them.” **Metric:** “A full aggregation query written in AQL: composable, reusable, and independent of any single dataset or visualization.” **Query engine:** “AQL and AML compile deterministically to warehouse-native SQL.” **Dashboard:** “A collection of charts and content blocks… Dashboards themselves are also code.” The same page says a measure is defined in a model, while a metric is “defined at the dataset level and written in AQL.” — [Key concepts](https://docs.holistics.io/docs/key-concepts)
- Quickstart names three layers and a seven-step UI path: connect a database; enable development mode; develop data models; develop datasets; develop dashboards; commit and publish; explore and build reports. “All data models, datasets, and reports build on top of the tables in your connected data warehouse.” Table model “maps directly to an existing database table.” Query model is “custom SQL that selects from tables or other models.” “Once published, datasets appear in the Reporting tab” for drag-and-drop. — [Quickstart](https://docs.holistics.io/docs/quickstart) (search excerpt; full page not fetched)
- Data-model page, in its own words: “A data model is an abstract representation on top of a database table/SQL query that you may manipulate without directly affecting the underlying data.” Components: source (table, SQL, or “data from another source”), fields (base dimensions, custom dimensions, measures), relationships, persistence. This page says there are **two** types: table models and query models. It does not list Import. UI: Development, `+` next to a folder, then the model type. Schema sync: Development workspace → the model → Refresh model. Model name is “the unique identifier of your model within a project”; changing it can break “downstream models, datasets and reports.” — [Data Models](https://docs.holistics.io/docs/data-model)
- Dataset page, in its own words: a Dataset is “a ‘container’ holding several data models together so they can be explored together, and dictating which join path to be used in a particular analytics use case,” “like a mini data mart.” “All Charts in Holistics have to be created from a dataset.” UI: Development → `+` next to a folder → Add Dataset. The file is `my_dataset_name.dataset.aml`. Components listed: metadata (label, description, owner, **data source name**), models included, relationships, metrics, cross-model dimensions, dataset views. The sample definition composes by name: `data_source_name: 'demodb'`, `models: [orders, order_items, users, products, categories]`, `relationships: [relationship(orders.user_id > users.id, true), …]`, and metrics that name other metrics (`sum_order_value / count_orders`). A dataset view groups named models and named metrics. Explore: drag-and-drop, or open a widget and choose “Explore Data,” then save as a dashboard widget. Share is per dataset, not by folder. — [Dataset](https://docs.holistics.io/docs/datasets)
- Relationships in 4.0 “belong to datasets.” Create them in the dataset’s interactive UI (“only available inside a Dataset”) or in the dataset `relationships` list. The UI writes AML such as `relationship(order_items.order_id > orders.id, true)`. When a report uses fields from different models, Holistics “walks your relationship definitions” and generates JOINs (default `LEFT JOIN`). A direct many-to-many is “not possible”; a junction is a query model so the path is 1–n–1. Foreign-key detection (PostgreSQL, MySQL, SQL Server, Redshift) can turn constraints into relationships. — [Build Relationships](https://docs.holistics.io/docs/relationships) (search excerpt)
- The 4.0-vs-3.0 page contradicts the “relationships belong only to the dataset” wording: in 4.0 the relationship “is decoupled from data model” and “can be placed inside data model files, or dataset files or in a separate `relationships.aml` file.” Deleting a model does not delete the relationship unless you delete it explicitly. In 3.0, “relationship is dependent on the data models. It cannot exist without predefined data models.” — [3.0 vs 4.0](https://docs.holistics.io/docs/product-versions/3.0-vs-4.0)
- Import model is listed as a model type on Key concepts, but the Import Model page says: “Since Holistics 4.0 does not support Extract & Load use cases, Import Model will not be available in Holistics 4.0.” The 3.0 create path on that page is Data Modeling → Create → Add Import Model. Migration says “Deprecation of Data Imports” and “Data Import model jobs will be removed.” The same 4.0 comparison table still shows “Data Imports: Load data into SQL database” as “CSV Import” in 4.0, with Google Sheets “upcoming,” and a note that 4.0 “does not have built-in Extract & Load” and recommends Fivetran, Airbyte, or Stitch for EL. — [Import Model](https://docs.holistics.io/docs/import-models), [Migrating to 4.0](https://docs.holistics.io/as-code/3.0-to-4.0-migration), [3.0 vs 4.0](https://docs.holistics.io/docs/product-versions/3.0-vs-4.0) (import and migration are search excerpts)
- Data source UI: Settings → Data Sources, then `+ New Data Source`. Admins have full access and share a source with analysts. “Analysts cannot edit any data source even though it is shared with them.” Default schema is the destination used when persisting. — [Data Connection Management](https://docs.holistics.io/docs/data-source-management) (search excerpt)
- Semantic-layer page: the layer “between your warehouse and everything that consumes data” is “where models, dimensions, measures, datasets, and relationships are defined as composable code objects.” — [AML & Semantic Layer](https://docs.holistics.io/docs/modeling) (search excerpt)
- A number on a screen is produced by a job: viewing a report creates a job; a worker builds SQL, runs it on the warehouse, and the result is visualized. Queues include Report (execute report/widget), Adhoc Query (dataset explorations), Data Transform (query-model persistence), Data Source (test connection, sync schema). Data Import queue is labeled “Version 3.0 and below.” — [Job queue system and workers](https://docs.holistics.io/docs/jobs/queues-and-workers) (search excerpt)
- Job monitoring UI: menu → Jobs Monitoring (`/manage/jobs` on the regional host). Admins see all jobs. Analysts see jobs on data sources where they were granted Action “Monitor Jobs.” Analysts cannot see Job Queues & Workers or Job Performance Analytics. — [Job monitoring](https://docs.holistics.io/docs/monitoring/job-monitoring) (search excerpt)

Object, where a person reaches it, and what it names (documented):

| Object | How a person reaches it | Composes by name |
| --- | --- | --- |
| Data source | Settings → Data Sources. Admin creates and shares it. | Named by datasets and models as `data_source_name`. |
| Table model | Development → `+` → table model. File is a model file. Refresh model syncs columns. | Sits on a warehouse table. Downstream datasets and query models name the model. |
| Query model | Development → `+` → Add Query Model. File `*.model.aml`. | `models: […]` and `{{ #model_a.field }}` name other models and fields. Optional `persistence` plus `Schedule { models: [orders] }` in `schedules.aml`. |
| Dimension | On a model (base or custom) or, for cross-model logic, inside the dataset (AQL only). | Dataset dimension sets `model: users` and can name fields on other models. |
| Measure | Inside a model. | Example measure definition names `model.dimension`. |
| Relationship | Inside a dataset UI, or in a model file, dataset file, or `relationships.aml` (4.0 comparison page). | Names two model fields and a cardinality marker (`>` in the short form). |
| Dataset | Development → `+` → Add Dataset. File `*.dataset.aml`. After Publish, Reporting tab. | Names data source, models, relationships, metrics, dimensions, view groups. |
| Metric | Dataset Data tab (UI) or Code tab; also Calculation Builder from the dataset panel, viz settings, or result table. | AQL body can name other metrics in the same dataset. |
| Chart / widget | Must be created from a dataset. Save an exploration as a dashboard widget. | Uses the dataset’s fields. |
| Dashboard | After models and datasets, in the reporting flow. Also stored as code. | Collection of charts. Not a modeling object. |
| Git repository | Development workspace → Settings → Enable Git Workflow. Files in that workspace. | Holds the same model, dataset, dashboard, relationship, and permission definitions. |
| Job | Menu → Jobs Monitoring. | Does not define metrics. It runs a query, persistence, export, or schedule. |
| Schedule | `schedules.aml` at the project root, then commit and deploy. | Names query models and a cron. |

Human actions the docs describe as a gate or an explicit choice (not a second semantic language):

- **Publish** is the step that makes committed modeling changes “available to end-users.” Production mode is read-only on `master`. Report validation before publish is “advisable,” not stated as a hard block. — [Version Control with Git](https://docs.holistics.io/docs/git-version-control)
- Git is described as supporting a “code review procedure to double-check, approve, and disapprove changes.” On an external repo, CI docs describe auto-creating a PR from Holistics and auto-deploying when a PR is merged. — [Version Control with Git](https://docs.holistics.io/docs/git-version-control), [Continuous Integration](https://docs.holistics.io/docs/continuous-integration) (CI page is a search excerpt)
- An admin must share a data source before an analyst can model on it. Sharing a dataset is a separate, per-dataset grant. — [Data Connection Management](https://docs.holistics.io/docs/data-source-management), [Dataset](https://docs.holistics.io/docs/datasets), [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Calculation Builder with AI: “Review how AI builds the calculation” and “Save when the logic is correct.” — [Calculation builder handbook](https://docs.holistics.io/docs/guides/calculation-builder)
- Persistence “take[s] effect” only after commit and deploy to production. — [Query Model](https://docs.holistics.io/docs/query-models)

### Inferences
- One data section that matches the documented set is: source, model (table and query), relationship, dimension, measure, dataset, metric, then the chart that consumes the dataset. Dashboard, job, and git are adjacent but are not extra copies of the model or the metric.
- Relationship, dimension, and metric should not each be a second product screen that edits a different copy. The docs put relationships and dataset metrics on the dataset, and base fields on the model, while both GUI and code write the same files.
- “Import” should not be treated as a live 4.0 modeling type. Key concepts still lists it; the import page and the migration page say Extract & Load is gone. CSV import remains a write-back note, not the old Import Model.
- Publish is the human promotion into what viewers can use. Code review is available and, with external Git, can be a pull request. The docs do not say the built-in Holistics repository refuses a publish that skipped review.

### Gaps
- The full Quickstart, Relationships, Data Connection Management, Job monitoring, Job queues, Import Model, migration, and CI pages were not fetched in full; those bullets use search excerpts.
- Key concepts says a metric is “independent of any single dataset,” while Create metrics says dataset metrics “are persisted to datasets directly.” The docs do not resolve whether a metric can exist outside a dataset.
- Key concepts says three model types and that relationships are “at the model level.” The data-model page says two model types. The relationships page says relationships belong to datasets. The 3.0-vs-4.0 page says a relationship may live in a model file, a dataset file, or `relationships.aml`. No single page ranks these.
- No page fetched defines a first-class object named “pipeline” or “git project” separate from the repository of AML files.
- Ad-hoc fields are mentioned once as the alternative to persisting a metric on the dataset. Their screen and whether they are a different object from “business calculations” was not opened.

## How does a metric call another metric, and which calculations are compiler primitives (period comparison, percent of total, moving calculation, cohort)?

### Takeaway
Inside one dataset, a metric calls another by writing that metric’s name in its AQL definition, or by piping the named metric into `where`. Period comparison, percent of total, and moving calculations exist both as Calculation Builder choices (GUI that is “backed by AQL”) and as AQL functions (`relative_period`, `percent_of_total`, window functions). Cohort retention is a cookbook of `min`, `dimensionalize`, `date_diff`, and `of_all`, not a named function.

### Cited Findings
- Dataset metrics are created in the Data tab (UI) or the Code tab. They “are persisted to datasets directly” and “can be viewed and used by anyone who has access to these datasets.” Exploring without persisting is pointed at Ad-hoc Fields. “Unlike model fields, you can only use AQL to define dimensions and metrics in datasets, SQL definitions are not supported.” — [Create metrics in datasets](https://docs.holistics.io/docs/metrics-in-datasets)
- A basic metric needs a table expression, a field, and an aggregation (`sum`, `count`, `min`, `max`, …). Optional “metric context” includes filtering, level of detail, and window functions. Equivalent forms: `aggregate_function(table, table.field)`, `aggregate_function(table.field)`, and `table | aggregate_function(table.field)`. — [Create metrics in datasets](https://docs.holistics.io/docs/metrics-in-datasets)
- Cross-model example: `sum(order_items, order_items.quantity * products.price)` compiles to `SUM(order_items.quantity * products.price)` with `LEFT JOIN products`. The aggregation table must be named, and it must be the N side of an N–1 relationship, or the engine returns an invalid-expression or fan-out error. — [Create metrics in datasets](https://docs.holistics.io/docs/metrics-in-datasets)
- Calling another metric by name, documented in the same dataset: `average_order_value` is `@aql sum_order_value / count_orders ;;` instead of repeating both aggregations. `aov_last3m` is `@aql average_order_value | where(orders.created_at matches @(last 3 months)) ;;`. The field **name** is “the identifier used to reference the field in other formula.” — [Create metrics in datasets](https://docs.holistics.io/docs/metrics-in-datasets), [Calculation builder](https://docs.holistics.io/docs/calculation-builder)
- Calculation Builder is a GUI over the same formula: “GUI mode (calculation builder)” or “Formula mode,” an editor for “the AQL behind GUI.” “The calculation builder is powered by AQL underneath.” Entry points: dataset panel, visualization settings, or the result table. You can start from a blank metric, from an existing metric, by aggregating a dimension, by duplicating a metric, or by asking AI and then saving. — [Calculation builder](https://docs.holistics.io/docs/calculation-builder), [handbook](https://docs.holistics.io/docs/guides/calculation-builder)
- GUI catalog (when none fit, “use a Custom formula with AQL”): basic aggregations (count, count rows, count distinct, average, min, max, sum, median, continuous and discrete percentile, sample and population standard deviation and variance); list; add, subtract, multiply, divide; window: rank, running total, moving calculations; logical: count/count distinct/average/min/max/sum if, case when; comparative: percent of total, period over period; concat. — [Available calculations](https://docs.holistics.io/docs/calculation-builder/available-calculations)
- **Percent of total (GUI):** “Calculates the percentage of a metric relative to the original value of that metric.” Inputs: Value (the metric) and Total Value (grand total, row total, column total, or custom dimensions). — [Comparative calculations](https://docs.holistics.io/docs/calculation-builder/available-calculations/comparative-calculations)
- **Percent of total (AQL function):** `percent_of_total(metric, total_type)` with `'row_total'` / `'x_axis_total'`, `'column_total'` / `'legend_total'`, or `'grand_total'`. Cheatsheet purpose: “Calculates the percentage of a metric relative to a specified total type.” `of_all(metric, …)` (aliases `exclude_grains`, `exclude`) drops dimensions from the metric’s level of detail; the `of_all` page says this is “useful when you mix an aggregation of a lower grain with a higher grain, like when calculating Percent of Total.” — [percent_of_total](https://docs.holistics.io/reference/aql/percent_of_total) (search excerpt), [of_all](https://docs.holistics.io/reference/aql/of_all) (search excerpt), [AQL Functions Cheatsheet](https://docs.holistics.io/reference/aql/functions)
- **Period comparison (GUI):** “Period over period” calculates “the change of a metric between two periods.” Inputs: metric, time dimension (the viz must include that dimension at hour granularity or finer), comparison period (previous/next offset, or a custom fixed range), and display (period value, absolute change, or percent change). — [Comparative calculations](https://docs.holistics.io/docs/calculation-builder/available-calculations/comparative-calculations)
- **Period comparison (AQL function):** `relative_period(metric, time_dimension, offset)` “calculates a metric in the active time-range shifted by a specified interval.” Offset is an `interval(-1 month)` or a grain-based number such as `-1`. Pipe form: `orders.total_orders | relative_period(orders.created_at, interval(-1 month))`. The period-comparison cookbook also shows a measure calling another measure: `orders.count_orders | relative_period(...)`, then `safe_divide` of the difference over the previous-year measure. — [relative_period](https://docs.holistics.io/reference/aql/relative_period) (search excerpt), [Period Comparison cookbook](https://docs.holistics.io/as-code/aql/cookbook/aql-period-comparison) (search excerpt; full text was saved by the fetch tool), [AQL Functions Cheatsheet](https://docs.holistics.io/reference/aql/functions)
- **Moving calculation (GUI):** a window-calculation row, “Calculate a moving calculation on a metric,” example “7-day moving average of orders.” Running total is a separate GUI row (“running sum, average, min, or max … along date dimensions”). The moving-calculation page calls this “the built-in, UI-centric functionality” and the alternative “AQL expressions with the window functions.” It requires 4.0 and AQL enabled on the dataset. Supported viz: table, pivot, line-chart family, metric sheet. — [Available calculations](https://docs.holistics.io/docs/calculation-builder/available-calculations), [Moving Calculations](https://docs.holistics.io/docs/moving-calculation)
- **Moving calculation (AQL window functions):** navigation (`previous`, `next`, `first_value`, `last_value`, `nth_value`), ranking (`rank`, `dense_rank`, `percent_rank`, `ntile`), and framed aggregates (`window_sum`, `window_avg`, `window_min`, `window_max`, `window_count`, `window_stdev`, `window_stdevp`, `window_var`, `window_varp`). “Window Aggregate Functions only accept aggregate metrics as input.” — [Window functions](https://docs.holistics.io/reference/aql/window-function) (search excerpt), [AQL Functions Cheatsheet](https://docs.holistics.io/reference/aql/functions)
- **Cohort:** the cohort page is a cookbook, not a function in the GUI catalog or the function cheatsheet section fetched. The sample dataset defines `dimension acquisition_month_cohort` as `min(orders.created_at | month()) | dimensionalize(users.id)`, metric `total_users` as `count(users.id)`, dimension `month_no` via `date_diff`, and metric `retention` as `(total_users*1.0) / (total_users | of_all(orders.month_no))`. That retention metric calls `total_users` by name twice. `dimensionalize(metric, [dimension, …])` is a cheatsheet function: “Calculates a metric at a specific Level of Detail (LoD), regardless of the outer query context.” — [Cohort Retention](https://docs.holistics.io/as-code/aql/cookbook/aql-cohort-retention) (search excerpt), [AQL Functions Cheatsheet](https://docs.holistics.io/reference/aql/functions)
- Homepage capability claim, not a function list: the layer handles “complex follow-ups (cohort retention, period comparisons, ratios across grains)” and AQL keeps “period comparisons, cohort retention, and ratios across grains” inside the metric layer. — [Holistics Docs](https://docs.holistics.io/docs/), [How Holistics works](https://docs.holistics.io/docs/how-holistics-works)

Compiler-facing functions named in the AQL reference (the compiler is the query engine that “compile[s] deterministically to warehouse-native SQL”):

| Asked calculation | Named AQL function | GUI menu item | Not a single function |
| --- | --- | --- | --- |
| Period comparison | `relative_period` | Period over period | |
| Percent of total | `percent_of_total`; `of_all` is the level-of-detail piece the docs tie to this pattern | Percent of total | |
| Moving calculation | `window_avg`, `window_sum`, and the other `window_*` functions; `previous` / `next` for row offset | Moving calculations; Running total is separate | |
| Cohort | `dimensionalize`, `of_all`, `date_diff`, `min`, `count` used together in a recipe | none in the GUI catalog | no `cohort()` function found |

### Inferences
- “A metric calls another metric” in these docs means a name reference inside one dataset’s AQL (`sum_order_value / count_orders`, or `average_order_value | where(...)`), not a separate metric-to-metric object.
- The four patterns the question lists are not four extra object types. Three are GUI calculations that the docs say sit on AQL, with matching functions for period shift, percent of total, and windows. Cohort is a recipe that reuses those functions plus a dataset dimension.
- Measures on a model can also call each other in the period-comparison cookbook (`orders.count_orders | relative_period`). That is model-level reuse, distinct from dataset metrics.

### Gaps
- The docs do not print the AQL that Calculation Builder emits for Period over period or Moving calculations, so the exact mapping from each GUI input to `relative_period` or `window_avg` is not shown on the pages opened.
- `percent_of_total`, `relative_period`, `of_all`, the window-function page, and the cohort cookbook were not all fetched as full pages; syntax above is from search excerpts plus the functions cheatsheet, which was fetched in full.
- Whether a metric in dataset A can name a metric in dataset B is not stated. Examples stay inside one `Dataset` block.
- No page opened says a human must approve each metric before it can be used by someone who already has the dataset. Publish is what exposes the dataset’s code to end users (see the Git section).

## What is a dataset versus a model versus a data source, in the docs' own words summarized, with URLs?

### Takeaway
A data source is the warehouse connection and is not a copy of the data. A data model is the abstract object on one table or SQL query, where fields are added. A dataset is the container of several models, the join paths, and the metrics people explore; every chart comes from a dataset.

### Cited Findings
- Data source: “A connection to your SQL database, typically a data warehouse like Snowflake, BigQuery, Redshift, or Databricks. Holistics queries it directly; nothing is copied or stored on our side.” — [Key concepts](https://docs.holistics.io/docs/key-concepts). Same idea: “Holistics connects directly to your SQL warehouse” and “your raw data never leaves your system.” — [How Holistics works](https://docs.holistics.io/docs/how-holistics-works)
- Data model: “A data model is an abstract representation on top of a database table/SQL query that you may manipulate without directly affecting the underlying data.” — [Data Models](https://docs.holistics.io/docs/data-model). Key concepts: “An abstract object that sits on top of a database table or query, where business logic is added.” — [Key concepts](https://docs.holistics.io/docs/key-concepts). A modeling tutorial restates that as the bottom-up definition and adds a top-down gloss: a model “represents a Business Entity,” and the table or SQL “is only an implementation detail.” — [Data Modeling with AQL](https://docs.holistics.io/as-code/amql/aql-basic-modeling) (search excerpt)
- Dataset: “In Holistics, a Dataset is a ‘container’ holding several data models together so they can be explored together, and dictating which join path to be used in a particular analytics use case.” “Dataset is like a mini data mart” for exploration and for charts. “All Charts in Holistics have to be created from a dataset.” — [Dataset](https://docs.holistics.io/docs/datasets). Key concepts: “A curated collection of data models and their relationships. Datasets are the unit of self-service.” — [Key concepts](https://docs.holistics.io/docs/key-concepts). The modeling tutorial: “a Dataset is a ‘container’ holding several data models together… Fundamentally, a dataset is a compilation of models and their relationships… dataset is just a way to organize them to solve some particular analytics use cases.” — [Data Modeling with AQL](https://docs.holistics.io/as-code/amql/aql-basic-modeling) (search excerpt)
- The dataset also stores `data_source_name`, so the dataset names which connection it queries. The model also has `data_source_name` in the query-model sample. — [Dataset](https://docs.holistics.io/docs/datasets), [Query Model](https://docs.holistics.io/docs/query-models)

### Inferences
- The three are not synonyms and not three screens for one object. Source is the connection. Model is one entity on one table or query. Dataset is the exploration boundary: which models, which joins, which metrics.
- A second “dataset” screen that re-lists models, or a “relationship” screen that is not the dataset’s relationship list, would duplicate the dataset.

### Gaps
- The docs do not say whether one model can be named by many datasets. The dataset syntax is a list of model names, which allows that reading, but no page opened states the sharing rule.
- “Business entity” is the tutorial’s gloss, not the glossary sentence on Key concepts.

## How does as-code / git fit: is it a second product or the same objects stored as files?

### Takeaway
As-code is the same analytics objects stored as files in Git. The GUI and the code editor write one code base. It is not a second catalog. Publishing that code is what end users see.

### Cited Findings
- “Every definition is stored as code in a Git repository: models, metrics, datasets, dashboards, relationships, permissions.” “You can edit through the GUI or write code directly in AML Studio: both write to the same code base.” Branches, pull requests, compile-time validation, environments (dev, staging, prod), and history are properties of that code. — [How Holistics works](https://docs.holistics.io/docs/how-holistics-works)
- Key concepts: “Analytics-as-Code: Every definition is stored as code.” “Git Integration: Your Holistics code base is powered by Git… Use Holistics' built-in repository or connect your own external Git repo.” AML is “the typed declarative language the semantic layer itself is written in: models, datasets, dashboards, and relationships.” AQL is the query language on top; “Metrics are first-class objects, not SQL strings. Compiles deterministically to SQL.” — [Key concepts](https://docs.holistics.io/docs/key-concepts)
- What 4.0 is: “Holistics As-Code (or Holistics 4.0)” and “the Analytics Modeling Language (AML) that allow your entire analytics setting to be serialized into code, and can be version-controlled.” The comparison table marks Git version control as present in 4.0 and absent in 3.0: “Check code into Git. Develop in branches & create pull requests.” — [3.0 vs 4.0](https://docs.holistics.io/docs/product-versions/3.0-vs-4.0)
- Files named on the pages opened: `my_dataset_name.dataset.aml`, `*.model.aml` for a query model, `schedules.aml` at the project root, and (on the version-comparison page) `relationships.aml`, `ecommerce.model.aml`, `ecommerce.dataset.aml`. — [Dataset](https://docs.holistics.io/docs/datasets), [Query Model](https://docs.holistics.io/docs/query-models), [3.0 vs 4.0](https://docs.holistics.io/docs/product-versions/3.0-vs-4.0)
- Git UI, all inside Development workspace: Settings tab → “Enable Git Workflow.” Default store is the “Holistics (System) Repository” hosted by Holistics. Standard plan and above can connect an external GitHub, GitLab, or Bitbucket repo; after that, “Holistics will only use the external one.” Production mode shows `master` and is read-only. Development mode is where edits happen. Then: pull from production or create a branch; commit and push; optionally Report Validation; **Publish** “to deploy your changes to Production, and so available to end-users.” CLI still reaches “all underlying Git features.” — [Version Control with Git](https://docs.holistics.io/docs/git-version-control)
- External repo can already contain other files (a dbt repo). Holistics “merges its project history with the repo's history” rather than requiring an empty repo. — [Connect Holistics to your existing Git repository](https://docs.holistics.io/release-notes/connect-existing-git-repository) (search excerpt)
- Role gate: Analyst and Admin can “Integrate with Git,” “Restore to a previous version,” and “Deploy to production.” Viewer and Explorer cannot. “Access the Data Modeling layer” is Analyst and Admin only, under the heading “Holistics as-code (4.0).” — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Capability only, from the homepage: AML is where “models, dimensions, measures, and relationships are first-class language constructs,” with modules, extends, and partials. AQL treats metrics as composable objects so period comparisons, cohort retention, and cross-grain ratios stay in the metric layer. The query engine compiles that to SQL. A person publishes the result. — [Holistics Docs](https://docs.holistics.io/docs/), [How Holistics works](https://docs.holistics.io/docs/how-holistics-works), [Key concepts](https://docs.holistics.io/docs/key-concepts)

### Inferences
- A “Git” screen that listed a second set of models would duplicate Development. The documented Git controls are branch, commit, push, validate, publish, and which repository backs the same files.
- dbt in the same repo is a neighboring project Holistics can sit beside and can receive metadata from. It is not documented as a second Holistics semantic layer.

### Gaps
- The Analytics-as-Code overview linked from How Holistics works was not opened.
- The docs do not state that Publish is blocked until a second person approves. They describe review as something you can apply, and they describe Publish as a click after commit. External CI can auto-deploy on merge; that page was not fetched in full.
- “Environments” (dev, staging, prod) are named on Key concepts and How Holistics works. The UI path for a staging environment, as opposed to Development mode vs Production mode, was not opened.

## What pipeline or orchestration UI exists, and what does it not do?

### Takeaway
4.0 does not document a pipeline canvas. Light transforms are query models (SQL, run as a view or persisted on a cron in `schedules.aml`). The persistence-editing UI from 3.0 is marked “on roadmap” for 4.0. Jobs Monitoring shows runs. Extract-and-load and a general orchestrator are explicitly out of scope; dbt or Dataform is the recommended place for heavier transforms.

### Cited Findings
- Query model, in the docs’ words: “a data model created from a SQL select statement that perform[s] data transformations on other tables/models. Think of query model as a view (or materialized view).” It is “best used for straight-forward, small scale transformation.” “For more advanced transformation features (for example, incremental transformation), we recommend using a dedicated transformation tool, such as dbt or Dataform.” UI: Development → `+` → Add Query Model. Dependencies come from `{{ #model }}` references; Holistics “determine[s] the sequence of transformation” and can show a dependency map. Without persistence, the SQL is inlined as a CTE. With persistence, later queries read the physical table. — [Query Model](https://docs.holistics.io/docs/query-models)
- Persistence is configured on the model (`FullPersistence` / incremental is named on the persistence page) and scheduled in root `schedules.aml`: `Schedule { models: [orders], cron: '…' }`. “You will need to commit the changes and deploy to production for the new persistence to take effect.” Cascading persistence can rebuild or reuse parents. Persistence jobs use the Data Transform queue; they may not run at the exact cron time. The minimum interval and worker behavior are on that page. The connected database user needs write/create on the target schema, or the build fails and Holistics “revert[s] to executing the live SQL query.” — [Query Model Persistence](https://docs.holistics.io/docs/persistence) (full page was saved by the fetch tool; this note uses that text), [AML Persistence](https://docs.holistics.io/reference/aml/persistence) (search excerpt)
- 4.0 vs 3.0: “Transform Persistence” is supported in 4.0 and adds flow-based cascade; 3.0 is “time-based only.” “UI to edit and run SQL model” is present in 4.0. “UI to edit and run Persistence” is “On roadmap” in 4.0 and present in 3.0. — [3.0 vs 4.0](https://docs.holistics.io/docs/product-versions/3.0-vs-4.0)
- How Holistics works: Holistics “handles the BI tier.” “For transformation, it integrates natively with dbt; for ingestion, use whatever EL/ETL tool you already run.” — [How Holistics works](https://docs.holistics.io/docs/how-holistics-works)
- A tutorial still shows a query model as “light data preparation” (normalize JSON in SQL, add relationships, and optionally persist). It says the model SQL is inserted as a CTE on each explore until persisted. — [Transform your data](https://docs.holistics.io/tutorials/transform-data) (search excerpt)
- Job UI is monitoring, not design: Menu → Jobs Monitoring lists source, timestamps, pending and running duration, status, and user. Data Transform queue default slot is 2, “Executing Data Transform (or Query Model Persistence).” Validate queue includes “Validate Table Structure in Data Transform,” “Validate Query in Data Transform,” and “Preview Data Transform.” Data Import queue is “Version 3.0 and below.” — [Job monitoring](https://docs.holistics.io/docs/monitoring/job-monitoring), [Job queue system and workers](https://docs.holistics.io/docs/jobs/queues-and-workers) (both search excerpts)
- What it does not do, in the docs’ words: 4.0 “does not support Extract & Load”; Import Model “will not be available.” “Holistics 4.0 does not have built-in Extract & Load features.” CSV import is called a write-back. EL tools named as the alternative: Fivetran, Airbyte, Stitch. Persisted tables in 4.0 “function as a caching layer” and “are not intended for direct reuse”; each run “generates new names for persisted tables” (3.0 kept stable names). A view option exists if stable names are required. — [Import Model](https://docs.holistics.io/docs/import-models), [3.0 vs 4.0](https://docs.holistics.io/docs/product-versions/3.0-vs-4.0), [Migrating to 4.0](https://docs.holistics.io/as-code/3.0-to-4.0-migration) (import and migration are search excerpts)
- dbt integration that was opened only as a search excerpt: a GitHub Action runs `dbt compile` and `holistics dbt upload` of `manifest.json` so Holistics AML tracks dbt metadata. Triggers shown: schedule, manual, or PR merge. That workflow is dbt’s, not a Holistics DAG editor. — [Automated dbt Integration](https://docs.holistics.io/docs/continuous-integration/automatic-dbt-integration) (search excerpt)
- Email, Slack, SFTP, and Google Sheet schedules are a different job queue (“Email Schedule”), and the role matrix gives Analyst and Admin “CRUD data schedules and shareable links” on dashboards. That is delivery of a dashboard, not a data pipeline. — [User roles](https://docs.holistics.io/docs/admin/user-roles), [Job queues](https://docs.holistics.io/docs/jobs/queues-and-workers) (search excerpt)

### Inferences
- A pipeline screen in a product that mirrors this layer would be a second product. The documented 4.0 substitute is a query model plus a schedule file, with runs visible under Jobs.
- The Data Transform queue name is leftover operational vocabulary. The 4.0 authoring surface described for it is persistence of query models, and the editor for that persistence is still marked unfinished.

### Gaps
- No page opened shows a DAG, a pipeline object, or a “run pipeline” button in 4.0. Absence is inferred from the object list on Key concepts plus the explicit “on roadmap” cell for the persistence UI. A page that adds that UI after these docs were read would not be in this note.
- The persistence page’s incremental mode and the exact cron minimum were in the saved full text but not re-quoted line by line here beyond what is cited.
- “Data Transform” as a 3.0 authoring screen (separate from query-model persistence) was not opened. The queue description still uses that name.

## Which of these are absent from a viewer and present only for the person who prepares data?

### Takeaway
A Viewer only opens shared dashboards (view, filter, cross-filter, drill, export). Everything used to prepare data — data sources, Development, models, datasets, relationships, metrics-as-code, Git, publish, SQL, and job monitoring — is absent for the Viewer. That preparation role in the matrix is Analyst, plus Admin for connections and users. Explorer can explore a shared dataset and add business calculations and dashboards, and still cannot open the modeling layer.

### Cited Findings
- Four roles. “Viewer (Business User): Can only view reports and dashboards that are shared with them.” “Explorer: Can view and explore datasets & dashboards that are shared with them” and can create or edit a dashboard with permission or in a personal workspace. “Analyst: Can create & edit reports, dashboards, data models and datasets on the data sources shared with them. Analysts cannot manage users, or connect new data sources.” Admin adds users, data sources, billing, and impersonation. The matrix “reflects Holistics 4.0.” — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Absent for Viewer (all marked ❌): manage data sources; SQL editor; Development workspace; CRUD data models; preview data in Modeling; Git connect or disconnect; restore a version; deploy to production; view, explore, or build from a dataset; CRUD business calculations; CRUD datasets (models, relationships, user access, row-level permission rules); view a custom field’s definition and generated SQL; create a dashboard; edit dashboard metadata; lock a dashboard; CRUD filters and widgets; explore a widget; share; data schedules and shareable links; data alerts; embedded analytics; cache settings; access the Data Modeling layer; Holistics AI. Viewer ✅ is limited to viewing a shared folder and viewing or interacting with a shared dashboard (filter, cross-filter, drill, export). — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Present for the person who prepares the semantic layer (Analyst ✅, and Admin ✅), and absent for Viewer and Explorer: Development workspace, CRUD data models, Git integration, restore, deploy to production, CRUD and manage datasets including relationships and row-level rules, view custom-field SQL, access the Data Modeling layer, SQL editor. Analyst preview and SQL execute require the data source to be shared. Dataset CRUD requires the data source to be shared. — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Explorer is between viewer and analyst. With a shared dataset, Explorer can view and explore it, create widgets and filters, and CRUD business calculations. Explorer cannot CRUD datasets, relationships, or the modeling layer, and cannot Git-deploy. Holistics AI is Explorer, Analyst, and Admin, not Viewer, and “only returns data and performs actions the user is already allowed to do.” — [User roles](https://docs.holistics.io/docs/admin/user-roles)
- Data source CRUD is Admin only. Analysts get a shared source and still “can’t view or modify the database credentials.” — [User roles](https://docs.holistics.io/docs/admin/user-roles), [Permission system](https://docs.holistics.io/docs/admin/permission-system) (search excerpt)
- Jobs: “This page is accessible by Admins and Analysts only.” Not Viewer, not Explorer. — [Job monitoring](https://docs.holistics.io/docs/monitoring/job-monitoring) (search excerpt)
- Dataset explore is how non-technical users use a dataset, and the dataset page calls those people “Explorers,” not Viewers. “Dataset can be shared to Explorers (non-technical users) to do self-service exploration.” — [Dataset](https://docs.holistics.io/docs/datasets)
- Row-level permission rules are dataset configuration. They are not enforced for Admins or for Analysts who have data-source access, because those people can use the SQL editor. They are enforced for Explorers, Viewers, Analysts without data-source access, and embedded users. — [Row-level permission](https://docs.holistics.io/docs/access-control/row-level-permission) (search excerpt)
- Calculation Builder’s “Create a Metric from an Existing One” is labeled for “Self-service users,” which matches Explorer’s business-calculation right, not the Viewer’s. — [Calculation builder handbook](https://docs.holistics.io/docs/guides/calculation-builder)

Who sees which object:

| Object | Viewer | Explorer (shared dataset / dashboard) | Analyst (shared data source) | Admin |
| --- | --- | --- | --- | --- |
| Data source credentials and setup | no | no | no (cannot connect or edit) | yes |
| Model, relationship, dataset definition, Git, publish | no | no | yes | yes |
| Explore dataset, business calculation, widgets | no | yes | yes | yes |
| Dashboard view, filter, drill, export | yes, if shared | yes, if shared | yes, if source or dataset shared | yes |
| Jobs monitoring | no | no | yes, on permitted sources; not the worker panel | yes |
| SQL editor and compiled custom-field SQL | no | no | yes | yes |

### Inferences
- A viewer-facing app that matches these docs shows dashboards, not the data section. The data section (source, model, dataset, relationship, metric definition, git, jobs) is the Analyst/Admin surface.
- Explorer-facing self-service is the published dataset and business calculations, not a second copy of models and relationships.
- “Human must approve” for viewers is upstream: someone with deploy rights publishes, and someone shares the dashboard. The viewer does not approve semantic objects.

### Gaps
- The matrix does not list a separate row for “metric” or “dimension.” Dataset metrics sit under dataset CRUD (Analyst) versus business calculations (Explorer and Analyst). The docs do not say whether an Explorer’s business calculation is stored on the shared dataset or only on that person’s widget.
- Job monitoring and row-level permission were not fetched in full.
- The matrix does not mention `schedules.aml` or persistence. Those files live in the modeling layer, which Viewer and Explorer cannot open.

### URLs opened
Fetched in full (or saved in full by the fetch tool):

- https://docs.holistics.io/docs/
- https://docs.holistics.io/docs/how-holistics-works
- https://docs.holistics.io/docs/key-concepts
- https://docs.holistics.io/docs/datasets
- https://docs.holistics.io/docs/data-model
- https://docs.holistics.io/docs/metrics-in-datasets
- https://docs.holistics.io/docs/admin/user-roles
- https://docs.holistics.io/docs/moving-calculation
- https://docs.holistics.io/docs/calculation-builder
- https://docs.holistics.io/docs/guides/calculation-builder
- https://docs.holistics.io/docs/query-models
- https://docs.holistics.io/docs/persistence
- https://docs.holistics.io/docs/product-versions/3.0-vs-4.0
- https://docs.holistics.io/docs/git-version-control
- https://docs.holistics.io/docs/calculation-builder/available-calculations
- https://docs.holistics.io/docs/calculation-builder/available-calculations/comparative-calculations
- https://docs.holistics.io/reference/aql/functions
- https://docs.holistics.io/as-code/aql/cookbook/aql-period-comparison

Used from search excerpts only (not fetched as a full page in this pass):

- https://docs.holistics.io/docs/quickstart
- https://docs.holistics.io/docs/modeling
- https://docs.holistics.io/docs/relationships
- https://docs.holistics.io/docs/data-source-management
- https://docs.holistics.io/docs/admin/permission-system
- https://docs.holistics.io/docs/access-control/row-level-permission
- https://docs.holistics.io/docs/jobs/queues-and-workers
- https://docs.holistics.io/docs/monitoring/job-monitoring
- https://docs.holistics.io/docs/import-models
- https://docs.holistics.io/as-code/3.0-to-4.0-migration
- https://docs.holistics.io/docs/continuous-integration
- https://docs.holistics.io/docs/continuous-integration/automatic-dbt-integration
- https://docs.holistics.io/release-notes/connect-existing-git-repository
- https://docs.holistics.io/tutorials/transform-data
- https://docs.holistics.io/reference/aml/persistence
- https://docs.holistics.io/reference/aml/dataset
- https://docs.holistics.io/reference/aml/relationship
- https://docs.holistics.io/reference/aql/percent_of_total
- https://docs.holistics.io/reference/aql/relative_period
- https://docs.holistics.io/reference/aql/of_all
- https://docs.holistics.io/reference/aql/window-function
- https://docs.holistics.io/as-code/aql/cookbook/aql-cohort-retention
- https://docs.holistics.io/as-code/amql/aql-basic-modeling
- https://docs.holistics.io/docs/joins/fan-out-resolution
- https://docs.holistics.io/docs/charts/dynamic-content-blocks/gallery/retention-heatmap

Older doc sites linked from the 4.0 homepage and not opened: Holistics 2.0 docs, Holistics 3.0 docs.
