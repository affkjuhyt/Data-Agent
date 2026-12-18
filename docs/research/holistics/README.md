# Chức năng thiết kế Holistics

Ngày 13/12/2026. Nguồn là docs Holistics 4.0 (https://docs.holistics.io/docs/) và blog, ghi chi tiết trong [bao-cao.md](bao-cao.md), [khung-lam-viec.md](khung-lam-viec.md), [lop-du-lieu.md](lop-du-lieu.md) và [blog.md](blog.md).

## Khung

Một tenant, một thanh bên. Từ ghi chú điều hướng 16/09/2026, Reporting và Development là hai chế độ của cùng thanh: nội dung đổi, thanh không đổi. Người xem thấy dashboard được chia sẻ, mục yêu thích và tìm kiếm. Explorer thêm dataset và nút tạo. Analyst và admin có cả hai chế độ, cộng SQL editor ở đáy thanh. Mô hình, quan hệ và cây project nằm trong Development. Nguồn dữ liệu nằm ở Settings, không nằm trong cây của người xem.

Một dashboard canvas là một đối tượng, có tab bên trong (`TabLayout`), không phải nhiều sản phẩm. Quick dashboard là di sản: tài khoản tạo từ 10/02/2026 không tạo mới được.

## Lớp dữ liệu

Đường từ bảng kho đến số trên dashboard là một đường: nguồn, model (bảng hoặc câu SQL), dataset (model, quan hệ, chỉ số gọi nhau theo tên), rồi biểu đồ. Git là cùng các đối tượng đó dưới dạng file. Publish là bước làm chúng hiện ở Reporting. Không có canvas pipeline riêng. So sánh kỳ, phần trăm tổng và tính trượt là lựa chọn của compiler. Cohort là công thức ghép, không phải sản phẩm riêng.

## Báo cáo

Người xem lọc, drill và xuất từ dashboard được chia sẻ. Explore, dòng chi tiết và hỏi AI mở từ biểu đồ, không phải một màn trả lời thứ hai. Một chỉ số chưa có trong dataset là trường tạm trên báo cáo; analyst đưa nó vào lớp ngữ nghĩa. Email, Slack, Sheets, SFTP là đích xuất của cùng dashboard, không phải workspace. Embed là mục đáy thanh của admin, không phải màn người xem.

## Việc giữ và việc không thêm

Giữ một thanh, hai chế độ. Báo cáo: hỏi, dashboard đã ghim, phần của tôi, bản tin. Dữ liệu: nguồn, tệp, tài liệu, chỉ số, SQL, kỳ chốt, khám phá. SQL là cửa editor; pipeline và lineage nằm dưới cửa đó.

Không thêm AML hay AQL bên compiler đang có. Không thêm embed, white-label, Sheets, SFTP, hay một sản phẩm pipeline thứ hai. Hai đường số (lớp ngữ nghĩa đã chứng nhận và SQL thăm dò), mỗi đường một nhãn tin cậy, và người duyệt định nghĩa, giữ nguyên.
