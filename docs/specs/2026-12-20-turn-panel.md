# Khung "Cách làm" bên phải của Hỏi đáp

Trạng thái: chờ owner duyệt. Dự án 3 trong 5 dự án cho màn chat (lịch sử chat, phản hồi nhanh, khung bên phải,
nút "+", sản phẩm của agent). Mẫu tham chiếu: khung "Computer" của DB-GPT, chế độ agent của ChatGPT: điều agent
đang làm, dữ liệu nó đọc, nguồn nó dùng nằm cạnh cuộc chat, không chen vào câu trả lời.

## 1. Hiện trạng (main 163927506, 20/12)

Mọi thứ của một lượt đã có trên màn, nhưng rải ở năm chỗ dưới câu trả lời và trong các hộp thoại:

| Cái gì | Ở đâu | Hạn chế |
| --- | --- | --- |
| Các bước | `StepTimeline` gập dưới câu trả lời, chỉ hiện khi lượt đã dừng | Lúc agent đang chạy chỉ thấy "Đang tính · N giây"; mở ra thì đẩy câu trả lời và các lượt sau xuống |
| SQL đã chạy | `RunSql` ở ba chỗ: chi tiết bước, "Cách tính" (`HowCalculated`), hộp thoại "SQL" của `ResultCard` | Ba lối vào cho cùng một thứ; mỗi lần chỉ xem được một câu SQL |
| Dữ liệu agent đọc | Chỉ những bảng agent chọn đưa vào câu trả lời | Truy vấn agent chạy mà không đưa vào câu trả lời thì người hỏi không xem được dòng nào. `GET /v1/query-runs/{id}/rows` (có phân trang, che theo quyền người hỏi) đã có nhưng màn chưa dùng |
| Nguồn tài liệu | `CitationPassagePanel` (360px bên phải, chỉ trích dẫn loại tài liệu) | Chỉ một đoạn mỗi lần, không có danh sách nguồn của lượt |
| Tệp | Không có: agent chưa tạo tệp (dự án 5) | |

## 2. Mục tiêu

- Một khung bên phải, **"Cách làm"**, cho một lượt trả lời. Khung có ba tab:
  - **Các bước**: chạy trực tiếp khi agent đang làm, đọc lại khi lượt đã xong.
  - **Dữ liệu**: mọi truy vấn của lượt, mỗi truy vấn có SQL và các dòng kết quả.
  - **Nguồn**: các trích dẫn của lượt.
- Câu trả lời trong luồng chat gọn lại. Chi tiết chuyển sang khung, không lặp lại hai nơi.
- Không đổi backend: khung đọc các route đã có.

**Không làm:**
- tab Tệp và báo cáo HTML (dự án 5);
- khung này cho Phiên làm việc;
- kéo đổi độ rộng;
- đổi hình của một bước (agent.md §15.1).

**Thất bại dù chạy được:**
- người hỏi thấy dòng hay SQL mà quyền của họ không cho xem;
- khung tự bật lên làm câu trả lời bị che trên màn nhỏ;
- câu trả lời không còn đọc được nếu không mở khung.

## 3. Thiết kế

### 3.1 Mẫu: master–detail, một chủ trạng thái

Luồng chat là *master*, khung là *detail* của một lượt.

Trạng thái khung chỉ có một chủ là `AskDataPage`, qua hook `useTurnPanel`. Trạng thái gồm:
- lượt đang xem (`questionId`);
- tab;
- mục cần cuộn tới (một `query_run_id` hoặc một số trích dẫn);
- mở hay đóng.

Mọi lối vào chỉ gọi `panel.show(questionId, tab, focus?)`, theo mẫu Mediator: các component không biết nhau, chỉ biết `show`. Vì vậy:
- `ResultCard` bỏ hộp thoại SQL của nó;
- `HowCalculated` bỏ phần SQL;
- `AskDataPage` bỏ `CitationPassagePanel`.

Mở hay đóng được nhớ theo trình duyệt (`localStorage`, khoá `ask.turnPanel`).

### 3.2 Bố cục

- Khung dùng `DetailPanel` của design-system, rộng 440px (`width="lg"` nếu khớp; không thì thêm một cỡ).
- Từ 1280px trở lên, khung nằm cạnh luồng chat và luồng chat hẹp lại.
- Dưới 1280px, khung nổi đè lên luồng chat, như `DetailPanel` vẫn làm. Esc đóng khung và trả focus về nút đã mở.
- Đầu khung có:
  - câu hỏi của lượt, cắt một dòng;
  - trạng thái: "Đang chạy · N giây", hoặc "N bước · T giây · k lỗi";
  - nút Đóng;
  - ba tab, mỗi tab ghi số mục ("Dữ liệu · 3"). Tab không có mục nào thì tắt.
- Khi đang mở mà người hỏi gửi câu mới, khung chuyển sang lượt mới.
- Khi đang mở, bấm "Cách làm" của một lượt cũ thì khung chuyển sang lượt đó.

### 3.3 Lối vào

| Lối vào | Mở |
| --- | --- |
| Dòng "Đang tính · N giây · **Xem các bước**" khi lượt đang chạy | Các bước, chạy trực tiếp |
| Dòng "**Cách làm** · N bước · T giây" dưới lượt đã xong (thay `StepTimeline` mở tại chỗ) | Các bước |
| Nút "SQL" của `ResultCard` | Dữ liệu, cuộn tới truy vấn của khối đó |
| "Xem SQL" trong "Cách tính" | Dữ liệu, truy vấn đầu |
| Bấm trích dẫn `[n]` loại tài liệu | Nguồn, cuộn tới `[n]` |
| Nút "Cách làm" trên đầu trang Hỏi đáp | Lượt cuối, tab gần nhất |

Trích dẫn không phải tài liệu (db, mcp, web) vẫn đi như cũ.

### 3.4 Tab "Các bước"

`StepTimeline` không còn gập. Danh sách các bước và `StepDetail` của mỗi bước được vẽ như hiện nay: dòng suy nghĩ, chip, lượt gọi model lồng dưới bước nó phục vụ.

- Lượt đang chạy: các bước tới từ luồng sự kiện (`message.steps`, `applyStepEvent`). Bước đang chạy có dấu "đang chạy", và khung cuộn theo bước cuối trừ khi người đọc đã cuộn lên.
- Lượt không ghi bước: "Lượt này chưa ghi chi tiết các bước."
- Bước có `detail.query_run_id`: thêm nút "Xem dữ liệu", mở tab Dữ liệu ở truy vấn đó. Chi tiết bước không còn tự vẽ SQL; SQL chỉ nằm ở tab Dữ liệu.

### 3.5 Tab "Dữ liệu"

Mục của tab là các bước có `detail.query_run_id`, theo thứ tự bước, không trùng. Mỗi mục là một thẻ, mặc định gập, trừ mục được cuộn tới:

- **Tiêu đề:**
  - tên bước và đối tượng của nó ("Truy vấn chỉ số · Doanh thu Internet");
  - nhãn tin cậy của khối dùng truy vấn đó, nếu có;
  - "Không dùng trong câu trả lời" khi không khối nào mang `query_run_id` này.
- **Dòng mô tả:**
  - số dòng, thời lượng, giờ chạy;
  - trạng thái lỗi kèm lý do, khi `status = failed`.
  - Lấy từ `GET /v1/query-runs/{id}`, chỉ khi thẻ mở.
- **SQL:** `RunSql` như hiện nay, gập. Bị từ chối thì "Bạn không có quyền xem SQL".
- **Dòng kết quả:** bảng từ `GET /v1/query-runs/{id}/rows`:
  - mỗi trang 50 dòng, nút "Tải thêm" theo `next_page_token`;
  - cột lấy theo `columns`;
  - `truncated` thì ghi "Kết quả bị cắt ở 10 000 dòng".
  - Các trường hợp lỗi:

    | Mã | Hiện |
    | --- | --- |
    | 409 | "Truy vấn đang chạy" |
    | 410 | "Kết quả chỉ giữ 30 ngày; hỏi lại để chạy lại" |
    | 404 | "Chỉ người hỏi xem được dòng của truy vấn này" |

- **Hành động:**
  - "Tải CSV" các dòng đã tải;
  - "Xuất…" (`ExportDialog`) khi truy vấn là truy vấn của câu trả lời;
  - "Mở trong Khám phá" khi khối của nó có cách đọc.

Lượt cũ (câu trả lời không có `composed`) không có bước nào ghi `query_run_id`. Khi đó tab lấy từ `evidence.runs[]` của câu trả lời: chỉ có SQL và các dòng đã kèm theo.

### 3.6 Tab "Nguồn"

- Danh sách `message.citations` theo số `[n]`: loại, tên nguồn, đoạn trích.
- Trích dẫn tài liệu có "Mở đoạn gốc", mở `DocumentViewerPage` đúng trang. Đây là phần của `CitationPassagePanel` hiện nay, chuyển vào khung.
- Lượt không có trích dẫn thì tab tắt.

### 3.7 Câu trả lời trong luồng (ui.md §5.4)

- Mục 1 "Đang tính · N giây" thêm "Xem các bước".
- Mục 5 "Cách tính" giữ tên chỉ số, kỳ, bộ lọc và việc sửa chip. Phần SQL thành link "Xem SQL".
- Mục 6 "Cách làm" thành một dòng bấm được, mở khung. Không còn danh sách mở tại chỗ.
- Mọi mục khác giữ nguyên. Câu trả lời vẫn đủ để đọc mà không cần mở khung: số, biểu đồ, nhãn tin cậy, lưu ý.

## 4. API

Không đổi. Khung đọc:

| Route | Dùng cho | Quyền hiện có |
| --- | --- | --- |
| `GET /v1/questions/{id}/steps` | các bước của lượt đã xong (đã gọi khi mở lại hội thoại) | chỉ người hỏi |
| `GET /v1/query-runs/{id}` | số dòng, thời lượng, trạng thái | thành viên Data Space |
| `GET /v1/query-runs/{id}/sql` | SQL (ghi audit `view_sql`) | `view_detail` |
| `GET /v1/query-runs/{id}/rows` | dòng kết quả, phân trang (ghi audit `view_rows`) | chỉ người đã chạy; dòng đã che theo chính sách của họ |

Client đã có trong `lib/v1/explore.ts`: `getQueryRows` (phân trang, `readQueryRows`), `getQuerySql`. Chỉ thêm `getQueryRun`
(một dòng `api.GET('/v1/query-runs/{id}')`, kiểu `QueryRunWire` đã có).

## 5. Tệp

| Tệp | Việc |
| --- | --- |
| `features/ask/chat/TurnPanel.tsx` (mới) | khung, đầu khung, ba tab |
| `features/ask/chat/TurnQueries.tsx` (mới) | tab Dữ liệu: thẻ truy vấn, bảng dòng có "Tải thêm" |
| `features/ask/hooks/useTurnPanel.ts` (mới) | trạng thái khung, `show`, nhớ mở/đóng |
| `lib/v1/explore.ts` | thêm `getQueryRun` |
| `features/ask/AskDataPage.tsx` | đặt khung, nút đầu trang, truyền `show` xuống `Thread`; bỏ `CitationPassagePanel` |
| `features/ask/chat/StepTimeline.tsx` | thành danh sách không gập; dòng tóm tắt "Cách làm" tách ra cho luồng chat |
| `features/ask/chat/StepDetail.tsx` | bỏ `RunSql`, thêm "Xem dữ liệu" |
| `features/ask/chat/AssistantTurn.tsx`, `HowCalculated.tsx`, `blocks/ResultCard.tsx` | lối vào gọi `show`; bỏ hộp thoại SQL và phần SQL |
| `mocks/` | handler MSW cho `GET /v1/query-runs/{id}` và `/rows` của Hỏi đáp, nếu chưa có |
| `docs/design/ui.md` §5.1, §5.4, §5.5, §5.7, §5.8 | tả khung; spec này xoá khi xong |

## 6. Bất biến

1. Khung không hiện gì mà route chưa trả cho người đọc. SQL chỉ qua `/sql` (D64), dòng chỉ qua `/rows`, nên quyền và việc che số vẫn do server quyết. Khung không tự lấy lại dòng từ khối câu trả lời để lách một 404.
2. Câu trả lời trong luồng tự đủ. Khung chỉ thêm chi tiết, không giữ một con số mà câu trả lời không có.
3. Mỗi thứ có một chỗ vẽ: SQL ở tab Dữ liệu, các bước ở tab Các bước, đoạn trích ở tab Nguồn.
4. Khung không tự mở khi chưa ai bật (xem §8.1). Đóng rồi thì giữ đóng tới khi người dùng mở lại.

## 7. Kiểm thử

Dùng vitest và MSW, đặt cạnh từng tệp.

- `useTurnPanel`:
  - `show` đặt lượt, tab và mục cuộn tới;
  - lượt mới tới khi khung đang mở thì khung chuyển theo;
  - trạng thái mở/đóng được nhớ.
- `TurnPanel`:
  - lượt đang chạy: các bước tới từ sự kiện hiện ra ngay, thêm sau từng bước;
  - đầu khung đếm giây;
  - tab rỗng thì tắt;
  - Esc đóng khung và trả focus.
- `TurnQueries`:
  - các mục là các bước có `query_run_id`, không trùng, theo thứ tự;
  - "Không dùng trong câu trả lời" đúng khi không khối nào mang id đó;
  - phân trang "Tải thêm";
  - ba trường hợp 409, 410, 404 ra đúng chữ;
  - từ chối SQL ra "không có quyền";
  - lượt cũ lấy từ `evidence.runs`.
- Lối vào, mỗi lối một test:
  - nút SQL của `ResultCard`;
  - "Xem SQL" của "Cách tính";
  - trích dẫn tài liệu;
  - "Xem các bước";
  - dòng "Cách làm".
  Mỗi lối mở đúng tab và đúng mục.
- Các test hiện có của `StepTimeline`, `AssistantTurn`, `ResultCard`, `HowCalculated` và `AskDataPage` sửa theo hình mới; không bỏ ca nào chỉ vì nó khó sửa.
- Chụp màn bằng harness Playwright và MSW, ở 1440px và 1100px, lúc đang chạy và lúc đã xong.
- Gate: `make frontend-lint`, `make frontend-test`, `make deadcode`.

## 8. Cần owner quyết

1. **Khung có tự mở khi agent bắt đầu chạy không?**
   - Đề xuất: lần đầu không tự mở. Sau đó nhớ lựa chọn: ai để khung mở thì các lượt sau mở sẵn và chạy trực tiếp.
   - Lý do: phần lớn câu hỏi xong trong vài giây, nên tự mở mỗi lần là thừa.
   - Cách khác: luôn tự mở trên màn từ 1280px, như ChatGPT.
2. **Gỡ danh sách "Cách làm" mở tại chỗ** dưới câu trả lời, chỉ còn một dòng mở khung.
   - Đề xuất: gỡ. Theo quy tắc cắt nửa code, không giữ hai chỗ vẽ.
   - Giá phải trả: trên màn nhỏ, xem các bước là một lớp đè, không còn mở ngay dưới câu trả lời.
3. **Tab Tệp:** không hiện cho tới dự án 5.
   - Đề xuất: không hiện tab rỗng.

## 9. Xoá

- `features/ask/components/CitationPassagePanel.tsx`: chuyển vào tab Nguồn.
- Hộp thoại SQL của `ResultCard`.
- Phần SQL của `HowCalculated`.
- `RunSql` trong `StepDetail`.
- Trạng thái gập/mở và nút mở tại chỗ của `StepTimeline`.

Ước lượng: thêm khoảng 350 dòng code (khung 150, tab Dữ liệu 130, hook 60, client 5), bớt khoảng 150. Tổng cộng thêm khoảng 200 dòng code, chưa tính test.
