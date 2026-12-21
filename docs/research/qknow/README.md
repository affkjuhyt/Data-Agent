# qKnow — nghiên cứu tham chiếu

Đọc **code thật** của qKnow (Jiangsu Qiantong Technology) để lấy **ý tưởng + thiết kế** cho Data-Agent. Bản sao
cục bộ tại `~/Dev/Projects/qKnow`, đọc ngày **21/12/2026**. Stack qKnow: Java 17 / Spring Boot 3 / MyBatis-Plus +
Vue 3; agent dựng trên **Spring AI** và **Spring AI Alibaba Graph** (`com.alibaba.cloud.ai.graph`), vector store
**Weaviate**, full-text **Lucene**, đồ thị **Neo4j**, trích phi cấu trúc qua **DeepKE**.

**Giấy phép:** Apache-2.0 **kèm điều khoản bổ sung của qKnow** (mọi file nguồn mang header bắt buộc giữ logo qKnow,
thông báo bản quyền/giấy phép và attribution; gỡ các dấu hiệu đó cần giấy phép thương mại). Phần mã chức năng là
Apache-2.0 nên **trích dẫn ý tưởng + nêu tên module/class trong ghi chú nội bộ** là hợp lệ. **Không** đưa mã,
prompt nguyên văn, bảng SQL hay thương hiệu qKnow vào sản phẩm. Đây chỉ là tham chiếu ý tưởng + thiết kế logic.

## Ma trận năng lực

| File | Năng lực qKnow | Module đọc |
| --- | --- | --- |
| [`knowledge-base-rag.md`](knowledge-base-rag.md) | KB/RAG: Weaviate (vector) + Lucene (full-text), hybrid chạy song song rồi hợp nhất theo **weighted_score** hoặc **reranking_model**, over-fetch `topK=200` khi bật rerank, chunk cha/con (`docForm`/`parentMode`/`subchunk`), nhật ký recall, segment có `enabled`+`hitCount`, RBAC theo role | `qknow-module-kmc` |
| [`knowledge-graph.md`](knowledge-graph.md) | Đồ thị tri thức: ontology khai trước (`ExtSchema` = kiểu thực thể, `ExtSchemaAttribute`, `ExtSchemaRelation`), trích cấu trúc (map cột DB → thuộc tính/quan hệ ontology) + phi cấu trúc (DeepKE hoặc model), lưu vào Neo4j (`AppGraph`), vòng đời publish | `qknow-module-ext`, `qknow-module-app`, `qknow-neo4j` |
| [`bot-orchestration.md`](bot-orchestration.md) | 3 kiểu bot (`WORK_FLOW`/`CHAT_FLOW`/`AGENT`); canvas node-edge (`START`/`LLM`/`REPLY`/`CONDITION`), engine duyệt BFS template-method với túi biến dùng chung; `ReactAgent` (Spring AI Alibaba Graph); runtime ghi log từng nút theo `step` | `qknow-module-kb` (flow, runtime, agent) |
| [`tools-and-apps.md`](tools-and-apps.md) | Registry công cụ (`KbTool`+`KbToolMethod`+`KbToolCategory`, tags, `paramSchema`, `status`), MCP (`url`/SSE/stdio `command`) + liệt kê tool, **Skills kiểu SKILL.md + references** (progressive disclosure, chống path-traversal), **agent-as-tool** (`workflow_`/`agent_`, chặn vòng A→B→A), model market, `KbBotApikey` = publish bot thành app theo workspace | `qknow-module-kb` (tool/mcp/skills/agent), `qknow-module-ai` |

## Điều Data-Agent hơn hẳn (đối chứng ngược)

qKnow là một **AI agent platform đa dụng** (chatbot/workflow builder + RAG + GraphRAG), không phải nền phân tích
đọc có kiểm soát. Nó **không có** gần như toàn bộ các bất biến runtime của ta: không kiểm quyền *trước khi sinh*
(chỉ có RBAC gán KB cho role + scope theo `workspaceId`), không nhãn tin cậy, không receipt có nguồn, không
point-in-time theo `available_at`, không plan DAG kiểm tĩnh (engine flow chỉ duyệt cạnh, 4 loại nút, các nút
`HTTP`/`CODE`/`KNOWLEDGE` còn bị comment trong `NodeFactory`), không OCC/If-Match, không hợp đồng đầu ra, không cổng
chất lượng gắn vào câu trả lời, không truy vết số→SQL/tài liệu. Agent của ta (graph planner/responder, `agent.md`
§3, §6.2 kiểm tĩnh, §8.1 hợp đồng công cụ, §11 nhãn tin cậy) đã vượt xa về *tính kiểm soát và kiểm chứng*. Ngoài ra
toàn bộ nhánh **đồ thị tri thức Neo4j/GraphRAG** là thứ ta **đã cố ý bỏ** ([D16], PRODUCT.md §5.2). Dùng qKnow làm
**mức tối thiểu không được lùi về**, và lấy một số ý tốt về *agent-builder khai báo* và *kỹ thuật RAG lai*.

## Ứng viên nên lấy (top 5)

1. **Skills progressive disclosure** — Skill = `SKILL.md` + thư mục `references/`, agent chỉ nạp phần tóm tắt rồi
   gọi công cụ `read_skill_reference(skillDir, referencePath)` để đọc sâu khi cần (`ReadSkillReferenceTool`,
   `TargetedSkillRegistry`, `FilteredSkillRegistry`). → gắn vào Kỹ năng của ta (F12, `agent.md` §8.5). Cỡ nhỏ.
2. **Agent-as-tool có chặn vòng** — `AgentCallableBotToolFactory` phơi workflow/sub-agent thành `ToolCallback`
   (`workflow_<id>`, `agent_<id>`), chặn A→B→A bằng cờ `allowAgentCallables=false` ở sub-agent cấp 1, và chỉ cho gọi
   bot *cùng workspace, còn hữu hiệu*. → tham chiếu cho agent-builder (F13) và danh mục công cụ (`agent.md` §8.2);
   lưu ý ta *không làm multi-agent swarm* (§5.2) nên chỉ lấy *mẫu guard*. Cỡ vừa.
3. **Agent config khai báo gom tham chiếu năng lực** — `KbAgentConfigDO` gom `knowledgeIds`/`graphIds`/
   `toolMethodIds`/`skillIds`/`mcpConfigIds`/`callableBotIds` + `prePrompt`/`historyMessageCount`/
   `longTermMemoryEnabled`, scope theo `workspaceId`. → đối chiếu với agent-builder của ta. Cỡ vừa, phần lớn đã có.
4. **RAG lai: over-fetch rồi rerank** — hybrid chạy semantic + full-text song song (`ExecutorService`), khi bật
   rerank thì nâng `topK=200` để lấy rộng rồi mới rerank; hai chế độ hợp nhất `weighted_score`
   (điểm×trọng số, dedupe, cắt top-n) vs `reranking_model`. → tinh chỉnh cho `documents.md` §6.3. Cỡ nhỏ.
5. **Quan sát truy hồi** — mỗi câu hỏi ghi `KmcKnowledgeRecallLog`; mỗi segment có `enabled` (tắt được 1 chunk) +
   `hitCount` (đếm lần trúng). → thêm vào quan sát corpus của ta (`documents.md` §6). Cỡ nhỏ.
