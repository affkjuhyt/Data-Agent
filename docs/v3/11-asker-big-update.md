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

## 3. Thanh bên của người hỏi

Catalogue `AREA_RAILS` giữ nguyên (`navigation.test.ts` đọc cả danh sách). ⌘K vẫn lọc bằng `visibleRails`. Thanh trên không còn sáu khu. Khung là `ViewerSidebar`: Tìm, Hỏi, Ghim, Của tôi, Bản tin. Mở `/` vào Hỏi (`landingFor` → `/analysis/ask`). Cửa thứ hai trong cùng lượt thành một tab phía trên trang.

Ghim mở danh sách chỉ số đã chứng nhận (`DASHBOARD`). Của tôi mở phiên (`SESSIONS`). Bản tin mở `DIGEST`. Theo dõi và cảnh báo gom vào Ghim khi đang ở các trang đó.

Điện thoại (`MobileTabBar`, dưới 768px): Hỏi, Ghim, Của tôi, Bản tin. Người phụ trách thấy Hỏi, Dữ liệu, Cần bạn, Bản tin. Tab Dữ liệu mở Nguồn.

## 4. Chế độ dữ liệu

`surface` trong `AppStateContext` vẫn là `'ask' | 'prepare'`. Người có `admin_data`, `admin` hoặc `compliance` thấy hai chế độ trên đầu thanh bên: **Báo cáo** và **Dữ liệu**. Đó là Reporting và Development của Holistics 4.0 (ghi chú điều hướng 16/09/2026): một thanh, nội dung đổi theo chế độ. Dữ liệu gồm đúng các mục rail dữ liệu đang có, nhóm Kết nối / Mô hình / Duyệt: Nguồn, Tệp, Tài liệu, Chỉ số, SQL, Kỳ chốt, Khám phá và Cần bạn. Mở một trang dữ liệu (⌘K, deep link, tab điện thoại) tự chuyển sang Dữ liệu; mở Hỏi tự về Báo cáo. Đổi chế độ mà trang hiện tại không thuộc chế độ đó thì mở Nguồn hoặc Hỏi. SQL là cửa của editor; pipeline, lineage và mart nằm dưới cửa đó, không thành sản phẩm thứ hai. Không thêm AML, AQL, embed, Sheets hay SFTP. Các màn steward khác vẫn mở từ ⌘K. Không tạo route mới.

## 5. Tài liệu trên câu trả lời

`frontend/src/features/documents/DocumentViewerPage.tsx`

Khi mở từ trích dẫn (`AskDataPage` điều hướng `data` / `DOCUMENT`):

- Dòng hiệu lực đang có trên collection (chuỗi «Hiệu lực» và «bị thay thế»)
  hiện trên đầu trang xem, cạnh tiêu đề.
- Giữ «Sửa trang này» và «Sửa thông tin».
- Không thêm link sang `DocumentsPage`, `ValidityPage`, `QualityQueuePage`.

## 6. Nhận diện

Token trong `frontend/src/design-system/tokens.css` không còn nền ấm và màu teal của Figma. Nền là trường lạnh, nút là xanh thép, tiêu đề trang và con số dùng Literata, chữ giao diện dùng Be Vietnam Pro. Thanh bên dùng lớp `.da-rail` (nền mực). Số trên câu trả lời dùng `.da-metric`. Màn đăng nhập Keycloak lặp lại cùng màu và cùng chữ.

Lớp `design-system` chạy trên HeroUI 3.2.9 và `react-aria` 3.54.0 (đã kiểm npm 13/12/2026). `Button` và `Dialog` / `ConfirmDialog` bọc HeroUI; `Menu`, `Tabs`, `Select` còn trên React Aria Components 1.23 (peer của HeroUI) khi HeroUI chưa đủ separator / indicator trong jsdom. Màn hình vẫn import từ `design-system/*`, không import HeroUI trực tiếp.
