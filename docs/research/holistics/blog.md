# Holistics blog: product and design rules

Scope: Holistics' own blog, plus pages the docs index and homepage link, read on 13 December 2026. Prefer 2023 onward. Older posts are labeled. A claim is **shipped** only when the post describes it as already in the product. A claim is **opinion / evaluation frame** when the post argues a design without saying it shipped. These notes do not recommend adding AML or AQL as a second language in another product. Holistics' essays describe why *their* modeling language and *their* query language exist; that is not a prescription to place a second semantic language beside one a product already has.

Index walk: `https://www.holistics.io/blog/` and `https://www.holistics.io/blog` returned the same long archive, newest first, from 10 September 2026 back through 22 June 2016. The fetched page had no "next page" link. `https://www.holistics.io/blog/page/2/` returned 404. `https://www.holistics.io/blog/all-posts/` is a second listing of the same archive ("Seeded archive structure for the new Middleman blog"). Hiring, interview, and company-news titles were scanned and not read in full. Product, design, semantic-layer, self-service, canvas, and agentic posts were read. Guessed slug `https://www.holistics.io/blog/slice-n-dice-a-self-service-story/` returned 404; the index lists "Slice n' Dice: A Self-Service Story" (Huy Nguyen, 30 May 2025) but the body was not opened.

## What workspace shape do the posts argue for (one project, one sidebar, reporting versus development)?

### Takeaway
The blog does not contain an essay that says "one project, one sidebar." The shipped navigation rule is in the 4.0 release notes, not the blog: one sidebar for the whole app, with Reporting and Development as two modes whose contents swap, and with what appears in that sidebar set by role. The blog's workspace argument is about two environments (build, then publish) and about canvas dashboards as the surface end users see, not about a pile of product modules.

### Cited Findings
- **Documented feature, not a blog post.** Release notes dated 16 September 2026: "one universal sidebar for the whole app." They "removed the legacy navigation structure that built up across past versions." The sidebar is where you browse content, switch tabs, and find key actions. For builders, Reporting and Development are two modes; the sidebar stays in place and its content changes with the mode. Admins and analysts see both environments, plus SQL editor, Embedded analytics, and Resources in the bottom section. Explorers see datasets and dashboards, with favorites, search, and create in the top row. Viewers see only the dashboards they can access, with favorites and search. Version 4.0 workspaces get this by default; earlier versions keep the old navigation. — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- **Community announcement, not a blog post; search excerpt only, full page not opened.** A community post dated 10 September 2026 says the same one-sidebar change would release on 16 September 2026 for version 4.0, and lists explorer items as Datasets, Reports & Dashboards, Shared with me, and Personal. — [community thread](https://community.holistics.io/t/launched-new-navigation-one-sidebar-for-the-whole-app/2756)
- **Documented feature, search excerpts, full pages not opened.** Development is a sandbox for models, datasets, and dashboards; Production on the Development page is read-only. Publish sends the master branch to end users. Reporting and Development folder trees are separate. Canvas dashboards can be created in Development (code editor and visual editor, for admins/analysts) or in Reporting (visual editor only, for authorized users except viewers). Direct editing in Reporting is a setting ("Allow direct Dashboard Editing in Reporting") and writes straight to `master`. Public canvas dashboards are visible in both environments. Personal canvas dashboards live on `members-spaces` branches. Quick dashboards are legacy and "deprecated for all new accounts created since February 10, 2026"; existing accounts can turn them off in Administration. — [Development and production](https://docs.holistics.io/docs/development/dev-prod-mode), [Canvas dashboard](https://docs.holistics.io/docs/dashboards), [Developing in Development](https://docs.holistics.io/docs/canvas-dashboard/create-edit-canvas-dashboard/in-development), [Developing in Reporting](https://docs.holistics.io/docs/canvas-dashboard/create-edit-canvas-dashboard/in-reporting), [Quickstart](https://docs.holistics.io/docs/quickstart)
- **Shipped, blog.** Canvas Dashboard (13 August 2024, Phuc Nguyen) replaces a rigid chart grid with freely placed blocks: visualization, markdown text, and controls (filters, period comparisons, drills). It is defined as code so components and functions can be reused, sections generated, and changes versioned. Themes (palette, type, light/dark) are written in their typed language "instead of terribly-looking YAML." The post's design claim: dashboards are not dead; rigid layout and no reuse are what made them fail. — [Introducing Canvas Dashboard](https://www.holistics.io/blog/introducing-dashboard-as-code/)
- **Shipped, blog retrospective.** "30 Best Holistics Features Shipped in 2025" (page date 9 September 2026, Huy Nguyen) says 2025 canvas work added tabs (several connected dashboards in one interface, loaded per tab), default templates, component reuse, and a dedicated development environment so end users see finished dashboards. It also says they shipped tagging, content endorsement, and archiving so a growing workspace stays findable, and Embed Portal as a mini-BI inside a customer's product. — [2025 product highlights](https://www.holistics.io/blog/2025-product-highlights/)
- **Shipped, blog product update.** June 2026 updates describe a new Explore interface that pulls ask-AI, breakdown, time drill, and run into the toolbar, and a right-click from a Reporting dashboard to its Development view. March 2026 updates: field tooltips show label and description to explorers; formula, model, and type sit on a Definition tab; mobile layout can be set in Reporting without the development layer; the sidebar gained a jump to the dataset definition. — [June 2026 product updates](https://www.holistics.io/blog/power-bi-migration-new-explore-embed-events/), [March 2026 product updates](https://www.holistics.io/blog/chat-to-refine-charts-mobile-view/)
- **Opinion, blog.** Self-service means business users answer without (or with minimal) help from the data team. The data team's job in that picture is governance and shared metrics, not a second screen for every request. Anthony Thong Do, 30 June 2025, says conversational UI is an example, "not to say that analytics should be done entirely on a conversational interface." — [The Future Of Self-Service BI Is AI-Guided](https://www.holistics.io/blog/self-service-bi-future/)
- **Docs index, not a blog post.** The docs home (Holistics 4.0) describes one platform: governed metrics for dashboards, self-service, and AI; AML for models; AQL for queries; Git as source of truth. It links "Product philosophy," not a second product surface. — [Holistics Docs](https://docs.holistics.io/docs/)
- **Documented principles, search excerpt, full page not opened.** Product philosophy lists "Centralized definition, decentralized access": codify definitions once, let everyone build on that base. It also prefers declarative over imperative, short feedback loops, and reliability through code. — [Product philosophy](https://docs.holistics.io/docs/philosophy)

### Inferences
- The shape they shipped in 2026 is one app and one sidebar, not one module per job. Reporting is what viewers and explorers live in. Development is the modeler's mode in the same sidebar. End users are not given the code editor, SQL editor, embed settings, or resources tray.
- Canvas is the dashboard they tell new accounts to use. Quick dashboards are the earlier design, turned off for accounts created from 10 February 2026. That replacement is documented in the docs, not argued as a blog essay.
- "One project" is the Git project behind Development and Reporting (one codebase, two views, publish from the branch). The blog assumes that; the release notes and development docs state it.

### Gaps
- No blog essay was found that lists sidebar contents as a design rule. The role split is a release note and a community post.
- "Slice n' Dice" (30 May 2025) is on the index and was not opened (guessed URL 404).
- "Death to Dashboards, Really?" (Cedric Chin, 12 February 2024) and "The Emotional Needs of Dashboarding" (Cedric Chin, 23 January 2024) were not opened. The canvas post restates the "dashboards aren't dead" argument without quoting those posts.

## What do they say about metrics composing other metrics, and about a missing definition being proposed then approved by a human?

### Takeaway
From 2023 they argue that a metric must be built from other metrics, with dimensions chosen at query time. By 2024 they say that is what AQL does, and that SQL and Looker-style measures fail because the smallest composable unit is a whole query. In 2026 a blog essay says governance should move from writing every definition by hand to approving definitions an agent drafts, in a pull request. A separate, documented explore workflow lets a person create an ad-hoc field and an analyst promote it; that workflow was not found as a blog essay.

### Cited Findings
- **Opinion in 2023; the query language in the talk is explicitly not the product.** "How Would An Ideal Semantic Layer Look Like?" (Huy Nguyen, 28 April 2023) says an ideal layer: abstracts above SQL; decouples metrics from dimensions so dimensions are supplied at query time; lets "new metrics [be] composed of existing ones"; is join-aware across models. The same-day vs 7-day activation example is the reason: a table-centric model duplicates models for a small change. A made-up `select(...)` query is shown, then: "(This is not Holistics by the way. Still a made-up example)." A ChatGPT-like box on top is a sketch, not a launch. They cite ThoughtSpot CTO Amit Prakash's six metric classes (simple aggregation, scalar combination, joins, windows, multiple levels of detail, multi-fact) and say several exist inside proprietary tools. — [How Would An Ideal Semantic Layer Look Like?](https://www.holistics.io/blog/the-ideal-semantic-layer/)
- **Design argument plus a product they say they built.** "Metrics Deserve Better Composition Than What SQL Allows" (Tan Huynh, 22 May 2024) says SQL's smallest unit of composition is a whole query, so a local change (count only women, nested average) forces a new query and a join back. LookML and dbt metrics reuse a measure, but still fall back to a derived table for nested aggregation, and that derived table is wrong when the user groups by a dimension the table did not include. AQL is presented as the language where the metric is the smallest unit. The outro says AQL is not a replacement for SQL; SQL remains the language for transforming and cleaning data. "A language that was designed with metric as a first-class citizen" is the gap they claim to fill. — [Metrics Deserve Better Composition Than What SQL Allows](https://www.holistics.io/blog/metrics-deserve-better-composition/)
- **Opinion about language levels; AMQL named as their level-4 language.** "4 levels of Analytics-as-Code" (Huy Nguyen, 25 March 2024) says YAML and SQL plus Jinja string interpolation cannot decompose and recompose both modeling and querying. Level 4 is a programmable language. Holistics AMQL is given as an example, with Const, Func, Module, extend, and composable metric expressions. The post is a maturity model for tools, not a changelog. — [4 levels of Analytics-as-Code](https://www.holistics.io/blog/4-levels-of-analytics-as-code/)
- **Design essay; AQL described as what already powers their AI.** "AQL: A Better Output Query Language for Agentic Analytics" (Huy Nguyen, 30 June 2026) distinguishes metric-as-string (compose by pasting SQL) from metric-as-language-construct (compose an expression tree). The worked example is `refunded_revenue = revenue | where(...)`, then `refund_rate = safe_divide(refunded_revenue, revenue)`, then `percent_change(revenue, vs: previous_quarter)` filtered by `refund_rate > 0.05`, without repeating the revenue formula. "AQL is the query language that powers agentic and AI analytics in Holistics." Natural language is said to generate AQL, which a person can inspect and which compiles to warehouse SQL. They report that, in their system, the model generates correct AQL more reliably than SQL as questions get harder, and they attribute that to fewer decisions, not to training-data volume. — [AQL: A Better Output Query Language for Agentic Analytics](https://www.holistics.io/blog/agentic-query-language/)
- **Opinion and checklist, with one explicit approval sentence.** "What Is Self-Service Analytics?" (Huy Nguyen, 9 September 2026): "Governance moves from authoring to approving, where a data team reviews proposed definitions in a pull request instead of writing each one by hand, and coverage grows from the questions people actually ask." The same post's five requirements include valid composition (the engine rejects averaging a ratio or summing across a fan-out) and "Definitions as code" (a change ships with review, history, and rollback). The red flag for binding definitions is an agent that writes fresh SQL or reads a glossary in a prompt. The worked story is an agent that finds `enterprise_account` and `net_revenue_retention`, gets a non-additive average rejected, and recomputes from revenue measures. That story is an illustration of the checklist, not a screenshot of a shipped propose button. — [What Is Self-Service Analytics?](https://www.holistics.io/blog/self-service-analytics/)
- **Documented feature, search excerpt, full page not opened. Not found on the blog.** Promote Ad-hoc Fields: users create ad-hoc fields while exploring; "business users propose metrics by creating ad-hoc fields; analysts review and promote the best ones." Steps: explore, create, review formula/grain/filters, promote from Development into a dataset metric or dimension. — [Promote Ad-hoc Fields](https://docs.holistics.io/docs/modeling/field-promotion)
- **Documented language rules, search excerpts, full pages not opened.** AQL docs: metrics are first-class objects; a metric can be defined from other metrics (`orders_per_user = total_orders / total_users`); a measure lives on a model, a metric on a dataset; "Complement, not a replacement of SQL." AML docs: AML models, AQL queries; they are a pair, not two competing semantic languages. — [AQL overview](https://docs.holistics.io/as-code/aql), [Defining a metric](https://docs.holistics.io/as-code/aql/learn/defining-a-metric), [AML overview](https://docs.holistics.io/as-code/aml)
- **Marketing page, not a blog post, opened.** The homepage shows revenue, then ARPU from revenue, then LTV from ARPU, and a customer quote that metrics can be defined on other metrics. It also shows an AI turn that asks the user which inactivity window counts as "lost" before continuing. That ask-before-guessing behavior is on the homepage; the 2025 self-service essay still treats a similar dialogue as an example, not as a claim that the dialogue shipped. — [Holistics homepage](https://www.holistics.io/)
- **Opinion, 2023, human still required for accuracy.** "LLM Is Not Enough" (Thanh Dinh, 28 June 2023) says mapping a request onto predefined metrics, or creating new metrics, is required, and that accuracy "is virtually impossible to fix without human interference." It also says pulling an analyst back in can defeat self-service. The promised follow-up, that the then state of the art semantic layer is not enough, is announced and was not found as its own post on the index. — [LLM Is Not Enough](https://www.holistics.io/blog/large-language-model-self-service-analytics/)

### Inferences
- Composition is a stated design rule across 2023 (aspiration), 2024 (AQL as the mechanism), and 2026 (AQL as the AI's output). The 2023 post must not be read as a shipped Holistics language.
- The human-approval rule appears in two different places that should not be collapsed. The September 2026 blog says a person approves a proposed definition in a pull request. The docs say an analyst promotes an ad-hoc explore field. Neither blog post describes a product button labeled "propose missing metric."
- AML and AQL are Holistics' own pair (model vs query). The 2024 and 2026 essays argue against metric-as-SQL-string and against a fixed metric-plus-dimension form. They do not say another product should add AML or AQL beside an existing semantic language.

### Gaps
- No blog post was found that walks a missing-definition proposal through a human approval UI.
- The field-promotion page was not fetched in full; the workflow above is from the search excerpt.
- Whether homepage "AI asks before it guesses" matches a specific shipped release was not tied to a product-update post in this pass.

## What do they say is a mistake (semantic leakage into raw SQL, cloning embed/white-label/Sheets as the product, too many modules)?

### Takeaway
The mistake they name, repeatedly from 2024 through 2026, is business logic leaving the governed layer: derived tables, dashboard formulas, spreadsheets, and especially an AI that falls back to raw SQL on the second question. They do not say that cloning embed, white-label, or Google Sheets is a mistake. They sell embed and white-label. Sheets appears as an old how-to and as a 2026 data-dictionary tip, not as a product to copy. "Too many modules" is not a blog phrase; the release notes say they removed navigation that had accumulated across versions.

### Cited Findings
- **Opinion / evaluation frame, 2026.** Semantic leakage is defined as business logic escaping into dbt or derived tables, dashboard formulas, spreadsheets, and analyst memory. When a layer cannot express nested aggregation, period comparison, cross-grain ratios, running totals, multi-step metrics, or cohorts, three things follow: derived tables that bypass the layer, calculations in the dashboard or a spreadsheet, and tickets back to analysts. If AI cannot express the question, it "falls back to raw SQL (reintroducing hallucination risks) or simply returns nothing." The ceiling of the layer is the ceiling of self-service and of the agent. — [12 Best Semantic Layer Tools for AI and BI in 2027](https://www.holistics.io/blog/semantic-layers/) (Huy Nguyen, 27 August 2026)
- **Opinion, names a failure mode.** Level 2 (metric + dimension + time payload) is "conditional governance": governed on easy questions, probabilistic when the question is hard, because the system silently generates SQL. "A weak semantic layer postpones the text-to-SQL problem rather than eliminating it. And postponement with false confidence is a worse failure mode than the original problem." The human analyst used to notice the tool's limit and write SQL on purpose; with AI there is often no analyst in the loop, and the user cannot see that the follow-up left the layer. — [The Three Levels of AI Analytics Maturity](https://www.holistics.io/blog/ai-analytics-maturity-levels/) (Huy Nguyen, 4 September 2026)
- **Opinion, same three-level frame aimed at agents.** Level 1 is text-to-SQL. Level 2 falls back to raw SQL or refuses. Level 3 stays inside a composable query language. "A rigid layer that cannot bend to your business is a layer your agent will keep escaping from." A catalog is not this layer: a catalog says a revenue column exists; the layer says which revenue is correct and who may see it. — [The Best Data Intelligence Layers for AI Agents](https://www.holistics.io/blog/data-intelligence-layers-for-ai-agents/) (Huy Nguyen, 7 September 2026)
- **Opinion, same leakage inside a metric DSL.** In the June 2026 AQL essay, an ad-hoc metric DSL whose custom metrics are SQL strings still leaks the period comparison into raw SQL. Measure-aware SQL (`MEASURE(revenue)` in Snowflake Semantic Views or Databricks Metric Views) fixes vocabulary and not grammar: the model still writes CTEs for quarter-over-quarter. — [AQL essay](https://www.holistics.io/blog/agentic-query-language/)
- **Opinion, 2026 self-service essay.** Desktop self-service (Tableau, Qlik, Excel) is the high-freedom, low-trust swing: "Logic forked per workbook, and spreadmarts followed." A glossary in the prompt is advisory and does not stop the agent writing its own SQL. Averaging a precomputed ratio and summing an order-level fee across a fan-out join are the two structural errors called out. — [What Is Self-Service Analytics?](https://www.holistics.io/blog/self-service-analytics/)
- **Opinion, 2024, YAML and Jinja as the inadequate step.** Level 2 analytics-as-code (YAML in Git) is readable but not a development language. Jinja interpolation of SQL is "a terrible band-aid." They do not say YAML must be deleted from other tools; they place their AMQL at the next level. — [4 levels of Analytics-as-Code](https://www.holistics.io/blog/4-levels-of-analytics-as-code/)
- **They do not call embed or white-label a mistake.** 2025 highlights present Embed Portal, dynamic schema per viewer, and embedded AI as shipped product. November 2026 guides treat white-label (logo, color, domain, and deeper styling) and a semantic layer under every tenant as what an embedded product should have. A buy-path failure they do name, in search excerpts of a page not fully opened here, is an embed that cannot be changed or restyled, so the analytics page "looks like it was designed by a different company," and a build-path failure in which in-app analytics becomes "a second product hiding inside the first one." That is an argument about someone else's SaaS, not a Holistics post saying "do not clone our embed." — [2025 highlights](https://www.holistics.io/blog/2025-product-highlights/), [white-label platforms](https://www.holistics.io/blog/white-label-analytics-platforms/), [embedded BI guide](https://www.holistics.io/blog/embedded-business-intelligence-guide/), [embedded tools list](https://www.holistics.io/blog/best-embedded-analytics-tools/)
- **Sheets is not framed as the product to clone.** The index includes a 12 February 2026 tip, "Create a Spreadsheet-Based Data Dictionary," and older Sheets/CSV tutorials. Those were not opened. Nothing in the posts that were opened says "do not become Google Sheets."
- **Navigation accumulation, docs not blog.** The 16 September 2026 release note says the old navigation "built up across past versions" and was replaced by one sidebar. It does not use the words "too many modules." — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- **Homepage comparison, marketing, opened.** "Not all semantic layers are equal" is a homepage section: complex questions that fall back to table calculations or raw SQL lose both self-service and governance. That section is a product claim on the marketing site, parallel to the August 2026 blog essay of the same name. — [Holistics homepage](https://www.holistics.io/)

### Inferences
- The design rule that is actually in their writing is: if the semantic layer cannot express the question, the answer will leak, and an AI fallback to SQL is worse than a visible limit because the user still trusts the layer.
- Embed, white-label, and a spreadsheet data dictionary are things they publish as uses or features. Treating "don't clone those" as a Holistics rule would be inventing a sentence they did not write.
- A pile of screens shows up only as the navigation they retired in September 2026, and only in docs and community, not as a blog manifesto.

### Gaps
- No blog sentence was found that says cloning embed, white-label, or Sheets is a product mistake.
- "Build vs Buy Embedded Analytics" was seen only as a search excerpt, not opened in full, so the "second product" quotation should stay tied to that excerpt.
- The February 2026 spreadsheet data-dictionary post was not opened.

## Which 2024–2026 posts change an earlier design, and what did they replace?

### Takeaway
2024 replaces a rigid dashboard grid with Canvas and replaces "YAML plus SQL strings" as their target with a programmable metric language. 2025 ships the AI chat they had sketched in 2023 and extends Canvas (tabs, templates, reuse) and embed. 2026 reframes AQL, which 2024 introduced for human metric composition, as the language the AI must emit, and the docs (not the blog) retire quick dashboards for new accounts and replace the old header navigation with one sidebar.

### Cited Findings
- **2023 position that later posts move past. Opinion, and labeled as not the product.** April 2023 ideal-layer talk: metrics should compose, dimensions at query time, a natural-language box on a made-up query language. Explicitly "not Holistics." June 2023 LLM essay: an LLM should emit "an API request format, or a high-level query language," and the next post would argue the current semantic layer is not enough. That next post was not found. — [ideal semantic layer](https://www.holistics.io/blog/the-ideal-semantic-layer/), [LLM Is Not Enough](https://www.holistics.io/blog/large-language-model-self-service-analytics/)
- **25 March 2024.** Analytics-as-code levels. Replaces the idea that "any tool with Git and YAML is as-code." YAML/Git is level 2; a typed markup is level 3; a programmable language (they name AMQL) is level 4. Jinja-in-SQL is the thing level 4 is meant to make unnecessary. — [4 levels](https://www.holistics.io/blog/4-levels-of-analytics-as-code/)
- **22 May 2024.** Metric composition essay. Replaces derived-table workarounds for nested metrics with AQL, which they say they built. SQL stays for transforms. — [metrics composition](https://www.holistics.io/blog/metrics-deserve-better-composition/)
- **13 August 2024. Shipped.** Canvas replaces rigid grid dashboards and one-off chart placement. Reusable components, version control, and typed themes replace copying dashboards and styling in YAML. — [Canvas](https://www.holistics.io/blog/introducing-dashboard-as-code/)
- **28 May 2025. Shipped announcement, search excerpt plus index; full essay not re-read line by line beyond the search extract.** "Introducing Holistics AI" (Tri Duong): Ask AI on the reporting home and the left nav, dataset chosen without the user naming it, answers grounded in the semantic layer, AQL used so the model can query in steps. This is the product version of the 2023 chatbot sketch. — [Introducing Holistics AI](https://www.holistics.io/blog/introducing-holistics-ai/)
- **30 June 2025. Opinion, with a 13 May 2023 update note still in the article.** AI-guided interface plus semantic layer is the future of self-service. Analysts split toward analytics engineering or toward a business specialty. Conversational UI is not declared the only UI. The article says it was first posted on Anthony Thong Do's personal blog. — [self-service future](https://www.holistics.io/blog/self-service-bi-future/)
- **2025, written up 9 September 2026 as shipped.** Canvas gains tabs, templates, reuse, and a development environment. Embed Portal, dynamic data sources, and embedded AI are added. Tagging, endorsement, and archiving are added for a crowded workspace. These are described as features that shipped, not as a reversal of Canvas. — [2025 highlights](https://www.holistics.io/blog/2025-product-highlights/)
- **10 February 2026. Documented, not a blog post.** Quick dashboards deprecated for new accounts. Canvas is the dashboard they recommend. This is the concrete replacement of the pre-Canvas dashboard for new workspaces. — [Canvas dashboard docs](https://docs.holistics.io/docs/dashboards)
- **30 June 2026.** AQL essay. Does not replace AQL. It replaces the 2023 picture in which the model emits "an API request or a high-level query" and the 2024 picture in which AQL is mainly a human metric language. The new claim is that the AI's output language is the design problem, and AQL is that output: governed, short enough to check against the question, and expressive enough that the model does not drop to SQL. Metric-as-string DSLs and measure-aware SQL are the designs this essay says lose on the hard question. — [AQL essay](https://www.holistics.io/blog/agentic-query-language/)
- **April–June 2026 product updates. Shipped.** Open Semantic Layer API (query a dataset's metrics as JSON) is announced as shipped in the April 2026 update, so the same definitions can be called outside dashboards. June 2026: Explore toolbar replaces the "junk drawer" viz settings; a Reporting dashboard can jump to Development. — [April 2026 updates](https://www.holistics.io/blog/ai-chat-history-open-semantic-layer/), [June 2026 updates](https://www.holistics.io/blog/power-bi-migration-new-explore-embed-events/)
- **16 September 2026. Documented.** One sidebar replaces the legacy header-and-nav that had accumulated. Reporting vs Development becomes a mode switch, not two apps. — [New navigation](https://docs.holistics.io/release-notes/new-navigation)
- **27 August 2026. Opinion, not a reversal.** Vibecoding newsletter: once executives use an agent, analytics-engineering demand goes up, because follow-up questions hit missing datasets and bad definitions. The data team's job moves upstream, toward a foundation agents and people can explore. Local agentic tooling is mentioned as already released (the CEO used the CLI). This does not retire dashboards or the semantic layer. — [Vibecoding Analytics](https://www.holistics.io/blog/vibecoding-analytics/)

### Inferences
- The through-line is one semantic substrate getting more expressive, then becoming the thing AI must speak, then being published (API, embed, MCP on the marketing site). Canvas is the reporting surface that replaced the rigid dashboard, later extended rather than replaced.
- Two 2026 changes that alter the earlier UI live in docs, not in a design essay: quick dashboards off for new accounts (10 February 2026) and one sidebar (16 September 2026).

### Gaps
- The "part 2" promised in June 2023, on why the then semantic layer was not enough, was not found as a titled post. The 2024 AQL essay and the 2026 maturity essays cover that argument without saying they are that sequel.
- Introducing Holistics AI was not fetched as a full page in this pass; the ship claim is from the search extract and the index blurb.
- AML compiler rewrite (Duy Phan, 1 July 2026) is an implementation change (TypeScript to Rust), not a product-design change, and was not opened.

## Which claims appear only on the blog and not as a documented feature?

### Takeaway
The blog's original claims are the evaluation frames: semantic ceiling, semantic leakage, conditional governance, the four levels of analytics-as-code, the three levels of AI analytics, and "governance moves from authoring to approving." AQL, Canvas, Ask AI, Embed Portal, the Open Semantic Layer API, Development versus Reporting, and ad-hoc field promotion are documented as product. The one-sidebar role split is a release note, not a blog essay. Several 2023 sentences are explicitly sketches.

### Cited Findings
- **Blog frame, not a feature name in the docs pages opened.** "Conditional governance," the three-level maturity model, and the diagram of questions above and below the self-service ceiling. The August 2026 semantic-layer roundup says the diagram is adapted from "Not all semantic layers are equal," which is also the homepage section title. Docs search excerpts mention "semantic ceiling" on the AQL overview as a concept, with a pointer to "Why Holistics," but the maturity levels and the named failure mode are blog arguments. — [maturity](https://www.holistics.io/blog/ai-analytics-maturity-levels/), [semantic layers roundup](https://www.holistics.io/blog/semantic-layers/), [data intelligence layers](https://www.holistics.io/blog/data-intelligence-layers-for-ai-agents/)
- **Blog checklist, not a shipped control.** The five requirements (binding definitions, valid composition, expressiveness, inspectability, durable output) plus "definitions as code" and permissions, and the sentence that a team reviews agent-drafted definitions in a pull request. Git review of analytics code is documented as analytics-as-code. The specific shift "agents draft, humans only approve" is the blog's operating picture. — [self-service 2026](https://www.holistics.io/blog/self-service-analytics/)
- **Blog history, not a feature.** The four levels from binary files to a programmable language, and the claim that most "as-code" tools stop at YAML. — [4 levels](https://www.holistics.io/blog/4-levels-of-analytics-as-code/)
- **Explicitly not shipped at the time.** April 2023 made-up query language and ChatGPT box ("not Holistics"). June 2025 essay's sample chatbot, with the author's caveat that conversation is not the whole UI. June 2023 claim that a follow-up post would show the semantic layer is not enough. — [ideal layer](https://www.holistics.io/blog/the-ideal-semantic-layer/), [self-service future](https://www.holistics.io/blog/self-service-bi-future/), [LLM essay](https://www.holistics.io/blog/large-language-model-self-service-analytics/)
- **Blog observation, not a feature.** Vibecoding's three observations (people have to try the agent, coordination cost drops, executive use increases modeling demand). The CLI/agent tooling it refers to is described as already launched. — [Vibecoding Analytics](https://www.holistics.io/blog/vibecoding-analytics/)
- **Documented, so not blog-only.** AQL as the query language, including composition and compile-to-SQL. AML as the modeling language. Canvas blocks, code dashboards, dev vs reporting, publish. Field promotion. Open semantic layer API (blog says shipped April 2026; docs have an Open Semantic Layer page). Ask AI (May 2025 announcement). Embed Portal (2025 highlights plus later embed guides). One sidebar and role-based contents (16 September 2026 release notes). Quick dashboard deprecation (10 February 2026, canvas docs).
- **Homepage and AQL marketing page, not the blog, and not fully separated from product.** Homepage: AI and point-and-click read the same metrics; AI asks which definition before guessing; metrics stack. Those are marketing claims. They were not matched, in this pass, to a docs page that specifies the ask-before-guess UI. — [homepage](https://www.holistics.io/)

### Inferences
- Use the blog for the rule (do not let logic leak; metrics compose; a person approves a new definition; builders and viewers do not see the same tools). Use docs and product-update posts for what is actually in the app.
- Anything in the April 2023 talk, the June 2023 "next post," or the June 2025 sample dialogue is an argument unless a later post says it shipped.

### Gaps
- Docs pages for philosophy, AQL, AML, field promotion, dev/prod, and canvas were not all fetched in full. Excerpts are marked above. A claim that something is "only on the blog" could be wrong if a docs page not opened already states it.
- anfra, mentioned in the 9 September 2026 self-service post as an open-source framework from the same team for agent-built BI apps, was not checked against docs.holistics.io. It is described in that post as a separate Apache-2.0 project, not as a Holistics screen.

### URLs opened

Fully retrieved (page body or full-page tool output):

- https://www.holistics.io/blog/
- https://www.holistics.io/blog
- https://www.holistics.io/blog/all-posts/
- https://www.holistics.io/blog/page/2/ (404)
- https://www.holistics.io/
- https://docs.holistics.io/docs/
- https://docs.holistics.io/release-notes/new-navigation
- https://www.holistics.io/blog/the-ideal-semantic-layer/
- https://www.holistics.io/blog/4-levels-of-analytics-as-code/
- https://www.holistics.io/blog/metrics-deserve-better-composition/
- https://www.holistics.io/blog/introducing-dashboard-as-code/
- https://www.holistics.io/blog/large-language-model-self-service-analytics/
- https://www.holistics.io/blog/self-service-bi-future/
- https://www.holistics.io/blog/self-service-analytics/
- https://www.holistics.io/blog/agentic-query-language/
- https://www.holistics.io/blog/ai-analytics-maturity-levels/
- https://www.holistics.io/blog/semantic-layers/
- https://www.holistics.io/blog/data-intelligence-layers-for-ai-agents/
- https://www.holistics.io/blog/vibecoding-analytics/
- https://www.holistics.io/blog/2025-product-highlights/
- https://www.holistics.io/blog/white-label-analytics-platforms/
- https://www.holistics.io/blog/customer-facing-analytics/
- https://www.holistics.io/blog/embedded-business-intelligence-guide/
- https://www.holistics.io/blog/best-embedded-analytics-tools/
- https://www.holistics.io/blog/looker-bi-tool-review/
- https://www.holistics.io/blog/slice-n-dice-a-self-service-story/ (404)

Search excerpts only (not full pages). Do not treat these as fully read:

- https://www.holistics.io/blog/introducing-holistics-ai/
- https://www.holistics.io/blog/power-bi-migration-new-explore-embed-events/
- https://www.holistics.io/blog/chat-to-refine-charts-mobile-view/
- https://www.holistics.io/blog/ai-chat-history-open-semantic-layer/
- https://www.holistics.io/blog/smart-follow-ups-branded-chatbot-auto-run/
- https://www.holistics.io/blog/embedded-analytics-for-saas/
- https://www.holistics.io/blog/build-vs-buy-embedded-analytics/
- https://www.holistics.io/blog/ai-agents-for-data-analysis/
- https://www.holistics.io/blog/agentic-bi-vs-traditional-bi/
- https://community.holistics.io/t/launched-new-navigation-one-sidebar-for-the-whole-app/2756
- https://docs.holistics.io/docs/philosophy
- https://docs.holistics.io/docs/development/dev-prod-mode
- https://docs.holistics.io/docs/dashboards
- https://docs.holistics.io/docs/canvas-dashboard/create-edit-canvas-dashboard/in-development
- https://docs.holistics.io/docs/canvas-dashboard/create-edit-canvas-dashboard/in-reporting
- https://docs.holistics.io/docs/quickstart
- https://docs.holistics.io/docs/modeling/field-promotion
- https://docs.holistics.io/as-code/aql
- https://docs.holistics.io/as-code/aql/learn/defining-a-metric
- https://docs.holistics.io/as-code/aml
- https://docs.holistics.io/docs/analytics-as-code
- https://docs.holistics.io/docs/open-semantic-layer
- https://docs.holistics.io/docs/modeling
- https://www.holistics.io/aql/
- https://www.holistics.io/as-code/
- https://www.holistics.io/blog/author/tan/
- https://www.holistics.io/blog/author/anthony/

Index titles noted and not opened: persuasion newsletter (10 September 2026), AML compiler rewrite (1 July 2026), House Mates partner post, spreadsheet data dictionary (12 February 2026), Why is Text-to-SQL so hard? (27 January 2026), Death to Dashboards (12 February 2024), Emotional Needs of Dashboarding (23 January 2024), Self-Service Analytics Maturity Scorecard (9 August 2024), Aggregate Awareness (14 August 2024), and the pre-2023 archive except where a later post cites it. "Actual Self Serve in Business Intelligence" and "Self Service Business Intelligence is a Business Outcome" are on the index as older posts (about 2021 from their place in the archive) and were not opened.
