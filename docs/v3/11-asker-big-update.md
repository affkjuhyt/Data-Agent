# 11. Bản cập nhật người hỏi

Ngày 13/12/2026. Thay nửa «người hỏi» của `01-agent-core-and-ui.md` §5.3 và §5.4.
Người phụ trách dữ liệu và agent giữ các màn hiện có. Tài liệu này chỉ nói chỗ sửa
để người hỏi thấy số trước và ít cửa hơn.

Khuôn lấy từ ba sản phẩm đang chạy năm 2026:

- BigQuery Conversational Analytics (tài liệu 10/12/2026): câu trả lời là đoạn tóm tắt,
  bảng và biểu đồ. «Show thinking» và «How was this calculated?» là hai phần đóng.
  SQL mở được sang editor. Cuối lượt có câu hỏi tiếp và tải PDF/CSV.
- Microsoft Fabric data agent (Learn, cập nhật 10–11/12/2026): số và biểu đồ trong
  hội thoại. Các bước và câu SQL nằm trong dropdown. «View response details» mở
  biên nhận (bước, dữ liệu, query). Nút thích / không thích gắn trên câu trả lời.
- Holistics AI (docs 4.0, blog 21/05/2026): hỏi không rõ thì hỏi lại trước khi chạy.
  Công thức chỉ số đọc được đứng trước SQL. Biểu đồ bấm để lọc ngay trong hội thoại.
  Câu hỏi tiếp nối việc vừa trả lời.

## 1. Một lượt trả lời

Thứ tự vẽ trong `frontend/src/features/ask/chat/AssistantTurn.tsx`.
Hôm nay dòng 123 vẽ `StepTimeline` cả lượt khi `running`, và dòng 172 mới vẽ
timeline sau khối trả lời. Nhãn tin cậy ở dòng 174, sau timeline.

Thứ tự mới, trên xuống:

1. Khối số và biểu đồ (`AnswerBlocks`), ngay khi block đầu tiên tới, kể cả khi `running`.
2. Một dòng trạng thái khi chưa có block: chữ «Đang tính · N giây». Không mở danh sách bước.
3. Nhãn tin cậy (`StatusDot`, `data-testid="trust-label"`) cùng hàng với số, trong
   `frontend/src/features/ask/chat/blocks/MetricCards.tsx`, cạnh `da-heading-3`.
4. Một câu «Vì sao» (`DecompositionCard`) và trích dẫn đang có trong `AnswerBlocks`.
5. Nút «Cách tính», đóng mặc định. Bên trong: tên chỉ số, kỳ, bộ lọc, rồi SQL.
   SQL lấy từ chỗ `ResultCard` đang ghi «SQL đã chạy».
6. `StepTimeline` đóng mặc định. Tiêu đề «Cách làm · N bước». Bỏ chữ «Đang suy luận»
   ở `StepTimeline.tsx` dòng 105.
7. Tối đa 3 nút «Hỏi tiếp» (đoạn đã có ở dòng 195).
8. `TurnFooter`: biên nhận mở `ReceiptDrawer` như hôm nay. Bỏ nút «Mở studio / kịch bản»
   (dòng 183–192) khỏi lượt của người hỏi. «Lưu vào phiên» giữ.

Khi `running` và chưa có block, article chỉ chứa dòng trạng thái. Khi đã có block,
article chứa số. Timeline không bao giờ là khối duy nhất.

Sửa test cho khớp:

- `frontend/src/features/ask/chat/AssistantTurn.test.tsx` (đang tìm «Đang suy luận»)
- `frontend/src/features/ask/chat/StepTimeline.test.tsx` (đang tìm «Đang suy luận» và
  «Đã thực hiện N bước»)

## 2. Ô hỏi

`frontend/src/features/ask/chat/ChatComposer.tsx`

- Giữ `@` cho chỉ số và chiều.
- Thêm hai chế độ trên ô, đúng chỗ BigQuery đặt Fast / Thinking:
  «Nhanh» (mặc định) và «Kỹ». Gửi kèm câu hỏi. Nếu API chưa có trường này,
  gửi trong body hiện có của `POST /v1/questions` một trường optional và để
  worker bỏ qua cho đến khi có hành vi riêng. Không chặn lượt hỏi vì trường mới.
- Câu làm rõ (`ClarificationCard`) giữ. Nó phải hiện trước khi có số, không sau timeline.

## 3. Thanh của người hỏi

`frontend/src/constants.ts`, `AREA_RAILS`. Danh sách id giữ nguyên
(`navigation.test.ts` đọc cả catalogue). `visibleRails(area, surface)` lọc lúc vẽ
trong `AppShell` và trong ⌘K. `surface` là tên trong `AppStateContext`
(`'ask' | 'prepare'`), vì `workspace` đã là Data Space.

`analysis` của người hỏi chỉ còn bốn mục:

- `ASK` Hỏi đáp
- `SESSIONS` Phiên làm việc
- `WATCH` Theo dõi
- `DIGEST` Bản tin

Bỏ khỏi rail này, chuyển vào nhóm steward ở mục 4:

- `DASHBOARD`, `EXPLORE`, `FORECAST`
- `ALERTS` (cảnh báo mở bằng id từ Theo dõi hoặc thông báo, không còn mục rail)
- `REPORTS` (lịch gửi mở từ phiên, nút «Lên lịch gửi»)

`frontend/src/features/analysis/AnalysisPage.tsx`: trang Phân tích bỏ năm `LinkCard`
(Dashboard, Khám phá kéo thả, Hỏi bằng lời, Notebook, Báo cáo định kỳ).
Thay bằng ô hỏi đang có (`AskBar`) và danh sách phiên gần đây. Nút chính là «Hỏi».

`frontend/src/features/home/HomePage.tsx`: giữ ô «Câu hỏi» và nút «Hỏi»,
thẻ số đang theo dõi, cột «Cần bạn quyết định».
Gỡ khối «Độ sẵn sàng của dữ liệu» và nút «Quản lý kết nối» khỏi trang này.
Hai khối đó chuyển sang `frontend/src/features/data/DataPage.tsx`.

`frontend/src/components/shell/MobileTabBar.tsx`: bốn tab giữ
Trang chủ, Cần bạn, Hỏi, và thêm Bản tin thay cho Agents
với người không có quyền steward. Người có quyền steward vẫn thấy Agents.

## 4. Chế độ người phụ trách

Thêm `workspace: 'ask' | 'prepare'` trong `frontend/src/AppStateContext.tsx`.
`frontend/src/components/shell/AppTopBar.tsx` vẽ một `Segmented`
(component `frontend/src/design-system/Segmented.tsx`, hai nhãn «Hỏi» và «Chuẩn bị»)
chỉ khi người dùng có một trong các quyền `admin_data`, `admin`, `compliance`.
Người chỉ có `ask` không thấy control, và `workspace` luôn là `ask`.

`AREA_RAILS` khi `workspace === 'prepare'`:

- `data`: giữ Nguồn, Tải tệp, Bộ sưu tập, và thêm SQL, Chỉ số, Kỳ chốt
  (đang nằm ở landing `DataPage`, đưa lên rail).
- `agents`: chỉ `TEAM` Đội agent và `RUNS` Lượt chạy.
  `EVALUATE`, `ORCHESTRATION`, `OPERATIONS`, `SKILLS`, `SKILL_SUGGESTIONS`,
  `SKILL_VERSIONS`, `TOOLS` bỏ khỏi rail. Mở từ hàng của Đội agent
  (`AgentTeamPage`) và từ menu của một lượt chạy (`RunDetailPage`).
- `admin`: giữ như `constants.ts` hiện tại.

Không tạo route mới. Không đổi API ngoài trường optional ở mục 2.

## 5. Tài liệu trên câu trả lời

`frontend/src/features/documents/DocumentViewerPage.tsx`

Khi mở từ trích dẫn (`AskDataPage` điều hướng `data` / `DOCUMENT`):

- Dòng hiệu lực đang có trên collection (chuỗi «Hiệu lực» và «bị thay thế»)
  hiện trên đầu trang xem, cạnh tiêu đề.
- Giữ «Sửa trang này» và «Sửa thông tin».
- Không thêm link sang `DocumentsPage`, `ValidityPage`, `QualityQueuePage`.

## 6. Việc không làm trong bản này

- Không thêm thư viện UI. Giữ React 19, Tailwind 4, React Aria Components.
  Nâng `react-aria-components` từ 1.22.1 lên 1.23.0 trong `frontend/package.json`.
- Không đổi token màu trong `frontend/src/design-system/tokens.css`.
- Không đổi `Button.tsx`. Một nút `kind="primary"` mỗi vùng, như comment đầu file.
- Không xoá màn steward. Chỉ bỏ chúng khỏi rail của người hỏi.
- Không đánh dấu RG-04 / RG-07 là xong.
