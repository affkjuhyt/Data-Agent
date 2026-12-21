# Audit khoảng trống + spec hoàn thiện: Agent chat, MCP, Skill, Tool, Agent Builder

Trạng thái: chờ duyệt

Ngày: 20/12/2026. Nền: main 163927506. Tham chiếu: **ClickHouse Agent** (nền LibreChat) — ảnh chụp
do chủ sản phẩm cung cấp 20/12: Agent chat, Prompts, Schedules, Skills, Tool Library, Add MCP Server,
Create New Agent.

Bản này **audit** 5 mảng chủ sản phẩm nêu so với bản tham chiếu, rồi đề ra **thứ tự hoàn thiện** và các
**quyết định** cần chốt. Nó không tự quyết các ngã rẽ chiến lược (§8) và không sửa mã trước khi được duyệt
(README §2 mục 5). Spec triển khai từng mảng viết sau khi chủ sản phẩm nhận xét bản này.

**Tiến độ 21/12/2026:** mục #2 (Agent Builder lộ công cụ/kỹ năng/loại) và #4 (Tool Library gom nhóm theo nguồn)
đã làm xong và gộp vào [ui.md](../design/ui.md) §4.5 (spec triển khai đã xoá, lịch sử ở git). Còn lại: #1 Agent
chat, #3 MCP (Part A ở [wire-into-agent](2026-12-19-wire-into-agent.md)) + Skill chín-hoá, #5 kho tài liệu tạm
(chờ D3), #6 màn Schedules.

## 1. Khung đánh giá

ClickHouse Agent là **nền tảng agent tổng quát**: người dùng tự dựng agent, cắm MCP/skill/tool tuỳ ý, tìm
web, chạy mã, lên lịch. Data-Agent là **agent dữ liệu có quản trị**: quyền trước sinh (bất biến 13), nhãn
tin cậy trên mọi câu trả lời (14), biên nhận có nguồn (15), point-in-time, hợp đồng đầu ra trước thực thi
(16), plan DAG kiểm tĩnh (17). Vì thế không lấy nguyên mọi tính năng của họ: mỗi khoảng trống xếp một trong
ba nhóm.

- **Đóng** — thiếu thật, hợp mô hình của ta, nên làm. Phần lớn là *lộ ra field đã lưu*, không phải hệ con mới.
- **Cân nhắc** — lấy *ý tưởng* nhưng phải sửa cho hợp quản trị; cần chủ sản phẩm quyết (§8).
- **Bỏ** — nghịch mô hình có quản trị; giữ làm đối chứng về mức không được lùi.

Theo quy tắc 13/12 ("wire everything into agent") và 16/12 ("bớt một nửa mã"): hoàn thiện ưu tiên **lộ dữ
liệu đã có** và **nối phần đã viết** hơn là dựng hệ con mới.

## 2. Ma trận bao phủ

Trạng thái đo trên main 163927506. "Spec đang chạy" = đã có spec ở `docs/specs/`, không làm lại ở bản này.

| Tính năng tham chiếu | Trạng thái của ta | Chỗ |
| --- | --- | --- |
| **Agent chat** |  |  |
| Khung chat, luồng, lịch sử (ghim/đổi tên/xoá/khôi phục), hàng đợi, huỷ | **Đã có, mạnh** | `features/ask/`, `qa` module; [ui.md §5](../design/ui.md) |
| `@` chỉ số/chiều, `/` lệnh, Nhanh/Kỹ | **Đã có** | `chat/ChatComposer.tsx`, `chatCommands.ts` |
| Menu "+" (độ sâu, dạng trả lời, chỉ số, cách đọc) | **Xong** | `composer-plus` (đã gộp vào `design/ui.md` §5) |
| Chọn agent trong chat + câu gợi ý của agent | **Xong** | `ui-29` (đã gộp vào `design/agent.md` §19, `design/ui.md` §5) |
| Đính kèm tệp / "From Local Computer" | **Khoảng trống (§5)** | composer-plus §2 đẩy ra ngoài: cần kho tài liệu tạm |
| Chọn tool/skill/server trong ô hỏi | **Bỏ** (của người dựng agent, không phải người hỏi) | — |
| Micro/giọng nói, đổi model trong chat | **Cân nhắc, thấp** | — |
| **Agent Builder** |  |  |
| Mục tiêu, autonomy, checkpoint, giới hạn, ngân sách | **Đã có, mạnh hơn tham chiếu** | `agent-builder-v3/AgentConfigPage.tsx` |
| Câu hỏi gợi ý của agent | **Đã có** | `SuggestedQuestions.tsx` |
| Dựng agent từ mô tả (LLM đề xuất) | **Đã có, mạnh hơn** | `CreateAgentPage.tsx` |
| Chọn **model** trong builder | **Khoảng trống** (lưu ở `model_by_task`, không lộ UI) | `agent_config.model_by_task` |
| Chọn **category** | **Khoảng trống** (`kind` do draft/template đặt) | `agent_def.kind` |
| **Tools** +Add từ thư viện | **Khoảng trống** (`tool_def` có trong DB, UI chỉ đọc) | `agent_tool`, `tool_def` |
| **Skills** Off/All/Selected | **Khoảng trống** (lưu `skill_ids`, UI chỉ đếm) | `agent_config.skill_ids` |
| **File context** | **Khoảng trống** (không cột, không UI) | — |
| Support contact (tên+email) | **Cân nhắc, thấp** (không cột) | — |
| **Skill** |  |  |
| CRUD + thư viện, versions, chia sẻ, gợi ý từ phiên | **Đã có, mạnh** | `features/skills/`, `skill/routes.py` |
| *Khái niệm* skill | **Khác hẳn**: quy trình phân tích (JSONB steps), không phải gói chỉ dẫn SKILL.md | `models/skill.py` |
| "When to use" / "MUST USE when…" | **Khoảng trống** (chỉ `description` tự do) | `skill.description` |
| Chế độ gọi Auto/Manual/Both | **Khoảng trống** | — |
| Category sửa được | **Khoảng trống** (enum cố định) | `skill.py` enum |
| Hợp đồng soạn skill (`SkillDefinition`, `/definition`) | **Còn stub (PROPOSAL)** | `skillAuthoring.ts` |
| Runtime chạy đủ loại bước | **Gần đủ**: `decompose`/`anomaly`/`external_factors` + `python` nối sau; chỉ fail khi bước đầu là `python` thô | `worker_agent/skill_runs.py:182-224` |
| **Tool** |  |  |
| Danh mục native: query/explore SQL, catalog, explain, insights, meaning, documents, forecast | **Đã có, phong phú** | `agentic/tools/`, [agent.md §8.2](../design/agent.md) |
| Run Code | **Đã có** = `analyze` (pandas, cổng sandbox) | `tools/analyze.py` |
| Subagents / Handoffs | **Đã có** = chuyên gia | `tools/specialists.py` (§8.5) |
| Ask User | **Đã có** | `tools/__init__.py` |
| Web Search | **Bỏ/cân nhắc** (nghịch mô hình có nguồn) | — |
| Artifacts | **Cân nhắc** (hiện là việc của tile/frontend) | — |
| Tool Library có nhóm (All/Native/MCP/Actions) | **Khoảng trống** (danh sách phẳng, chỉ đọc) | `skills/SkillsToolsPage.tsx` |
| **MCP** |  |  |
| Data-Agent **là** MCP server (chiều vào) | **Đã có, chạy thật** | `integration/mcp.py`, UC-12-02/P12 |
| Agent **gọi** MCP ngoài (chiều ra): đăng ký + màn + nối vào agent | **Spec đang chạy** | [`wire-into-agent`](2026-12-19-wire-into-agent.md) Part A (đang làm) |
| Transport SSE, Method OAuth/OBO/API-Key, "I trust" | **Bỏ ở R1** (ta: Streamable-HTTP + Bearer, admin đăng ký, chỉ tool đọc) | wire-into-agent §Decisions |
| **Kề: Prompts / Schedules** |  |  |
| Thư viện Prompt (lệnh `/` + biến mẫu) | **Khoảng trống** (Prompt Studio là thử *mục tiêu*, không phải thư viện prompt) | `agents/PromptStudioPage.tsx` |
| Màn Schedules (preset/giờ/múi giờ/prompt/đích) | **Một phần**: trigger cron thô trong cấu hình agent, chưa có màn riêng | `agent` triggers, `libs/cron` |
| Agent hub (duyệt/tìm/loại) | **Đã có** (thiếu chip loại, thiếu "My agents") | `agents/AgentHubPage.tsx` |
| Runs list + trace/detail | **Đã có, mạnh** | `agents/RunsPage.tsx`, `RunTrace.tsx` |
| Template / copy agent | **Đã có** | §18 agent.md |

**Đọc nhanh:** phần lõi (chat, runs, versions, template, chuyên gia, danh mục tool, MCP chiều vào) đã mạnh.
Khoảng trống thật tụ ở **Agent Builder** (lộ field đã lưu) và **Skill** (chế độ gọi + "when to use" + làm
chín hợp đồng soạn). Chat và MCP chiều ra đã có spec đang chạy. Prompts library và màn Schedules là tính
năng net-new cần chủ sản phẩm quyết có làm không.

## 3. Mảng còn khoảng trống — chi tiết và phạm vi đề xuất

Chỉ mô tả phần **chưa có spec**. Phần "spec đang chạy" ở §2 không nhắc lại.

### 3.1 Agent Builder — lộ cái đã lưu (ưu tiên cao)

Backend đã lưu gần đủ; thiếu chủ yếu là UI gắn/sửa. Phần lớn là *thêm form, không thêm cột*.

- **Tools +Add từ thư viện.** `tool_def` là danh mục tool; `agent_tool` là tool đã gắn cho agent kèm
  `permission_level`, `requires_checkpoint`, `allowed_targets`. UI builder hiện chỉ *đọc* danh sách. Đề
  xuất: một `ToolLibraryDialog` (mẫu modal của tham chiếu) liệt kê `tool_def` theo nhóm, gắn/bỏ, đặt mức
  quyền và checkpoint. **Đóng.**
- **Skills Off/All/Selected.** `skill_ids` đã lưu; UI chỉ đếm. Đề xuất đúng mẫu tham chiếu: Off (không
  skill) / All (mọi skill trong phạm vi) / Selected (chọn danh sách), ghi vào `skill_ids`. **Đóng.**
- **Category.** Lộ `agent_def.kind` thành ô chọn trong builder (hôm nay do draft/template đặt ngầm). **Đóng.**
- **Model.** `agent_config.model_by_task` đã lưu nhưng builder không lộ. Có cho đổi model theo agent không
  là quyết định quản trị (§8 D2) — mặc định hôm nay là model theo vai (governance). **Cân nhắc.**
- **File context.** Không cột, không UI — phụ thuộc kho tài liệu tạm ở §5. **Cân nhắc, phụ thuộc §5.**
- **Support contact.** Không cột. Giá trị thấp cho sản phẩm nội bộ. **Bỏ/hoãn.**

### 3.2 Skill — chín hoá cái đã có, không bê "gói chỉ dẫn"

Skill của ta là **quy trình phân tích có quản trị** (steps chạy qua Query engine, có version/duyệt/eval),
khác bản chất "gói chỉ dẫn SKILL.md" (frontmatter + body + references/rules) của ClickHouse/Claude. Không
nên bê nguyên mô hình gói chỉ dẫn: một đoạn chỉ dẫn tự do có thể lấn các chốt (nghịch bất biến 1). Thay vào
đó lấy *ý tưởng* và chín hoá cái đang có:

- **"When to use".** Thêm field (ví dụ `skill_version.when_to_use`) để planner biết khi nào dùng skill nào;
  đây đúng là thứ `deep_skill.py` đã hard-code (`whenToUse`), nay thành dữ liệu. **Đóng.**
- **Chế độ gọi Auto/Manual/Both.** Hôm nay skill chỉ gọi tường minh theo `caller_kind`. Thêm cờ cho phép
  planner tự chọn skill (Auto) khi câu hỏi khớp `when_to_use`, hay chỉ chạy khi người/agent gọi (Manual).
  Nối vào planner cùng kiểu §8.5 (thẻ chuyên gia). **Đóng** (cần quyết ranh giới, §8 D1).
- **Category sửa được.** Chuyển enum cố định sang danh mục sửa được, hoặc thêm `custom` có nhãn tự do. **Đóng, nhỏ.**
- **Làm chín hợp đồng soạn.** `SkillDefinition` và `GET /skills/{id}/definition` còn là PROPOSAL, frontend
  rơi về version thô; `change_text`/`status_text`/`pending_version_id` cũng PROPOSAL. Đóng các field này
  (thêm vào api) để trang soạn skill hết chạy giả. **Đóng.**
- **Runtime.** Thực tế đã chạy `decompose`/`anomaly`/`external_factors` + bước `python` nối sau trong sandbox
  của `analyze`; chỉ fail khi bước *đầu* là `python` thô (`skill_runs.py:182-224`). Không cần mở rộng ở R1. **Giữ.**

### 3.3 Tool — gom nhóm, không mở cổng ra ngoài

- **Tool Library có nhóm.** `SkillsToolsPage` đang là danh sách phẳng. Gom thành nhóm Native / MCP (chiều
  ra, từ wire-into-agent) / (Actions nếu có) để builder §3.1 dùng lại. **Đóng, nhỏ.**
- **Web Search.** Nghịch mô hình "số có nguồn, có nhãn tin cậy". Nếu làm, phải theo đúng khuôn MCP chiều ra:
  kết quả là *dữ liệu không tin cậy*, nhãn tốt nhất "từ nguồn ngoài", không bao giờ `certified`. **Cân nhắc/Bỏ R1** (§8 D4).
- **Artifacts.** Vẽ biểu đồ hôm nay là việc của tile/frontend, không phải tool agent gọi. Giữ vậy trừ khi
  có nhu cầu agent tự dựng artifact tương tác. **Bỏ/hoãn.**

### 3.4 Prompts & Schedules (kề 5 mảng, net-new)

- **Thư viện Prompt** (lệnh `/` đặt tên + biến mẫu, như ảnh "New prompt"): hoàn toàn chưa có. `/` của ta
  là lệnh cố định trong code, không phải prompt người dùng lưu. Đây là tính năng nền-tảng-tổng-quát; nhu
  cầu trong sản phẩm dữ liệu chưa rõ. **Cân nhắc/hoãn** (§8 D5).
- **Màn Schedules** (preset Hourly/Daily/Weekdays/Weekly/Custom, giờ, múi giờ, chọn agent + prompt, đích
  kết quả): backend đã có (`agent` triggers + `libs/cron` + Temporal Schedule); thiếu màn thân thiện. Đây
  là **UI mỏng trên backend sẵn có**, rủi ro thấp. **Đóng, vừa** (§8 D6).

## 4. Bất biến phải giữ khi hoàn thiện

- Quyền trước sinh (13): tool/skill/MCP chỉ hiện và chạy trong phạm vi được cấp; skill Auto không mở rộng phạm vi.
- LLM đề xuất, người quyết (1): skill Auto và tool chỉ *đọc* ở R1; tool/MCP có `effect: write` cần checkpoint, không tự chạy.
- Nhãn tin cậy (14) + biên nhận (15): mọi đầu ra qua tool mới vẫn có nhãn và truy được tới nguồn; nguồn ngoài (MCP/web) nhãn tối đa "từ nguồn ngoài".
- Không dữ liệu rời Data Space: builder lộ `model_by_task`/`skill_ids` không được bỏ qua `data_scope`; template vẫn không mang `data_scope`.
- Bí mật (OpenBao): model key, MCP token không vào prompt/log/trace/biên nhận.

## 5. Phụ thuộc chung: kho tài liệu tạm của hội thoại/agent

Hai khoảng trống — *đính kèm tệp trong chat* (§2 Agent chat) và *file context của agent* (§3.1) — cùng cần
một **kho tài liệu tạm có quản trị**: lưu ở đâu, ai đọc được, giữ bao lâu, agent tìm trong đó thế nào, nhãn
tin cậy của số rút từ đó. `composer-plus` §8.3 đã đẩy việc này ra một spec riêng. Đề xuất: làm spec kho tài
liệu tạm **trước**, rồi cả hai khoảng trống kia nối vào. **Cân nhắc** (§8 D3).

## 6. Thứ tự đề xuất

1. **Xong việc đang làm** (không mở mới): `composer-plus`, `ui-29`, `wire-into-agent` Part A.
2. **Agent Builder — lộ field đã lưu** (§3.1: Tools, Skills Off/All/Selected, Category): giá trị cao, rủi ro
   backend thấp, đúng tinh thần "bớt mã".
3. **Skill — chín hoá** (§3.2: when-to-use + chế độ gọi + category sửa được + đóng `SkillDefinition` + runtime `python`).
4. **Tool Library gom nhóm** (§3.3) — builder §3.1 dùng lại.
5. **Kho tài liệu tạm** (§5) → mở khoá đính kèm chat + file context builder.
6. **Màn Schedules** (§3.4).
7. **Quyết riêng**: Prompts library, Web Search, Model-per-agent, SKILL.md packs — chỉ làm nếu §8 chốt "có".

Mỗi mục là một spec triển khai riêng, viết sau khi bản này được nhận xét; code chỉ đụng sau đó.

## 7. Không làm / đối chứng ngược

- Không biến Data-Agent thành nền tảng agent tổng quát: chọn agent/tool/skill vẫn trong khuôn quản trị, không "cắm gì cũng chạy".
- Không bê gói chỉ dẫn tự do (SKILL.md body) có thể lấn chốt.
- Không thêm Web Search/MCP-write không nhãn, không checkpoint.
- `verifySql`-kiểu-đọc-metadata (qData) vẫn là mức ta không lùi về: giữ `sql_guard` + chạy tại chỗ.

## 8. Cần chủ sản phẩm quyết

1. **Skill — tới đâu?** (a) *Đề xuất*: không bê "gói chỉ dẫn SKILL.md"; chỉ thêm `when_to_use` + chế độ gọi
   Auto/Manual/Both + category sửa được cho skill-quy-trình hiện có, planner chọn skill như chọn chuyên gia.
   (b) Thêm hẳn loại "skill chỉ dẫn" (gói văn bản planner đọc) bên cạnh skill-quy-trình. (c) Chỉ sửa UI gắn
   skill ở builder, chưa đụng chế độ gọi. — *Ngã rẽ lớn nhất; quyết (a) thì §3.2 chạy được ngay.*
2. **Builder có cho đổi model theo agent không?** `model_by_task` đã lưu. (a) Lộ ô chọn model trong builder;
   (b) giữ model theo vai (governance), không lộ. — Ảnh hưởng quy tắc "chất lượng hơn độ trễ" và chi phí.
3. **Làm kho tài liệu tạm (§5) không, và khi nào?** Nó mở khoá cả đính kèm chat lẫn file context builder. Nếu
   "có", nên làm trước hai mục đó. Cần: chỗ lưu, phạm vi đọc, thời gian giữ, cách agent tìm, nhãn tin cậy.
4. **Web Search:** (a) Bỏ ở R1; (b) làm theo khuôn MCP chiều ra (dữ liệu không tin cậy, nhãn "từ nguồn
   ngoài", chỉ đọc). — *Đề xuất (a).*
5. **Thư viện Prompt** (lệnh `/` lưu được + biến mẫu): làm màn riêng hay hoãn? *Đề xuất hoãn* — `/` cố định
   + menu "+" của composer-plus đã phủ phần hay dùng.
6. **Màn Schedules thân thiện** trên backend trigger sẵn có: làm luôn (đề xuất có, ưu tiên vừa) hay hoãn?

Trả lời §8 xong, tôi viết spec triển khai từng mục theo thứ tự §6 và dừng chờ nhận xét mỗi spec.
