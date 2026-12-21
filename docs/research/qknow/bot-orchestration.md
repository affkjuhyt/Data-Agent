# qKnow — Điều phối bot & agent (Bot / Agent Orchestration)

**Nguồn:** qKnow (Jiangsu Qiantong Technology), bản sao cục bộ `~/Dev/Projects/qKnow`, đọc ngày 21/12/2026.
Module đọc: `qknow-module-kb` (`qknow-module-kb-biz`). File chính: engine flow `KbFlowServiceImpl`,
`service/flow/factory/NodeFactory`, các BO `BaseNodeBO`/`StartNodeBO`/`LLMNodeBO`/`ReplyNodeBO`/`RuntimeContextBO`/
`NodeRunResultBO`/`KbFlowBO`; runtime `KbRuntimeServiceImpl`/`KbRuntimeNodeServiceImpl`; agent
`KbAgentConfigServiceImpl` (dựng `ReactAgent` của Spring AI Alibaba Graph); DO `KbBotDO`, `KbFlowNodeDO`,
`KbFlowEdgeDO`, `KbRuntimeDO`, `KbRuntimeNodeDO`, `KbAgentConfigDO`; enum `BotTypeEnums`, `FlowNodeTypeEnums`,
`BotExecuteModeEnum`, `RuntimeStatusEnums`.

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Ba kiểu bot một khung** (`BotTypeEnums`: `WORK_FLOW`/`CHAT_FLOW`/`AGENT`) | **Tham chiếu** | Tách "workflow tất định do người vẽ" khỏi "agent tự quyết" là phân biệt sạch. Ta nghiêng hẳn về agent (`agent.md` §1.1 "agent quyết, mã giữ chốt"), nhưng SOP/kế hoạch lưu lại (F4) gần với workflow. |
| **Canvas node-edge + engine duyệt** (`KbFlowNodeDO`/`KbFlowEdgeDO`, `KbFlowServiceImpl.executeFlow`) | **Tham chiếu** | Mẫu "định nghĩa đồ thị trong DB (nút + cạnh có `uuid`) → engine duyệt" rõ ràng; đối chiếu với DAG kế hoạch của ta (`agent.md` §3 "đồ thị của một lượt", §6.1 "hình của kế hoạch"). |
| **Template-method cho nút** (`BaseNodeBO.execute`: `prepareInput` → `executeLogic` → `processOutput` → `findNextNodes`) | **Lấy (ý tưởng)** | Khung nút sạch: input mapping từ túi biến → chạy → output merge → tìm cạnh kế. Trùng tinh thần "module theo nút" của ta (`agent.md` §3.2). |
| **Túi biến dùng chung** (`RuntimeContextBO.variables` = `JSONObject`, mọi nút đọc/ghi) | **Bỏ / Tham chiếu** | Đơn giản nhưng **không kiểu, không hợp đồng** — ngược với hợp đồng công cụ của ta (`agent.md` §8.1) và hợp đồng đầu ra (bất biến 16). Chỉ xem như *phản ví dụ*: state phải có hợp đồng. |
| **Engine BFS chống vòng bằng `executedNodes`** (nút đã chạy thì bỏ qua) | **Bỏ** | "Bỏ qua nút đã chạy" chặn vòng nhưng cũng **cấm hợp lưu/lặp hợp lệ** và không kiểm DAG tĩnh. Ta kiểm tĩnh plan DAG *trước khi chạy* (bất biến 17, §6.2) — mạnh hơn hẳn. |
| **Runtime log từng nút theo `step`** (`KbRuntimeNodeDO`: `step`, `input`, `output`, `status`) | **Lấy (ý tưởng)** | Lưu từng bước (vào/ra/trạng thái/thứ tự) để xem lại và chạy lại — trùng ý "xem DAG, sửa, chạy lại" (F4) và báo cáo có số neo của ta. |
| **`ReactAgent` dựng từ config khai báo** (`KbAgentConfigServiceImpl`: model + systemPrompt + tools + skills + mcp + history) | **Tham chiếu** | Cách lắp agent từ một bản ghi cấu hình (xem `tools-and-apps.md`) là mẫu agent-builder tốt để đối chiếu (F13). |
| **Chèn chỉ dẫn vào system prompt theo năng lực** (`enhanceKnowledgeSystemPrompt`, `enhanceCallableBotSystemPrompt`, `enhanceSystemPrompt` cho "thinking") | **Lấy (ý tưởng)** | Khi bật KB/sub-agent/thinking thì *tự nối đoạn hướng dẫn tương ứng* vào prompt — mẫu lắp prompt theo khả năng, gọn. Đối chiếu `agent.md` §5.1 "prompt hệ thống". |
| **4 loại nút, `HTTP`/`CODE`/`KNOWLEDGE` còn comment** trong `NodeFactory` | **Bỏ** | Engine flow còn sơ khai (chỉ `START`/`LLM`/`REPLY`/`CONDITION`); không có gì để lấy về mặt hoàn thiện. |

## 1. Kiến trúc mô-đun

`qknow-module-kb` chứa nhiều năng lực: **flow** (workflow/chatflow), **runtime** (lần chạy), **agent** (ReactAgent),
cùng tool/mcp/skills/bot (xem `tools-and-apps.md`). Phần điều phối:

- **`bot/`** — `KbBot` (một bot: `workspaceId`, `type`, `name`, `builtinFlag`), `KbBotApikey`.
- **`flow/`** — `KbFlowNode` (nút: `uuid`, `type`, `config`, `input`, `output`, `style`) + `KbFlowEdge`
  (`sourceNodeUuid`→`targetNodeUuid`). `KbFlowServiceImpl` là engine chạy đồ thị.
- **`runtime/`** — `KbRuntime` (một lần chạy, có `output`, trạng thái) + `KbRuntimeNode` (một nút trong lần chạy,
  có `step`/`input`/`output`/`status`).
- **`agent/`** — `KbAgentConfig` + lắp `ReactAgent`.

## 2. Mô hình dữ liệu (DO chính)

**`KbBotDO`** — `workspaceId`, `name`, `type` (`BotTypeEnums`), `description`, `builtinFlag`, `validFlag`.

**`KbFlowNodeDO`** — `botId`, `uuid` (khoá ổn định trên canvas), `name`, `type` (`FlowNodeTypeEnums`:
`START=1`/`LLM=2`/`REPLY=3`/`CONDITION=4`), `config` (JSON cấu hình nút, vd model/prompt của nút LLM), `style`
(vị trí trên canvas), `input`/`output` (JSON định nghĩa biến vào/ra để mapping).

**`KbFlowEdgeDO`** — `sourceNodeUuid` → `targetNodeUuid` (cạnh có hướng).

**`KbRuntimeDO`** — một lần chạy: `botId`, `input`, `output`, trạng thái (`RuntimeStatusEnums`:
`RUNNING=0`/`SUCCESS=1`/`ERROR=2`). **`KbRuntimeNodeDO`** — `runtimeId`, `nodeUuid`, `step`, `input`, `output`,
`status` (nhật ký từng nút theo thứ tự thực thi).

**`KbAgentConfigDO`** — xem chi tiết ở `tools-and-apps.md` §2 (model + prompt + các bó tham chiếu năng lực).

## 3. Luồng/logic chính

### 3.1 Engine chạy flow (`KbFlowServiceImpl.executeFlow(flowBO, runtimeContext)`)

1. `validateWorkflow` + `findStartNode`; đổ node list thành `Map<uuid, node>` vào context.
2. BFS bằng `Queue<String> nodeQueue` + `Set<String> executedNodes`; `offer` nút START; `step=1`.
3. Vòng lặp: `poll` uuid; nếu đã có trong `executedNodes` thì bỏ qua (**chống vòng**); lấy định nghĩa nút;
   `nodeFactory.createNode(def, edges)` tạo instance BO; `node.execute(context)`; đánh `executedNodes`, gán `step++`;
   `runtimeService.saveRuntimeNode(result, context)` ghi nhật ký nút.
4. Nếu `status==ERROR` → `saveRunError` và dừng. Ngược lại đẩy các `nextNodeIds` (lọc tồn tại) vào queue.
5. Hỗ trợ 4 chế độ: `testExecuteFlow`/`testExecuteChatFlow` (STREAM, không lưu), `executeFlow` (BLOCK, lưu),
   `executeFlowStream`/`executeChatFlow` (STREAM, lưu; gom output qua `Flux` rồi `saveRunSuccess`).
   `chatFlow` có thêm `messageList` (lịch sử hội thoại). Stream dùng Reactor `Flux<CommonResult<String>>`.

### 3.2 Template-method cho nút (`BaseNodeBO.execute`)

- `prepareInput(context)`: đọc định nghĩa `input` của nút (JSON mảng `{name}`), lấy giá trị tương ứng từ
  `context.variables` → map vào.
- `executeLogic(input, context)`: do nút con cài (vd `LLMNodeBO` gọi model the`AiModelApiService`).
- `processOutput(resultData, context)`: `context.variables.putAll(resultData)` (merge kết quả vào túi biến chung).
- `findNextNodes(result, context)`: nếu `result.nextNodeIds` đã có (nút `CONDITION`) thì dùng; ngược lại lấy mọi
  cạnh có `sourceNodeUuid == nút hiện tại`. Mỗi nút trả `NodeRunResultBO` (status + output + duration + step).

### 3.3 Lắp agent (`KbAgentConfigServiceImpl`, `ReactAgent`)

Khi bot là `AGENT`, agent được dựng động: lấy `modelConfig` → model; `systemPrompt = prePrompt` (thay placeholder)
rồi nối các đoạn `enhance*` (thinking/knowledge/callable-bot); gom `tools` = công cụ KB (`knowledgeBase<id>`) +
công cụ sub-agent/workflow (`AgentCallableBotToolFactory`) + MCP provider + tool provider + skills
(`TargetedSkillRegistry` + `read_skill_reference`); nạp lịch sử theo `historyMessageCount`; `ReactAgent.builder()
.systemPrompt(...).toolCallbackProviders(...)...build()`. Chi tiết năng lực ở `tools-and-apps.md`.

## 4. Ánh xạ sang Data-Agent

- **Workflow (do người vẽ) vs Agent (tự quyết)**: ta chọn "agent quyết, mã giữ chốt" (`agent.md` §1.1) làm mặc
  định, không có canvas workflow cho người dùng cuối. Nhưng **SOP/kế hoạch lưu lại và chạy lại** (F4,
  `PATCH /v1/questions/{id}/plan`) là chỗ gần với workflow nhất — có thể mượn *ý UI canvas node-edge* để hiện và
  sửa DAG kế hoạch, không mượn engine.
- **Engine duyệt vs plan DAG kiểm tĩnh**: engine của qKnow duyệt cạnh lúc chạy, chống vòng bằng "bỏ qua nút đã
  chạy" — ta **kiểm tĩnh DAG trước khi chạy** (bất biến 17, §6.2 "kiểm tĩnh trước khi chạy") nên chặt hơn. Giữ
  nguyên hướng của ta; chỉ lấy mẫu *lưu nút + cạnh có `uuid` ổn định* cho việc sửa kế hoạch.
- **Runtime node log theo `step`**: trùng nhu cầu "xem DAG, chạy lại từng bước, báo cáo có số neo" của ta; mẫu
  `KbRuntimeNodeDO (step,input,output,status)` là cấu trúc lưu vết gọn để đối chiếu với lưu vết bước agent của ta.
- **Chèn chỉ dẫn prompt theo năng lực** (`enhance*SystemPrompt`): đối chiếu `agent.md` §5.1 — khi agent có công
  cụ/corpus nào thì nối hướng dẫn tương ứng; mẫu lắp prompt động đáng tham chiếu.
- **Túi biến `JSONObject` không kiểu**: phản ví dụ — state giữa các bước của ta phải có hợp đồng (§8.1, bất biến 16).

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **Không kiểm DAG tĩnh**: engine chỉ chặn vòng runtime, không kiểm chu trình/nhánh cụt/kiểu dữ liệu trước khi
  chạy — dễ chạy nửa chừng mới hỏng. Ta không lùi về đây.
- **State không kiểu, không hợp đồng** (`variables` là `JSONObject` tự do): khó kiểm, khó truy vết. Hợp đồng đầu
  ra của ta (bất biến 16) là để tránh.
- **Engine còn sơ khai**: chỉ 4 loại nút, `HTTP`/`CODE`/`KNOWLEDGE` còn comment trong `NodeFactory`; khả năng điều
  phối thực tế mỏng.
- **Nuốt lỗi + bọc lỗi chung** (`onErrorResume` trả "大模型调用异常" cho mọi throwable): mất phân loại lỗi. Ta có
  "lớp lỗi của lượt chạy agent" (`agent.md` §7.5) rõ ràng hơn.
- **Không quyền trước sinh / nhãn tin cậy / receipt** ở lớp điều phối: bot chạy xong trả text trần. Ta gắn nhãn +
  receipt + kiểm quyền — không bỏ.

## Kết luận

Lớp điều phối của qKnow cho thấy một **workflow/agent builder gọn trên Spring AI Alibaba Graph**: ba kiểu bot,
canvas node-edge lưu trong DB, engine duyệt BFS template-method với túi biến chung, runtime log từng nút, và agent
`ReactAgent` lắp từ cấu hình khai báo. Giá trị tham chiếu nằm ở *mẫu lưu nút/cạnh có uuid để sửa & chạy lại*,
*log bước*, và *lắp prompt theo năng lực*. Nhưng engine còn sơ khai và thiếu mọi lớp kiểm chứng của ta (DAG kiểm
tĩnh, hợp đồng, quyền trước sinh, nhãn/receipt, phân lớp lỗi) — ta đã đi trước hẳn ở mặt điều phối có kiểm soát.
Không đưa mã/thương hiệu qKnow vào sản phẩm (giấy phép).
