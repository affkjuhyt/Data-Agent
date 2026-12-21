# qKnow — Công cụ, Skills, MCP & app theo workspace (Tools / Skills / MCP / App binding)

**Nguồn:** qKnow (Jiangsu Qiantong Technology), bản sao cục bộ `~/Dev/Projects/qKnow`, đọc ngày 21/12/2026.
Module đọc: `qknow-module-kb` (tool/mcp/skills/agent), `qknow-module-ai` (model market). File chính:
`KbAgentConfigServiceImpl` (lắp năng lực vào `ReactAgent`), `service/agent/tool/AgentCallableBotToolFactory`
(agent-as-tool), `service/agent/tool/ReadSkillReferenceTool` + `SkillReferenceQuery`, `service/agent/
FilteredSkillRegistry` + `TargetedSkillRegistry`; DO `KbAgentConfigDO`, `KbToolDO`/`KbToolMethodDO`/
`KbToolCategoryDO`, `KbMcpConfigDO`/`KbMcpToolDO`, `KbSkillsDO`, `KbBotApikeyDO`, `AiModelDO`/`AiApiKeyDO`.
Skills dựng trên `com.alibaba.cloud.ai.graph.skills` (SkillRegistry/SkillScanner/SkillMetadata).

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Skills kiểu SKILL.md + `references/` (progressive disclosure)** — agent nạp tóm tắt skill, gọi `read_skill_reference(skillDir, referencePath)` để đọc sâu khi cần | **Lấy (ý tưởng)** | Đúng mẫu "Skill" của Anthropic: nạp dần, tiết kiệm context. Gắn thẳng vào Kỹ năng của ta (F12, `agent.md` §8.5 "chuyên gia"). Có **chống path-traversal** (canonical path phải nằm trong `skillsBaseDir`) — mẫu an toàn nên bắt chước. |
| **Agent-as-tool có chặn vòng** (`AgentCallableBotToolFactory`: `workflow_<id>`/`agent_<id>`, cờ `allowAgentCallables`) | **Lấy (ý tưởng, có guard)** | Phơi workflow/sub-agent thành `ToolCallback`, chặn A→B→A bằng cách sub-agent cấp 1 không được đăng ký agent-tool, và chỉ gọi bot *cùng workspace, còn hữu hiệu*. Ta *không làm swarm* (§5.2) nên chỉ lấy **mẫu guard delegation**, không lấy đệ quy tự do. |
| **Hai lớp SkillRegistry: lọc + nạp đúng mục** (`FilteredSkillRegistry` chỉ phơi skill gán cho agent; `TargetedSkillRegistry` chỉ scan thư mục cần) | **Lấy (ý tưởng)** | Tách "skill tồn tại" khỏi "skill agent này được dùng" (allow-list) và tránh quét toàn bộ — mẫu phạm vi hoá năng lực theo agent, trùng tinh thần "phạm vi của lượt eval" (§8.4) và quyền trước sinh. |
| **Agent config khai báo gom tham chiếu năng lực** (`KbAgentConfigDO`: `knowledgeIds`/`graphIds`/`toolMethodIds`/`skillIds`/`mcpConfigIds`/`callableBotIds`) | **Tham chiếu** | Một bản ghi cấu hình = agent; mỗi loại năng lực là danh sách id, scope theo `workspaceId`. Đối chiếu agent-builder của ta (F13); phần lớn ta đã có, lấy *cách gom gọn*. |
| **Registry công cụ có nhóm** (`KbTool` + nhiều `KbToolMethod`, `KbToolCategory`, `tags`, `status`, `paramSchema`, `source`, `type`) | **Tham chiếu** | Công cụ gom theo category + tags + trạng thái, mỗi method có schema tham số riêng — khớp phần Tool Library gom nhóm theo nguồn ta đã làm (`ui.md` §4.5). Lấy *mô hình phân nhóm*, không lấy mã. |
| **MCP đa kiểu truyền tải** (`KbMcpConfigDO`: `type`, `url`+`urlHeader` cho HTTP/SSE, `command` cho stdio; `KbMcpToolDO` liệt kê tool mỗi server) | **Tham chiếu** | Ta đã có bộ chuyển MCP (`agent.md` §8.8); cách họ lưu cấu hình server + liệt kê tool đã khám phá (`toolNum`) là mẫu dữ liệu đáng đối chiếu. |
| **Chèn hướng dẫn prompt theo năng lực** (`enhanceKnowledgeSystemPrompt`/`enhanceCallableBotSystemPrompt`) | **Lấy (ý tưởng)** | Khi agent có KB/sub-agent thì nối đoạn hướng dẫn tương ứng vào system prompt — lắp prompt động theo năng lực đang bật. |
| **Bot publish thành app bằng apikey theo workspace** (`KbBotApikeyDO`: `apiKey`+`botId`+`workspaceId`, endpoint `/kb/apikey` generate) | **Bỏ / Ngoài phạm vi** | Đây là cổng "mở bot ra ngoài qua API key" cho tích hợp bên thứ ba. Ta đi qua Kong + Keycloak + mô hình quyền A2, không dùng apikey tự sinh per-bot. Chỉ ghi nhận ý "agent có danh tính và scope theo không gian làm việc". |
| **Model market tự quản** (`AiModelDO` + `AiApiKeyDO`: đăng ký model/provider + key) | **Bỏ** | Ta dùng LiteLLM + vai trò model (`LLM_ROLE_MODELS`, `deploy/docker/litellm/models.yaml`); đăng ký model trong DB là trùng chức năng, không cần. |

## 1. Kiến trúc mô-đun

Trong `qknow-module-kb`, các năng lực agent dùng được nằm ở:

- **`tool/`** — `KbToolCategory` (cây/nhóm) → `KbTool` (một công cụ, có nhiều method) → `KbToolMethod` (một hàm gọi
  được). Service dựng `ToolCallbackProvider` từ `toolMethodIds`.
- **`mcp/`** — `KbMcpConfig` (một MCP server) + `KbMcpTool` (tool khám phá được của server). Service dựng
  `getMcpAsyncCallbackProvider(mcpConfigIds, workspaceId)`.
- **`skills/`** — `KbSkills` (metadata: `name`/`description`/`prompt`/`filePath`/`status`) + lớp registry trên
  `com.alibaba.cloud.ai.graph.skills` (`TargetedSkillRegistry`, `FilteredSkillRegistry`, `ReadSkillReferenceTool`).
- **`agent/`** — `KbAgentConfig` (bản ghi cấu hình agent) + `AgentCallableBotToolFactory` (agent/workflow thành
  tool) + lắp `ReactAgent`.

`qknow-module-ai` — `AiModel`/`AiApiKey` (model market), cấp `EmbeddingModel`/`ChatModel`/rerank cho các module khác.

## 2. Mô hình dữ liệu (DO chính)

**`KbAgentConfigDO`** — trái tim agent-builder: `botId`, `workspaceId`, `modelConfig` (JSON chọn model), `prePrompt`
(system prompt, có placeholder), `historyMessageCount`, `longTermMemoryEnabled`, `showThinkingProcess`,
`parameters`, và **các bó tham chiếu năng lực** (chuỗi id ngăn cách phẩy): `knowledgeIds` (KB), `graphIds` (đồ thị
tri thức), `toolMethodIds` (công cụ), `skillIds` (skills), `mcpConfigIds` (MCP servers), `callableBotIds`
(workflow/sub-agent gọi được).

**`KbToolDO`** — `workspaceId`, `name`, `description`, `tags`, `type`, `source`, `categoryId`, `content` (mã/thân
công cụ), `paramSchema` (JSON schema tham số), `status`, `methodNum`. **`KbToolMethodDO`** — `toolId`, `code`,
`name`, `description` (một hàm trong công cụ). **`KbToolCategoryDO`** — cây phân nhóm công cụ.

**`KbMcpConfigDO`** — `name`, `type` (kiểu truyền tải), `url`+`urlHeader` (HTTP/SSE) hoặc `command` (stdio),
`toolNum`, `status`. **`KbMcpToolDO`** — `mcpId`, `name`, `description` (tool khám phá được của server).

**`KbSkillsDO`** — `workspaceId`, `name`, `description`, `prompt`, `filePath` (thư mục skill trên đĩa, chứa
`SKILL.md` + `references/`), `status`.

**`KbBotApikeyDO`** — `apiKey`, `botId`, `workspaceId` (một key = một bot phơi ra ngoài).

**`AiModelDO`/`AiApiKeyDO`** — đăng ký model (tên/provider) + api key.

## 3. Luồng/logic chính

### 3.1 Lắp năng lực vào `ReactAgent` (`KbAgentConfigServiceImpl`)

Khi chạy agent, service gom danh sách `ToolCallback`:

1. **KB tools**: mỗi `knowledgeId` → `FunctionToolCallback.builder("knowledgeBase"+id, query→search(id,query))`
   (mỗi KB thành một công cụ truy hồi).
2. **Callable-bot tools**: `AgentCallableBotToolFactory.createToolCallbacks(callableBotIds, workspaceId, ownerBotId,
   allowAgentCallables)` → `workflow_<id>` (chạy flow) hoặc `agent_<id>` (hỏi sub-agent, tham số `question`,
   giới hạn 16000 ký tự).
3. **MCP**: `mcpConfigService.getMcpAsyncCallbackProvider(mcpConfigIds, workspaceId)`.
4. **Custom tool**: `kbToolService.getToolCallbackProvider(toolMethodIds, ...)`.
5. **Skills**: với `skillIds` → `TargetedSkillRegistry(targetSkillPaths)` (chỉ nạp thư mục skill cần) + thêm công
   cụ `ReadSkillReferenceTool.buildToolCallback(skillsDir)` để đọc file trong `references/`.
6. **System prompt**: `prePrompt` thay placeholder → `enhanceSystemPrompt` (thinking) → `enhanceKnowledgeSystemPrompt`
   (nếu có KB) → `enhanceCallableBotSystemPrompt` (nếu có sub-agent/workflow).
7. `ReactAgent.builder().systemPrompt(...).toolCallbackProviders(new StaticToolCallbackProvider(tools))...build()`.

### 3.2 Agent-as-tool chặn vòng (`AgentCallableBotToolFactory`)

- `parseIds(callableBotIds)` → nạp bot cùng workspace; mỗi id:
  - Nếu `allowAgentCallables == false` và bot là `AGENT` → **bỏ qua** (sub-agent cấp 1 không được gọi agent khác →
    cắt chuỗi A→B→A).
  - `validateCommon` (bot tồn tại, cùng `workspaceId`, hữu hiệu, không tự gọi chính mình `ownerBotId`).
  - `WORK_FLOW` → `createWorkflowTool` (lấy start node, build `paramSchema` từ input của start node, hàm chạy
    `executeWorkflow`). `AGENT` → `createAgentTool` (kiểm `KbAgentConfig` hợp lệ, hàm nhận `question`).

### 3.3 Skills progressive disclosure (`ReadSkillReferenceTool`, `TargetedSkillRegistry`)

- `TargetedSkillRegistry.loadSkillsToRegistry()` dùng `SkillScanner.loadSkill(path, "project")` chỉ cho các thư mục
  được chỉ định (tránh quét toàn bộ); `getSkillLoadInstructions()` sinh hướng dẫn cho LLM biết mỗi skill ở thư mục
  nào và cách gọi `read_skill_reference`.
- `FilteredSkillRegistry` bọc một registry gốc + `allowedSkillNames`: `get/listAll/contains/readSkillContent` đều
  chặn skill không nằm trong allow-list của agent.
- `ReadSkillReferenceTool.apply(query)`: ghép `skillsBaseDir + skillDir + referencePath`, **làm sạch `..`/`/`/`\`**,
  rồi kiểm `canonicalFile.startsWith(canonicalBase)` (chống path-traversal) trước khi đọc file UTF-8.

## 4. Ánh xạ sang Data-Agent

- **Skills progressive disclosure** → gắn vào Kỹ năng của ta (F12, `agent.md` §8.5). Hiện ta có eval-gated skills;
  mẫu "SKILL.md tóm tắt + `references/` nạp theo yêu cầu qua một công cụ đọc có guard" giúp skill phức tạp không
  phình context. **Bắt buộc giữ guard path-traversal** nếu triển khai đọc file theo tên.
- **Agent-as-tool có guard** → đối chiếu agent-builder (F13) và danh mục công cụ (`agent.md` §8.2). Lưu ý ranh
  giới: §5.2 nói *không multi-agent swarm*; nên nếu lấy thì chỉ là *delegation có kiểm soát* (scope workspace +
  chặn vòng + giới hạn độ sâu), không phải đàn agent tự sinh.
- **Allow-list năng lực theo agent** (`FilteredSkillRegistry`, scope `workspaceId`) → trùng tinh thần "quyền trước
  sinh" (bất biến 13) và "phạm vi của lượt eval" (§8.4): agent chỉ thấy đúng năng lực được cấp.
- **Registry công cụ có nhóm** (`KbTool`/`KbToolMethod`/`category`/`tags`/`status`/`paramSchema`) → khớp Tool
  Library gom nhóm theo nguồn ta đã làm (`ui.md` §4.5); lấy *mô hình phân nhóm + schema per-method*, không lấy mã.
- **MCP config** → đối chiếu bộ chuyển MCP của ta (§8.8): cách lưu `type`/`url`/`command` + liệt kê tool khám phá.
- **Model market / bot apikey** → bỏ: ta dùng LiteLLM + Kong/Keycloak + A2, không trùng.

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **Công cụ `content` = mã chạy động** (`KbToolDO.content`, `KbCodeNativeDO.code`/`className`): phơi bề mặt thực thi
  mã — ta chạy mã trong `python_sandbox` có kiểm soát, không nạp mã công cụ tự do vào tiến trình chính.
- **Agent-as-tool chỉ chặn vòng *một mức*** (cấm A→B→A); chuỗi dài hơn hoặc ngân sách/độ sâu không thấy kiểm — ta
  có ngân sách lượt (§7.4) và cần guard độ sâu rõ ràng nếu lấy mẫu này.
- **apikey tự sinh per-bot** không qua IdP: rủi ro quản trị key; ta không dùng.
- **Không nhãn tin cậy/receipt trên đầu ra tool/agent**: tool trả text trần. Giữ nhãn + receipt của ta.
- **Skill guard tốt nhưng mỏng**: chỉ chặn path-traversal; không giới hạn kích thước/đọc file nhị phân. Nếu lấy,
  thêm giới hạn kích thước + loại file.

## Kết luận

Đây là phần **giá trị nhất của qKnow cho Data-Agent**: một agent-builder khai báo (`KbAgentConfig` gom
KB/graph/tool/skill/MCP/sub-agent theo `workspaceId`) với ba mẫu đáng lấy — **Skills kiểu SKILL.md + references
nạp dần (có guard path-traversal)**, **agent-as-tool chặn vòng và scope workspace**, và **allow-list năng lực theo
agent** (`FilteredSkillRegistry`). Registry công cụ có nhóm + MCP đa kiểu truyền tải khớp spec đang mở của ta. Phần
model market, bot apikey là trùng/ngoài phạm vi. Lấy *ý tưởng thiết kế*; giữ các lớp kiểm soát của ta (sandbox mã,
ngân sách, nhãn/receipt, quyền trước sinh). Không đưa mã/thương hiệu qKnow vào sản phẩm (giấy phép).
