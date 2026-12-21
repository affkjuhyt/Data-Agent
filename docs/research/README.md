# Research kit: open-source data agents

Notes from reading other agents' code for the dynamic analyst agent
([`docs/design/agent.md`](../design/agent.md), `backend/services/worker_agent/agentic/`).
Verbatim quotes come only from permissive sources (Apache-2.0, MIT, CC BY), with the licence and
source named at the top of each document. AGPL, ELv2, Collate and non-commercial sources are
described in our own words, never quoted beyond identifiers, and nothing of theirs goes into the
product; `licences.md` has the matrix and what each licence allows.

| File | What |
| --- | --- |
| `dataagent-spring-ai-alibaba.md` | spring-ai-alibaba/DataAgent: its graph, planner, plan executor, Python sandbox, report and streaming UI, human review; appendix A has all 17 prompts |
| `agent-repos.md` | Data-Analysis-Agent, gpt-researcher, RD-Agent, WrenAI, ragflow (prompts), Memori; databend has no agent part |
| `ragflow-go.md` | ragflow's Go backend in depth: retrieval and rerank fusion, citations, chunkers, parent/child chunks, knowledge compilation, agentic RAG, the agent canvas runtime; what to port to documents/ and agentic/ |
| `ragflow-python.md` | ragflow's Python era (v0.20.5, v0.27.3), what the Go study could not read: structured data (row-as-chunk tables, `use_sql`, aggregate drill-through), DeepDoc table structure, chunk templates, metadata filters, RAPTOR/GraphRAG/TOC; judged against the 04/11/2026 retrieval baseline |
| `airbyte.md` | the Airbyte protocol, the Python CDK, the low-code YAML connector framework, state and incremental sync, PyAirbyte; what worker_ingest, source_drivers and the provider registry should take |
| `licences.md` | the licence of every component studied and what it allows a closed product (copy code, prompts, schemas, or study only); Airbyte's ELv2 parts (PyAirbyte, certified connectors, Connector Builder) studied clean-room; the audit of what this repo took, with fixes |
| `openmetadata-ingestion.md` | OpenMetadata's ingestion (Collate Community License: behaviour only, paraphrased, no code): query-log lineage and usage, profiler, data-quality runner and impact score, PII classification, dbt and semantic-view import, connector framework; gaps it exposed in our scans and a ranked build list |
| `openmetadata-skipped.md` | the three parts first marked "skip", in depth: the Flowable governance workflow engine, auto-approval, Elasticsearch/OpenSearch search; adapt a declarative review policy per proposal kind and risk tier, approval thresholds and guards, search boosts and RBAC-in-query on Postgres FTS + Qdrant |
| `openmetadata.md` | OpenMetadata's entity model (glossary, metric, data product, data contract, lineage, data quality), ingestion and governance workflows |
| `hybrid-specialist-probe.md` | Checklist + DS-AW Ask questions to verify `investigate_numbers` ∥ `investigate_documents` after deploy; agent-eval follow-up |
| `agent-ops-from-system-prompts.md` | Vận hành harness Ask (OP-1…8): clarify, blast-radius, present_gate, stream_contract, specialist cards, operator_view, deep_skill, correction_gate |
| `llm-agent-as-data-analyst.md` | Survey arXiv 2509.23988 (LLM/Agent-as-Data-Analyst): what it does well, which of its ideas the product takes (semantic operators, semi-structured tables, chart audit, two-way checks, document-to-table, eval augmentation) and which it cannot (fine-tuning, end-to-end numbers, video/3D), backlog DA-01…10 |
| `open-source-research.md` | Lượt nghiên cứu OSS 12/11/2026 (adopt / wrap / extract / reference / reject, PoC-1…5); báo cáo gốc ở `oss-agents.md`, `oss-data.md`, `oss-docs.md` |
| `oss-agents.md`, `oss-data.md`, `oss-docs.md` | Báo cáo gốc của lượt 12/11: agent, nền dữ liệu, tài liệu |
| `datasets.md` | Bộ dữ liệu thật có thể dùng (NYC 311, TLC, SEC EDGAR, cổng Việt Nam): nguồn, giấy phép, chỗ không truy cập được (12/11) |
| `holistics/` | Holistics 4.0: khung, lớp dữ liệu, báo cáo, blog (13/12); tóm tắt ở `holistics/README.md` |
| `qdata/` | qData v2.0.0 (nền tảng dữ liệu Java/Vue, Apache-2.0 + điều khoản bổ sung): 7 năng lực đọc từ code thật — AI text-to-SQL, mô hình hóa kho + khung chỉ tiêu, governance/masking, chất lượng, tích hợp/pipeline (SeaTunnel+DolphinScheduler), catalog/metadata, publish Data API, MDM (20/12); mục lục ở `qdata/README.md` |
| `qdata-mdm/` | qData-mdm v1.0.5 (nền MDM Java/Vue, Apache-2.0 + attribution): entity resolution + survivorship khai báo, maker-checker đơn thay đổi, phiên bản bất miễn, Data Service đọc có CLS theo field + call log, luật chất lượng làm cổng (21/12). Toàn bộ MDM ngoài phạm vi (ta là nền phân tích đọc); lấy *ý tưởng* trustScore→receipt, recommended-vs-final per-field, CLS đọc. Mục lục ở `qdata-mdm/README.md` |
| `qknow/` | qKnow (nền agent Java 17/Spring AI + Vue, Apache-2.0 + attribution): RAG lai Weaviate+Lucene (over-fetch→rerank), đồ thị tri thức (Neo4j — ta đã bỏ, D16), bot canvas, registry công cụ + MCP + Skills (SKILL.md progressive disclosure, agent-as-tool chặn vòng) (21/12). Nhiều ý trùng agent-builder đang mở — chỉ tham chiếu. Mục lục ở `qknow/README.md` |
| `qmodel/` | qModel v1.4.4 (nền quản lý/phục vụ model Java/Vue, giấy phép hỗn hợp): registry + 3 kiểu tích hợp (API/Python local/SSH-doc-only), hợp đồng I/O JSON-Schema, truy vết gọi, version change-digest, compute task (Redis ZSet) (21/12). ~80% ngoài phạm vi (ta không phải nền model-ops); lấy *ý tưởng* change-digest, resource usage vào receipt, coerce input theo hợp đồng. Mục lục ở `qmodel/README.md` |
| `qontology/` | qOntology (nền ontology engineering Java 17/Spring Boot 3 + Vue, Apache-2.0 + attribution): object type/attribute/relation/`OmDataType`/term/data-rule/OWL axiom, binding ontology→dữ liệu thật + materialize Neo4j, hỏi đáp NL→Cypher (21/12). Bỏ đồ thị/Neo4j/NL→Cypher (D16); lấy *ý tưởng* chuẩn kiểu dữ liệu nghiệp vụ dùng lại (`OmDataType`), catalog short-cut, term glossary giàu trường. Mục lục ở `qontology/README.md` |

The clones are not committed. Paths in the notes are relative to a shallow clone of each repo
(`git clone --depth 1 <url>`), made on 2026-11-02; WrenAI's `wren-ai-service` was read from a
branch that still has it, as the notes say.
