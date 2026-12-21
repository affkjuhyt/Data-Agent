# qData — Mô-đun AI hỏi đáp dữ liệu (text-to-SQL + biểu đồ)

**Nguồn:** qData v2.0.0 (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày
20/12/2026. Code backend Java 17 / Spring Boot 2.5.x, dùng [Spring AI](https://docs.spring.io/spring-ai) +
spring-ai-alibaba. Frontend Vue 3.

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (bắt buộc giữ logo, thông báo bản quyền/giấy phép và
attribution; gỡ/sửa các dấu hiệu đó phải mua giấy phép thương mại). Phần **mã chức năng** là Apache-2.0 nên trích
dẫn trong ghi chú nghiên cứu nội bộ (nêu rõ nguồn) là hợp lệ — xem ma trận ở [`../licences.md`](../licences.md).
**Không** đưa mã, prompt nguyên văn hay thương hiệu qData vào sản phẩm; đây chỉ là **tham chiếu ý tưởng + thiết kế**.

**Phạm vi file đã đọc:** `qdata-module-ai` (CRUD/DO) và `qdata-service-ai/qdata-ai-core` (toàn bộ logic):
`ChatMessageServiceImpl`, `ChatConversationServiceImpl`, `ChatModelServiceImpl`, `StatisticsPromptBuilder`,
`MatchPromptBuilder`, `StatisticsDataMsgPromptBuilder`, `LlmUtils`, `AiUtils`, các enum và `params/*`, controller SSE.

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Cấu hình star-schema cho mỗi hội thoại** (1 fact + N dimension + quan hệ join) rồi mới cho hỏi | **Tham chiếu** | Đúng tinh thần "ngữ nghĩa trước sinh SQL" của ta, nhưng ta đã có semantic model ở Data Space ([`design/data.md`], `ds-aw.yaml`) phong phú hơn (entity/measure/relationship). Lấy *ý tưởng* "phải khai báo quan hệ trước", không lấy mô hình 1-fact cứng. |
| **Auto-match FK↔PK bằng LLM khi tạo hội thoại**, không khớp đủ thì fallback thủ công | **Lấy (ý tưởng)** | Mẫu "LLM đề xuất quan hệ, người xác nhận" khớp bất biến 3 (LLM đề xuất, người quyết). Dùng cho gợi ý relationship khi onboard nguồn mới. |
| **Prompt text-to-SQL theo phương ngữ + luật JOIN/GROUP BY/alias chặt** | **Tham chiếu** | Bộ luật SQL của họ gọn và thực dụng (xem §5). Đối chiếu với `sqlgen/` của ta để bổ sung luật còn thiếu. |
| **Vòng 2: LLM phân tích kết quả → summary/insight** sau khi chạy SQL | **Tham chiếu** | Ta đã làm điều tương tự ở responder; so prompt "keyFindings/trends/anomalies/insights" của họ để làm giàu phần diễn giải số liệu. |
| **Hợp đồng JSON cho câu trả lời** (`success/sql/dimension/measure/timeGrain/...`) | **Lấy (ý tưởng)** | Giống "output contract trước thực thi" (bất biến 16). Nhưng họ parse JSON thẳng từ stream → dễ vỡ (§11). |
| **`verifySql` = prepare + đọc metadata, không execute** | **Bỏ** | Quá yếu: không chặn DML/DDL/nhiều câu lệnh, không RLS, không point-in-time. Ta đã có `sql_guard` + chạy tại chỗ mạnh hơn nhiều. |
| **Đa nền tảng LLM runtime (OpenAI/DashScope/Ollama/DeepSeek) chọn theo `modelId`** | **Tham chiếu** | Ta dùng LiteLLM theo *role* là đủ. Ý hay: cấu hình model trong DB, chọn lúc chạy. |
| **Nhãn tin cậy / receipt / quyền trước sinh** | **Thiếu ở qData** | qData không có trust label, receipt, kiểm quyền trước sinh (bất biến 13–15 của ta). Đây là chỗ ta hơn hẳn — không lấy gì. |

---

## 1. Kiến trúc mô-đun

Hai Maven module:

- **`qdata-module-ai`** — tầng dữ liệu thuần: DO (`AiChatConversationDO`, `AiChatMessageDO`, `AiModelDO`), mapper
  MyBatis-Plus, service CRUD, controller CRUD. Không có logic AI.
- **`qdata-service-ai`** — *dịch vụ AI chạy độc lập được* (`qdata-ai-server` là Spring Boot app riêng, có
  SecurityConfig/JWT/Redis nhúng riêng). `qdata-ai-core` chứa toàn bộ logic: prompt builder, gọi LLM, chạy SQL.

Chi tiết đáng chú ý: **`DualServiceImpl`** trong `qdata-ai-core` implement cả chục interface API của các module khác
(`IDsEtl*`, `IAttProjectApi`, `IDpModelApiService`, `DppEtlTask*`…) nhưng **mọi phương thức trả `null`/rỗng** —
đây là "pseudo implementation" để dịch vụ AI build/chạy tách rời mà không kéo theo các module nặng. Tham chiếu:
cho thấy mô-đun AI của họ phụ thuộc rất ít vào phần còn lại — chỉ cần *datasource* + *metadata cột bảng*.

---

## 2. Mô hình dữ liệu (cấu hình nằm ở hội thoại)

Điểm cốt lõi: **một hội thoại = một "data mart" mini đã khai báo sẵn**, không phải hỏi tự do trên toàn kho.

`AI_CHAT_CONVERSATION` (`AiChatConversationDO`):

| Cột | Ý nghĩa |
| --- | --- |
| `datasourceId`, `datasourceType` | Nguồn dữ liệu để chạy SQL |
| `factTableName`, `factTableComment` | Bảng fact duy nhất |
| `dimensionTable` | JSON mảng `[{tableName, tableComment, columnName}]` — các bảng chiều |
| `associations` | JSON mảng `[{dimensionTable, factColumnName, dimensionColumnName, matchReason}]` — quan hệ join fact↔dim |
| `joinConditionMatchFlag` | `true` thì mới cho hỏi (nếu `false` → lỗi "hãy cấu hình quan hệ") |
| `joinConditionMatchType` | `1`=tự khớp bằng LLM, `2`=thủ công |
| `title`, `pinned`, `userId`, `validFlag`, `delFlag` | Quản trị hội thoại |

`AI_CHAT_MESSAGE` (`AiChatMessageDO`): `conversationId`, `type` (`1`=người dùng, `2`=AI), `replyId` (id câu người
dùng mà AI trả lời — dùng để ghép cặp ngữ cảnh), `replyType` (`1`=hỏi đáp, `2`=biểu đồ), `content`, `contextFlag`.

`AI_MODEL` (`AiModelDO`): `name` (vd `qwen-max`), `platform` (xem enum `AiPlatformEnum`), `apiUrl`, `apiKey`
(mã hoá AES, giải mã lúc dựng client), `validFlag`. → cấu hình model trong DB, chọn lúc chạy theo `modelId`.

---

## 3. Luồng tạo hội thoại & auto-match quan hệ (`ChatConversationServiceImpl.createAiChatConversation`)

1. Lấy `ChatModel` theo `modelId`.
2. Dựng `FactTable` từ **metadata cột sống** của bảng (gọi `daDatasourceApiService.getDbTableColumns`): tên, kiểu,
   comment, khoá chính.
3. Dựng danh sách `DimensionTable` tương tự.
4. Nếu có dimension → gọi **`MatchPromptBuilder`** (xem §6) để LLM tự suy ra quan hệ FK↔PK, rồi `chatModel.call`:
   - Nếu số `associations` trả về **== số dimension** → ghi `associations`, `joinConditionMatchFlag=true`,
     `joinConditionMatchType="1"` (tự khớp).
   - Ngược lại (khớp thiếu/lỗi) → `joinConditionMatchFlag=false`, `joinConditionMatchType="2"` → người dùng phải
     khai báo quan hệ bằng tay trên UI.

→ **Tham chiếu**: đây là mẫu "LLM đoán quan hệ, có ngưỡng chấp nhận (đủ số dim), không đạt thì chuyển người làm".
Hợp với cách ta đề xuất relationship ở `pending_review`.

## 4. Luồng hỏi đáp (`ChatMessageServiceImpl.sendChatMessageStream`)

Entry: `POST /chat/message/send-stream`, trả **SSE** (`text/event-stream`) bằng Reactor `Flux`.

Các hằng đáng chú ý: `MAX_CONTEXT_MESSAGES=10` (10 cặp gần nhất), `TITLE_MAX_LENGTH=10`,
`MAX_DATA_ROWS_FOR_ANALYSIS=100` (chỉ đưa tối đa 100 dòng kết quả vào prompt phân tích).

Các bước:

1. Parse `content` dạng `{"msg":"..."}`. Lấy hội thoại; **chặn nếu `joinConditionMatchFlag=false`**.
2. Lấy datasource + config. Lấy lịch sử tin nhắn; nếu hội thoại mới → đặt title = 10 ký tự đầu của câu hỏi.
3. Lưu tin nhắn người dùng.
4. Lấy `ChatModel` theo `modelId`.
5. Ghép **ngữ cảnh** (nếu `contextFlag`): `filterContextMessages` duyệt từ mới→cũ, ghép cặp (câu người dùng + câu
   Ao có `replyId` trỏ về nó), tối đa 10 cặp. *Lưu ý thủ pháp*: câu trả lời của AI được nhét lại dưới dạng
   `UserMessage("Assistant response: …")` chứ không phải AssistantMessage — một cách "giả" vai để đơn giản hoá.
6. Dựng lại `FactTable`, `DimensionTable[]`, `FactDimensionRelation[]` từ metadata + `associations` đã lưu.
7. **`StatisticsPromptBuilder.buildPrompt`** (xem §5) → system prompt. `promptMessages` =
   `[SystemMessage(prompt), UserMessage("[Statistical Requirements]\n"+msg), ...context]`.
8. **Stream** LLM (`LlmUtils.streamLlmResponse` → `chatModel.stream`), gom từng chunk vào `contentBuffer`, đồng thời
   đẩy từng chunk ra client (SSE).
9. Khi stream xong (`concatWith(Mono.defer(...))`): parse `contentBuffer` thành JSON.
   - Nếu `success=false` → gói lỗi, `type=ERROR`.
   - Nếu `replyType=CHART`: lấy `sql`, `dimension` (1 field), `measure[]` (nhiều field). **`verifySql`** (§7),
     rồi `dbQuery.queryList(sql)` chạy thật. Dựng `chatData` (xAxis = giá trị cột dimension; yAxisDataArr = mỗi
     measure một mảng) + `detailData` (label + list). Rồi **gọi LLM lần 2** —
     `StatisticsDataMsgPromptBuilder` (§8) — để sinh `summary`, gán vào `msg`.
10. Lưu tin nhắn AI (content = JSON đầy đủ). Lỗi → lưu bản ghi lỗi.

→ Điểm hay để **tham chiếu**: tách rõ *replyType* QA (trả lời chữ/SQL) vs CHART (sinh SQL → chạy → vẽ → diễn giải),
và lưu nguyên JSON contract vào message để export/redraw về sau (có cả export Excel `exportDetailData`).

## 5. Logic sinh SQL (`StatisticsPromptBuilder`)

System prompt (dịch, **nguyên bản tiếng Trung**) đặt vai "chuyên gia phân tích + SQL, hiểu star-schema", rồi bộ
luật (rút gọn):

1. Chỉ trả JSON, không giải thích.
2. SQL bắt buộc dùng **alias bảng đã cho**, mọi field có tiền tố `alias.column`.
3. Alias cột (AS) giữ nguyên tên gốc; field thời gian format sang chuỗi.
4. Chỉ select field *chiều* và *chỉ tiêu*.
5. **Ghép tên bảng theo phương ngữ** (có bảng tra riêng: MySQL `` `db`.`table` ``; DM8/Oracle `"db"."table"`;
   Postgres `"db"."schema"."table"`; SQLServer `[db].[schema].[table]`; Doris `db.table`…).
6. Ưu tiên `SUM/COUNT/AVG/MIN/MAX`; field không tổng hợp phải nằm trong `GROUP BY`.
7. Hỗ trợ mốc thời gian năm/quý/tháng/tuần/ngày.
8. Lọc trước tổng hợp dùng `WHERE`, sau tổng hợp dùng `HAVING`.
9. (lặp lại luật alias.)
10. Bảo đảm cú pháp đúng 100%, tự kiểm tra chạy được.
11. Dùng phương ngữ của `datasourceType` (chèn động).
12. (Chỉ QA) nếu `msg` chứa SQL thì format cho đẹp, copy chạy được.

Yêu cầu cú pháp chặt: **JOIN...ON** (cấm join ngầm qua WHERE); `GROUP BY` đủ field không tổng hợp; chuỗi dùng nháy
đơn; `IS NULL` thay cho `=NULL`; alias ngắn gọn.

Phần động của prompt in ra ba khối: **【事实表】** (fact: tên, alias, db/schema, mô tả, từng cột `alias.col (type): comment`),
**【维度表】** (từng dimension tương tự), **【关联关系】** (mỗi quan hệ `fact.col = dim.col (joinType) - desc`).

Hợp đồng JSON đầu ra khác nhau theo `replyType`:

- **CHART**: `{success, msg, sql, selectColumn[], selectColumnDescription[], explanation, dimension, measure, timeGrain}`.
- **QA**: `{success, type(2=text/3=SQL), msg}`.

→ **Tham chiếu**: bảng tra "cách trích dẫn tên bảng theo từng phương ngữ" rất gọn và thực dụng — đối chiếu với
compiler/`sqlgen` của ta xem đã phủ hết chưa. Luật "dimension chỉ 1, measure nhiều" là ràng buộc để map thẳng ra
trục biểu đồ — đơn giản nhưng hạn chế (xem §11).

## 6. Auto-match quan hệ (`MatchPromptBuilder`)

Vai "kỹ sư mô hình kho dữ liệu". Đầu vào: JSON 1 fact + N dimension, mỗi field có `{name,type,description}` +
`primaryKeys[]`. Yêu cầu: *dựa ngữ nghĩa tên field + khoá chính* suy ra FK(fact)↔PK(dim); chỉ trả JSON chuẩn;
**không bịa field, không bịa quan hệ**. Đầu ra: `{success, associations:[{dimensionTable, factColumnName,
dimensionColumnName, matchReason}]}`.

→ **Lấy (ý tưởng)**: ràng buộc "không bịa" + yêu cầu nêu `matchReason` (lý do khớp) là mẫu tốt cho đề xuất
relationship có giải trình, người xác nhận.

## 7. "SQL guard" của qData (`verifySql`) — điểm yếu

```java
PreparedStatement ps = connection.prepareStatement(sql);
ResultSetMetaData metaData = ps.getMetaData();   // không execute
if (metaData == null) throw ...;                 // không phải câu query
```

Chỉ precompile và đọc metadata; nếu `null` coi như "không phải câu query". **Không** chặn DML/DDL nhiều câu, không
giới hạn hàng/thời gian chạy, không RLS, không point-in-time. → **Bỏ**: ta đã có `backend/libs/sql_guard` + thực thi
tại chỗ theo quyền và snapshot mạnh hơn nhiều. Đây là minh hoạ *điều ta không được lùi về*.

## 8. Phân tích kết quả bằng LLM lần 2 (`StatisticsDataMsgPromptBuilder`)

Sau khi có dữ liệu (≤100 dòng), dựng prompt "chuyên gia BI" yêu cầu phân tích *dựa trên dữ liệu thật, không suy
diễn*, trả JSON:
`{summary, keyFindings[], trends[], anomalies[], insights[], recommendations[], conclusion}`. Chỉ `summary` được
lấy làm `msg` hiển thị.

→ **Tham chiếu**: khung "findings/trends/anomalies/insights/recommendations" để làm giàu phần diễn giải số của
responder ta; nhưng ta phải giữ số liệu *có nguồn* (receipt), còn qData chỉ đưa ≤100 dòng thô vào prompt.

## 9. Runtime LLM đa nền tảng (`ChatModelServiceImpl` + `AiPlatformEnum`)

`getChatModel(modelId)` → đọc `AiModelDO`, giải mã `apiKey` (AES), rồi theo `platform` dựng client **Spring AI** tương
ứng: OpenAI, DashScope (Tongyi/Ali), Ollama, DeepSeek (các nền khác khai trong enum nhưng chưa nối). `LlmUtils` bọc
`stream`/`call`; `AiUtils.deleteDeepThinkingBlock` cắt khối `<think>…</think>` của model suy luận, và lấy
`reasoningContent` riêng cho DeepSeek.

→ **Tham chiếu**: ta dùng LiteLLM theo *role* (main/fast/responder…) nên không cần switch nền tảng trong code. Ý
đáng lấy: cấu hình model trong DB + cắt khối reasoning trước khi parse JSON.

## 10. So khớp với Data-Agent (ánh xạ)

- Cấu hình star-schema per hội thoại ↔ **semantic model của Data Space** (`design/data.md`, `ds-aw.yaml`): ta mạnh
  hơn (entity/measure/relationship/glossary), nên chỉ lấy *tinh thần* "khai báo quan hệ trước khi hỏi".
- Prompt sinh SQL ↔ **`worker_agent/sqlgen/`** và compiler ngữ nghĩa; đối chiếu bộ luật §5.
- Vòng 2 phân tích ↔ **responder** trong `design/agent.md`.
- Hợp đồng JSON ↔ **output contract trước thực thi** (bất biến 16).
- Điều qData **thiếu** mà ta có: kiểm quyền trước sinh (13), nhãn tin cậy (14), receipt/nguồn số, point-in-time,
  plan DAG, `sql_guard`. → không có gì để "lấy" ở các mảng này; dùng qData làm *đối chứng ngược*.

## 11. Rủi ro & giới hạn (ghi để không lặp lại)

- **Parse JSON thẳng từ stream** (`JSONObject.parseObject(contentBuffer)`): nếu model trả kèm chữ/```json fence```
  là vỡ. Ta cần parse chịu lỗi + validate schema.
- **1 fact + N dimension cứng**: không làm được nhiều fact, bảng cầu nối (bridge), quan hệ nhiều-nhiều, self-join.
- **`dimension` đúng 1 / `measure` nhiều**: ép mô hình biểu đồ 1 trục x — hạn chế loại biểu đồ.
- **Bảo mật**: `verifySql` yếu; `userId` hardcode `1L` ở controller stream (TODO lộ rõ); apiKey AES đối xứng.
- **Prompt tiếng Trung** gắn cứng — nếu tham chiếu phải viết lại tiếng Việt/Anh và đưa glossary của ta vào.
- **Không có đánh giá/scorer**: không có golden set, không đo đúng/sai — khác hẳn `model/eval` của ta.

---

## Kết luận

Mô-đun AI của qData là một **text-to-SQL + biểu đồ gọn, thực dụng, chạy trên star-schema khai báo sẵn**, với hai
điểm đáng lấy *ý tưởng*: (1) auto-match quan hệ có ngưỡng + fallback người làm, (2) vòng 2 LLM diễn giải kết quả theo
khung BI. Phần sinh SQL chỉ nên *đối chiếu* bộ luật phương ngữ. Phần guard/quyền/tin cậy thì ta đã vượt xa — giữ làm
đối chứng về mức tối thiểu không được lùi. Không đưa mã/prompt/thương hiệu qData vào sản phẩm (giấy phép).
