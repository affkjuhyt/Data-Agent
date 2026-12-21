# Sản phẩm của agent: báo cáo, tệp, PDF, chạy lại

Trạng thái: owner duyệt 21/12 (PDF in ở trình duyệt, chưa làm PNG; Q2 xét sau deploy, Q4 không làm). Dự án 5/5 của màn chat. Tham chiếu: báo cáo HTML và "Task Files" trong khung
"Computer" của DB-GPT, canvas và tệp tải về của ChatGPT, "chạy lại cả lượt" của DB-GPT. Người hỏi lấy được câu trả lời
của agent ra khỏi luồng chat thành một sản phẩm: mở như một tài liệu, in ra PDF, tải các tệp của lượt, chạy lại.

## 1. Hiện trạng (main a0ff26c4c, 21/12)

| Việc | Hôm nay | Thiếu |
| --- | --- | --- |
| Câu trả lời nhiều phần | agent soạn một danh sách khối theo thứ tự nó chọn (`agentic/blocks.py`: markdown, kpi, chart, table, insights, …); `/report` chỉ là một prompt ("gồm kết quả, biểu đồ và insight", `chatCommands.ts`) | không chia phần có tiêu đề, không có mục lục; câu trả lời chỉ đọc được trong luồng chat, giữa các nút của chat |
| Xem toàn màn | `/analyst/artifact/<answer id>` (`explore/ArtifactPage.tsx`, 199 dòng) | theo thiết kế cũ: chỉ vẽ `figures` thành thanh ngang, bảng hai cột và SQL; không vẽ khối agent soạn. Không lối nào dẫn tới, chỉ gõ URL |
| PDF | `ExportCreate.format` nhận `pdf`, `png`; worker làm job đó lỗi ("cần trình render"); báo cáo theo lịch bị api từ chối `pdf` ([analytics](../design/analytics.md) §11.2) | không có cách nào ra PDF |
| Tệp của lượt | "Xuất…" ở chân lượt: Excel từ server (`export_job`, BR-85 duyệt khi nhiều dòng, BR-86 hết hạn 24 giờ, chân trang AC-01-06-01), CSV các dòng đang xem; "Tải CSV" của từng khối | client chờ tối đa 2 phút rồi bỏ; tệp chờ duyệt báo lỗi rồi mất dấu. Không có danh sách tệp đã xuất; khung "Cách làm" chưa có tab Tệp (dự án 3 để dành cho dự án này) |
| Chạy lại | "Hỏi lại": hỏi lại đúng câu, cùng cách hỏi, cùng agent; agent lập kế hoạch lại trên dữ liệu hiện tại. Biên nhận: "Chạy lại tại thời điểm cũ" (`replay.py`): chạy lại đúng các truy vấn, so từng số | đủ cho hai nghĩa "chạy lại", nhưng chỉ vào được từ chat và trang biên nhận |
| Bảng `workspace.artifact` | có trong DDL (kind table, chart, file, text…, `workspace_id` bắt buộc) | không mã nào đọc hay ghi |

## 2. Mục tiêu

- **Báo cáo của một lượt**: một trang đọc như tài liệu, vẽ đúng các khối agent đã soạn, có đầu trang (câu hỏi, Data
  Space, người hỏi, giờ, cách đọc dữ liệu, agent, nhãn tin cậy), mục lục khi có từ hai phần, phụ lục (cách tính, nguồn,
  số biên nhận). Thay trang `/analyst/artifact` cũ.
- **Báo cáo nhiều phần**: `/report` (và chip "Báo cáo") xin agent viết theo phần có tiêu đề; trang báo cáo lấy mục lục
  từ các tiêu đề đó.
- **PDF**: "Tải PDF" trên trang báo cáo in trang đó qua trình duyệt, có kiểu in riêng.
- **Tab Tệp** trong khung "Cách làm": báo cáo (mở, tải PDF), Excel của câu trả lời và các lần xuất trước của chính
  người hỏi (trạng thái, tải lại khi còn hạn), CSV của từng khối dữ liệu.
- **Chạy lại** trên trang báo cáo: "Hỏi lại" về cuộc trò chuyện (lượt mới có báo cáo mới), và "Kiểm lại số" mở biên
  nhận ở phần chạy lại.

**Không làm:**
- PDF dựng ở server (trình duyệt headless, font tiếng Việt trong ảnh worker): dùng chung với báo cáo theo lịch, để một
  spec riêng (§8 Q1);
- chia sẻ báo cáo cho người khác: đi qua Phiên làm việc, nơi báo cáo có bước kiểm quyền trước khi xuất bản;
- biến một lượt thành các tile có SQL thật trong Phiên (hôm nay "Lưu vào phiên" tạo một tile `question` chỉ được liệt
  kê trong báo cáo phiên): spec riêng, ghi vào BACKLOG;
- artifact tương tác (agent viết HTML/JS chạy trong trang): sandbox của ta chỉ chạy tính toán, không chạy giao diện;
- dùng bảng `workspace.artifact`: báo cáo là một cách trình bày câu trả lời, không phải bản sao của nó (§3.1);
- ảnh PNG của biểu đồ (§8 Q3).

**Thất bại dù chạy được:**
- trang báo cáo hay bản PDF có một con số khác câu trả lời trong chat;
- bản PDF mất số bị che, mất nhãn tin cậy hay mất chân trang nói ai in, lúc nào, dữ liệu tới khi nào;
- bảng trong PDF chỉ có 10 dòng của trang đầu, biểu đồ bị cắt hay co về 0 khi in;
- tệp chờ duyệt biến mất khỏi màn hình sau khi người hỏi tải lại trang.

## 3. Thiết kế

### 3.1 Mẫu: một câu trả lời, hai cách trình bày (Presenter)

Báo cáo không phải dữ liệu mới. Nó là câu trả lời `GET /v1/answers/{id}` vẽ ở chế độ tài liệu. `ComposedBlocks` và
`AnswerBlocks` nhận thêm `variant: 'chat' | 'document'`. Chế độ tài liệu không truyền các callback của chat (hỏi tiếp,
menu điểm, mở khung, lưu, tải CSV). Các khối đã ẩn nút khi thiếu callback, nên phần đổi thật chỉ nằm ở `ResultCard`:
vẽ biểu đồ và cả bảng, không có công tắc; bảng là bảng thường, đủ các dòng khối mang (tối đa 200, `MAX_BLOCK_ROWS`),
không chia trang.

Vì sao không lưu một artifact: số của khối do server điền từ tập dữ liệu của lượt (bất biến 14, `blocks.materialize`).
Một bản sao sẽ lệch khi câu trả lời được sửa qua phản hồi hay bị đánh dấu đang kiểm tra. Đọc thẳng câu trả lời thì
nhãn "Đang kiểm tra", số bị che và nhãn tin cậy luôn đúng như trong chat.

### 3.2 Báo cáo nhiều phần

Prompt của `/report` (`chatCommands.ts`, `commandPrompt`) đổi thành: chuẩn bị báo cáo phân tích theo các phần có tiêu
đề `##`: Tóm tắt, Kết quả chính, Phân tích, Lưu ý và giới hạn, Đề xuất; phần nào không có căn cứ thì bỏ, không bịa.
`/report` đã luôn gửi Kỹ. Agent không đổi mã: khối `markdown` đã viết được tiêu đề.

Trang báo cáo lấy mục lục từ các tiêu đề `##` của khối markdown (`reportOutline(blocks)`, hàm thuần). Có từ hai tiêu
đề thì hiện mục lục bên trái (≥1280px) hoặc trên đầu (hẹp hơn). Câu trả lời không có tiêu đề vẫn là một báo cáo một
phần, không có mục lục.

Kiểm sau deploy: ba câu `/report` trên DS-AW. Model bỏ qua yêu cầu chia phần thì phải sửa prompt của reporter ở chế độ
báo cáo. Việc đó là thay đổi agent, cần `make agent-eval`, nên để owner quyết riêng (§8 Q2).

### 3.3 Trang báo cáo

Route giữ `/analyst/artifact/<answer id>` (`ARTIFACT`). Mục sáng trên thanh điều hướng đổi từ Phiên làm việc sang Hỏi
đáp (`constants.ts`). `ArtifactPage` được viết lại thành `AnswerReportPage`. Trang đọc câu trả lời bằng
`loadAnswerMessage(answerId)` (`answerMessage.ts`, sổ tay đang dùng cho "Cách tính"), nên ra cùng `AskMessage` mà chat vẽ.
Trang đọc thêm `GET /v1/questions/{answer.question_id}` để lấy chữ câu hỏi, cách hỏi, `conversation_id` và agent.

```
┌──────────────────────────────────────────────────────────────────────────┐
│ ← Về cuộc trò chuyện         Hỏi lại · Kiểm lại số · Xuất Excel · Tải PDF │  (không in)
├──────────────────────────────────────────────────────────────────────────┤
│ Doanh thu Internet theo quý năm 2013                                     │
│ DS-AW · Nguyễn A hỏi lúc 21/12/2026 09:12 · Kỹ · Số đã chốt              │
│ Trả lời bởi Agent Bán hàng · v3          [Theo chỉ số chuẩn] Đang kiểm tra│
├────────────┬─────────────────────────────────────────────────────────────┤
│ Mục lục    │ ## Tóm tắt …                                                 │
│ Tóm tắt    │ [KPI] [KPI] [KPI]                                            │
│ Kết quả…   │ ## Kết quả chính   [biểu đồ]  [bảng đủ dòng]                  │
│ …          │ …                                                            │
│            │ Phụ lục: Cách tính · Nguồn [1] [2] · Biên nhận R-2026-…      │
├────────────┴─────────────────────────────────────────────────────────────┤
│ In bởi Nguyễn B lúc 21/12/2026 10:03 · dữ liệu tới 21/12/2026 09:12      │  (chỉ khi in)
└──────────────────────────────────────────────────────────────────────────┘
```

- Đầu trang dùng lại `UserMessage` (nhãn cách hỏi), `TurnFooter` (dòng "Trả lời bởi") và chip tin cậy của §5.6; không
  có component mới cho từng mảnh.
- Phụ lục: `HowCalculated` mở sẵn, `CitationPanel` của các trích dẫn, số biên nhận (link trang biên nhận). Mục nào
  rỗng thì không vẽ.
- Lượt bị từ chối hay đang hỏi lại: trang nói "Lượt này không có câu trả lời để làm báo cáo" kèm "Về cuộc trò chuyện".
  Lượt còn chạy: "Câu trả lời chưa xong", đọc lại khi luồng xong (không theo luồng trên trang này).
- 404 và 403 như hôm nay: `AccessDenied` cho Data Space không có quyền.

Lối vào: "Mở thành báo cáo" trong menu "…" của chân lượt, và mục "Báo cáo" của tab Tệp (§3.5). Câu trả lời có từ hai phần
(`reportOutline` có từ hai mục, thường là câu `/report`) có thêm nút "Mở báo cáo" ngay dưới các khối. Nút không đoán
từ chữ câu hỏi.

### 3.4 PDF: in của trình duyệt

"Tải PDF" gọi `window.print()` trên trang báo cáo. Trang có `?print=1` thì tự mở hộp in khi đã vẽ xong; tab Tệp dùng
lối này. CSS in riêng (`@media print` trong `report.css`, chỉ trang này import):

- ẩn shell, thanh nút và mục lục; khổ A4, lề 15 mm; `@page` có số trang;
- khối không bị cắt giữa trang (`break-inside: avoid` cho KPI, biểu đồ, bảng ngắn); bảng dài lặp lại hàng đầu;
- biểu đồ có chiều rộng cố định khi in (`ChartRenderer` nhận `width` khi `variant='document'`), vì
  `ResponsiveContainer` đo bằng 0 trong lúc in;
- chân trang in: người in, giờ in, mốc dữ liệu (`knowledge_at` hoặc giờ trả lời), số biên nhận. Đây là chân trang
  AC-01-06-01 viết cho bản in.

Vì sao chọn cách này: bản in chỉ có những gì người đọc đã thấy trên màn, đọc qua đúng route và quyền của chat. Biểu đồ
giữ nguyên hình (SVG), font tiếng Việt có sẵn trong trình duyệt. Cách này không thêm service, không thêm ảnh Docker.
Giá phải trả: không có dòng audit "đã xuất PDF", và người dùng phải chọn "Lưu thành PDF" trong hộp in (§8 Q1).

### 3.5 Tab Tệp trong khung "Cách làm"

`PanelTab` thêm `files` ("Tệp"), là tab thứ tư. Số mục của tab là số dòng bên dưới. Dòng nào không có thì không vẽ:

| Dòng | Hành động |
| --- | --- |
| Báo cáo · `<câu hỏi>` | Mở (trang báo cáo), Tải PDF (trang báo cáo `?print=1`, tab mới) |
| Excel của câu trả lời | Tạo tệp (`POST /v1/answers/{id}/exports`, `xlsx`), rồi trạng thái dòng theo job |
| Mỗi lần xuất trước của chính người hỏi | `Đang tạo` · `Chờ duyệt` · `Sẵn sàng · hết hạn HH:mm` (Tải) · `Hết hạn` · `Lỗi: …` |
| CSV của mỗi khối `table`/`chart` | Tải (các dòng khối mang, như "Tải CSV" của `ResultCard`, `exportCsv.ts`) |

Danh sách xuất đọc `GET /v1/answers/{id}/exports` (§3.7), TanStack Query, đọc lại mỗi 2 giây khi còn job `queued` hay
`running`. `exportAnswer` thôi tự vòng chờ 2 phút: "Xuất…" ở chân lượt tạo job rồi mở tab Tệp, và tab Tệp theo dõi job.
Tệp chờ duyệt vì thế vẫn nằm đó sau khi tải lại trang. `ExportDialog` giữ hai lựa chọn hiện có (Excel từ server, CSV xem
trước).

### 3.6 Chạy lại

Hai nghĩa đã có, trang báo cáo chỉ thêm lối vào:

- **Hỏi lại** (mặc định): về cuộc trò chuyện của lượt (`/analyst/ask/<conversation id>?rerun=<question id>`).
  `AskDataPage` mở lại cuộc trò chuyện, gọi đúng hàm retry của nút "Hỏi lại" trên lượt đó một lần, rồi bỏ tham số
  khỏi URL. Request vì thế cùng chữ, cùng cách hỏi, cùng agent. Agent lập kế hoạch lại trên dữ liệu hiện tại; lượt mới có
  báo cáo riêng. Không tìm thấy lượt đó thì không gửi gì và báo "Không tìm thấy câu hỏi để hỏi lại".
- **Kiểm lại số**: mở trang biên nhận của câu trả lời ở phần "Chạy lại tại thời điểm cũ" (replay: cùng truy vấn, cùng
  mốc, so từng số). Không có biên nhận thì không có nút.

Không làm "chạy lại đúng kế hoạch cũ trên dữ liệu mới" (engine nhận kế hoạch có sẵn như điều tra, rồi so với lần trước):
cần thêm trường `rerun_of` và phần so sánh ở worker (§8 Q4).

### 3.7 API

Một route mới, trong module `qa`:

`GET /v1/answers/{id}/exports` → `{items: ExportView[]}`: các `export_job` của câu trả lời mà **người gọi** yêu cầu, mới
nhất trước, tối đa 20. Lọc qua `scope.exports_in` và thêm `requested_by = principal.user_id`. `download_url` ký như
`GET /v1/exports/{id}`, chỉ cho job `ready` chưa hết hạn. Job đã quá `expires_at` trả `status: expired`, giống cách
route đơn đang đọc. Không ghi audit: liệt kê không tải tệp. Lấy link tải vẫn ghi audit như hôm nay, vì nút Tải đi qua
`GET /v1/exports/{id}`.

Phần ký link và đổi sang `expired` của `get_export` được tách thành hàm `_export_view(job, principal)`; cả hai route
dùng chung hàm này. `make api-types` sinh lại `schema.ts`.

## 4. Tệp

| Tệp | Đổi |
| --- | --- |
| `backend/services/api/modules/qa/routes.py` | route liệt kê xuất; tách `_export_view` |
| `backend/services/api/modules/qa/schemas.py` | `ExportList` |
| `frontend/src/features/explore/ArtifactPage.tsx` → `features/ask/report/AnswerReportPage.tsx` | viết lại (§3.3) |
| `frontend/src/features/ask/report/reportOutline.ts`, `report.css` | mục lục, kiểu in |
| `frontend/src/features/ask/chat/blocks/ComposedBlocks.tsx`, `AnswerBlocks.tsx`, `ResultCard.tsx`, `components/ChartRenderer.tsx` | `variant` |
| `frontend/src/features/ask/chat/TurnFiles.tsx` | tab Tệp |
| `frontend/src/features/ask/chat/TurnPanel.tsx`, `hooks/useTurnPanel.ts` | tab thứ tư |
| `frontend/src/features/ask/chat/TurnFooter.tsx`, `AssistantTurn.tsx` | "Mở thành báo cáo", "Mở báo cáo", "Xuất…" mở tab Tệp |
| `frontend/src/features/ask/chatCommands.ts` | prompt `/report` |
| `frontend/src/lib/v1/exports.ts` | `listAnswerExports`; bỏ vòng chờ |
| `frontend/src/lib/v1/explore.ts` | bỏ `Artifact`, `ArtifactBar`, `readArtifact`, `getArtifact` |
| `frontend/src/routes.tsx`, `constants.ts` | `ARTIFACT` render trang mới, mục sáng là Hỏi đáp |
| `frontend/src/features/ask/AskDataPage.tsx` | `?rerun=<question id>` |
| `frontend/src/mocks/…` | handler của route mới |
| `docs/design/ui.md` §5.4, §5.7, mục mới §5.9 "Báo cáo của một lượt"; `docs/design/api.md` §7 | khi xong, spec này gộp vào rồi xoá |

Ước lượng: khoảng +330 dòng mới (trang ~140, tab Tệp ~80, variant ~40, CSS in ~40, route ~30). Xoá khoảng 280 dòng
(`ArtifactPage` 199, phần `Artifact` của `explore.ts` ~70, vòng chờ của `exports.ts`). Thực tăng khoảng +50.

## 5. Bất biến

- Mọi số trên trang báo cáo và bản in đến từ `GET /v1/answers/{id}`, giống hệt chat. Không đọc lại dòng, không tính lại
  ở client; số bị che vẫn bị che (bất biến 14, BR-178).
- Nhãn tin cậy và "Đang kiểm tra" có trên trang và trên bản in.
- Tệp Excel vẫn chỉ do server tạo, qua `export_job`: duyệt BR-85, hết hạn BR-86, audit khi lấy link. Tab Tệp chỉ liệt
  kê job của chính người gọi.
- "Hỏi lại" từ trang báo cáo gửi đúng request mà "Hỏi lại" của chân lượt gửi (`asked` của lượt, `agent_id` của lượt).
- Trang báo cáo không mở thêm quyền đọc nào: ai đọc được câu trả lời qua route hôm nay thì đọc được trang, ai không thì
  không. Lỗ che số theo quyền người đọc của `GET /v1/answers/{id}` có từ trước, theo dõi riêng; spec này không làm nó
  rộng thêm vì không có nút chia sẻ.

## 6. Kiểm thử

Backend (`tests/unit/api/test_qa_exports*.py`, `make test-related`):
- liệt kê chỉ trả job của người gọi, không trả job người khác xuất cùng câu trả lời;
- job `ready` có `download_url`, job quá hạn trả `expired` không có link, job `waiting_approval` không có link;
- câu trả lời ở Data Space khác trả 404.

Frontend (vitest):
- `reportOutline`: hai tiêu đề `##` cho mục lục hai mục; không tiêu đề thì rỗng; `###` không vào mục lục;
- `AnswerReportPage`: vẽ khối agent soạn theo thứ tự; số của KPI và bảng trùng `blocks`; bảng 30 dòng vẽ đủ 30 (không
  chia trang); không có nút hỏi tiếp hay menu điểm; nhãn "Đang kiểm tra" khi `under_review`; lượt từ chối hiện câu
  "không có câu trả lời để làm báo cáo"; "Hỏi lại" đi tới `/analyst/ask/<conversation>?rerun=<question>`; `?print=1` gọi `window.print`
  một lần sau khi vẽ;
- `TurnFiles`: job `waiting_approval` từ route vẫn hiện sau khi mount lại; job `running` được đọc lại tới `ready` rồi
  có nút Tải; không có khối dữ liệu thì không có dòng CSV;
- `TurnPanel`: tab Tệp tắt khi không có mục nào; "Xuất…" mở tab Tệp;
- `AskDataPage`: `?rerun=` gửi đúng request của "Hỏi lại" trên lượt đó, đúng một lần (tải lại trang không gửi lần hai),
  rồi bỏ tham số; câu hỏi không có trong cuộc trò chuyện thì không gửi;
- `ChatCommands`: prompt `/report` có năm tiêu đề phần.

Thủ công sau deploy: ba câu `/report` trên DS-AW (có phần, mục lục đúng). In ra PDF ở Chrome và Safari: biểu đồ không co
về 0, bảng đủ dòng, có chân trang và số trang.

## 7. Xoá

- `explore/ArtifactPage.tsx` (và test của nó), thay bằng `AnswerReportPage`;
- `Artifact`, `ArtifactBar`, `readArtifact`, `getArtifact` của `lib/v1/explore.ts`, cùng mock của chúng (chỉ trang cũ dùng;
  `SaveToSessionDialog` dùng `saveArtifactToSession` thì giữ, đổi kiểu tham số sang `{id, title}`);
- vòng chờ 2 phút và câu lỗi "theo dõi ở mục Chờ bạn" của `exportAnswer`;
- dòng "PDF câu trả lời … chưa có backend" trong chú thích của `ExportDialog`.

## 8. Cần owner quyết

- **Q1. PDF in ở trình duyệt hay dựng ở server.** Đề xuất: in ở trình duyệt (§3.4). Server (Gotenberg hay Chromium
  headless làm service mới, kèm font tiếng Việt) cho một tệp thật có audit, có duyệt và dùng lại được cho báo cáo theo
  lịch. Đổi lại là một block mới trong cụm và trang báo cáo phải dựng được ở server. Nên để spec riêng khi báo cáo theo
  lịch cần PDF.
- **Q2. Nếu model không chia phần theo prompt `/report`**, có sửa prompt reporter ở chế độ báo cáo không? Đó là thay đổi
  agent, phải chạy `make agent-eval` trên DS-AW và DS-TLC trước khi lên.
- **Q3. Ảnh PNG của biểu đồ** ("Tải ảnh" ở `ResultCard`, dựng từ SVG ở client, khoảng 30 dòng). Đề xuất: chưa làm, vì
  PDF đã có biểu đồ.
- **Q4. "Chạy lại đúng kế hoạch cũ trên dữ liệu mới, so với lần trước"** (kiểu báo cáo định kỳ từ chat). Đề xuất: không
  làm trong dự án này. Nhu cầu đó là Phiên làm việc + lịch, và cần spec "lượt thành tile có SQL" ở mục Không làm.
