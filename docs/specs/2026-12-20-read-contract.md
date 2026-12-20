# Hợp đồng đọc: câu trả lời đúng kỳ, đúng phạm vi, đúng cách chia mà câu hỏi nêu

Trạng thái: đang làm

Ngày: 20/12/2026. Chủ sản phẩm duyệt ngày 20/12, theo cả ba đề xuất ở §9. Bước 0 (scorer) xong ở 1075f9bf:
DS-TLC 47 → 52/60 chấm lại. Bước 1 và 2 trên nhánh `feat/read-contract`. Từ agent-eval trên main bf447f2a (Qwen3.6-35B-A3B): DS-AW 60/61, DS-TLC 47/60.

## 1. Vì sao có spec này

Đến nay mỗi câu eval trượt được vá ở đúng bước làm sai: planner, `check_args`, replan, review. Trong
`agentic/` có 8 guard `_check_*`/`_known_*`, 102 chú thích dẫn tên một lần eval, 23 commit về kỳ kể từ
25/11. Lỗi cùng loại vẫn quay lại ở bước khác, vì không có chỗ nào kiểm điều câu trả lời phải giữ.

Kỳ câu hỏi nêu đã được đọc bằng code, theo lịch của Data Space (`ToolContext.period`,
`turn/prepare.py`), nhưng chỉ được đưa cho planner làm gợi ý (`turn/planner.py`). Không chỗ nào so nó
với kỳ mà lần đọc dùng cho câu trả lời thật sự đã đọc.

## 2. Phân loại 14 câu trượt (13 DS-TLC + 1 DS-AW)

| Nhóm | Câu | Số câu | Nguyên nhân gốc |
| --- | --- | --- | --- |
| A. Câu trả lời lệch phạm vi câu hỏi mà vẫn mang tên phạm vi đó | AW "Doanh thu Internet theo quý năm 2013"; TLC "Mã giá cước 99…"; "Doanh thu… tài xế có mã 1024…"; "Chỉ lấy Manhattan và Brooklyn" | 4 | Kỳ năm 2013 bị đổi thành bộ lọc `nam_tai_chinh = 2013` và mất grain; bộ lọc mã 99 bị `check_args` bỏ, rồi đếm cả quý; bộ lọc 1024 ra số rỗng, planner bỏ lọc rồi trả tổng tháng dưới tên "tài xế 1024"; câu hỏi tiếp mất cách chia theo quận và cộng hai quận lại |
| B. Câu trả lời đúng, scorer chấm sai | "Số chuyến taxi xanh theo cách gọi xe"; "Trip type 1 và 2…"; "Số chuyến… theo tháng trong quý 1"; "Ngày nào trong tháng 3…"; "Tỷ trọng chuyến thanh toán bằng thẻ" | 5 | Thành viên `null` so với nhãn "(trống)"; kỳ "2024-01" so với "Tháng 1/2024"; ngày "2024-03-09" so với "09/03/2024"; các số phụ đi kèm (tổng, số chuyến thẻ) làm lệch phép đếm số |
| C. Số dẫn xuất không thành một figure | "Vì sao doanh thu… tháng 3 khác tháng 2"; "…thay đổi bao nhiêu phần trăm…" | 2 | Mức chênh 17.088.580,05 và −18,28% có trong lời trả lời nhưng không có trong `answer.figures` (việc đã mở từ 12/12) |
| D. SQL thăm dò không thống nhất | "Tương quan quãng đường và tip"; "Doanh thu theo khu trả khách" | 2 | Chỉ 1/6 cách viết SQL ra cùng kết quả nên agent hỏi lại; mô hình ngữ nghĩa không có chiều khu trả khách |
| E. Responder để trống lời trả lời | "Giờ nào trong ngày đón nhiều khách…" (thêm câu Manhattan/Brooklyn của nhóm A) | 1 | `write_answer` trả văn bản rỗng trên 24 dòng dữ liệu |

Spec này lo **nhóm A**. Nhóm B là lỗi đo lường, phải sửa trước (§7) để đo được tác dụng của spec. Nhóm C,
D, E là việc riêng, đánh giá sau.

Một hợp đồng chỉ có kỳ thì chỉ phủ 1/4 câu của nhóm A. Ba câu còn lại lệch bộ lọc hoặc cách chia. Vì vậy
hợp đồng gồm cả ba thứ.

## 3. Bất biến

> Câu trả lời chỉ được đưa một con số dưới tên một phạm vi (kỳ, giá trị lọc, cách chia) khi lần đọc ra
> con số đó đã đọc đúng phạm vi ấy. Mỗi chỗ khác phạm vi câu hỏi nêu, lần đọc phải tự khai lý do.

Bất biến 16 (hợp đồng đầu ra trước khi chạy, `docs/PRODUCT.md` §9) được cụ thể hoá cho phạm vi.
Bất biến 14 (nhãn tin cậy) không đổi.

## 4. Thiết kế

Mẫu thiết kế: **Design by Contract**, cụ thể là một hậu điều kiện (postcondition) kiểm ở một cổng duy
nhất. Cổng đặt trước khi soạn câu trả lời, không đặt trong từng bước tạo ra tham số.

### 4.1 `ReadContract`: điều câu hỏi nêu, đọc bằng code

Module mới `agentic/read_contract.py` (thuần, không DB hay model). Mọi thứ trong hợp đồng đều lấy từ các bộ đọc đã có, không thêm bộ
đọc mới.

| Trường | Lấy từ | Ghi chú |
| --- | --- | --- |
| `period` | `ToolContext.period` (`find_period`, lịch của Data Space) | Câu hỏi tiếp không nêu kỳ thì lấy kỳ trong slots của lượt trước (`understand/slots`) |
| `fiscal` | `find_period` đọc được từ "tài chính" | Chỉ khi câu hỏi có chữ đó thì bộ lọc năm/quý tài chính mới thay được kỳ |
| `grain` | `understand/grain.find_grain` ("theo quý", "theo tháng") | |
| `members` | Thành viên đã nêu và được kế hoạch khai lần đầu (`filters` của bước `query_metric` đầu tiên) | Không dùng gợi ý `<members>` làm hợp đồng, vì nó có thể trùng chữ tình cờ |
| `cut` | Cách chia của lượt trước, khi câu hỏi tiếp chỉ đổi bộ lọc (slots, §8.2 của agent.md) | |

### 4.2 Cổng kiểm: `read_contract.check(contract, readings)`

- Chạy trong `turn/compose._read_contract`, ngay sau các kiểm tra của `present_gate.before_write`, trước
  `write_answer`, trên mọi dataset có `reading` của lượt. Hợp đồng đạt khi một lần đọc thoả trọn nó; các lần
  đọc khác có thể là thứ nó được tính từ hoặc so với.
- Mỗi dataset đã có `reading` đã chuẩn hoá: `period`, `filters`, `cuts`, `time_cuts`.
- So từng trường của hợp đồng với `reading` và tìm chỗ lệch.

Kết quả của cổng:

| Kết quả | Khi nào | Lượt làm gì |
| --- | --- | --- |
| khớp | Mọi trường khớp, hoặc chỗ lệch đã có lý do khai sẵn (§4.3) | Soạn như hôm nay |
| lệch, còn lượt replan | Lần đầu thấy lệch | Replan một lần, kèm một dòng nói rõ lệch ở đâu, như các guard hiện có |
| lệch, hết lượt | Replan rồi vẫn lệch | Câu trả lời nói rõ phạm vi đã đọc ("số này là của năm tài chính 2013, không phải năm 2013") hoặc nói không có dữ liệu cho giá trị đã nêu. Không bao giờ dùng tên phạm vi câu hỏi |

### 4.3 Các trường hợp được phép lệch (đọc từ `reading`, không đọc từ chữ)

| Trường hợp | Nhận ra bằng |
| --- | --- |
| Kỳ làm gốc so sánh | `compare_period` / `compare_to` của chính lần đọc |
| Kỳ của câu hỏi tiếp | Hợp đồng đã lấy kỳ từ slots (§4.1) |
| Chỉ số thời điểm (tồn kho "cuối tháng 12") | Lần đọc là một ngày nằm trong `period` của hợp đồng |
| Kỳ cuốn chiếu ("12 tháng gần nhất") | `find_period` đã ra khoảng đó, nên vẫn là khớp |
| Lần đọc phụ (độ phủ, tra cứu thành viên, dữ liệu cho `run_python`) | Dataset không được câu trả lời dùng thì không kiểm |
| SQL thăm dò không có `reading` | Như `reconciled.py` hôm nay: coi là đã viết cho kỳ của câu hỏi; bộ lọc và cách chia chưa kiểm (giới hạn, §8) |

### 4.4 Bản sửa truy vấn đã duyệt (b828eb43) vẫn giữ

Lời từ chối ở tool là chuyện khác: tool không được bỏ qua một tham số đã nhận. Khi có cổng này, lời từ
chối không cần nói tới năm tài chính nữa. Dòng "cố định kỳ FY2013" từng kéo planner đặt tên bước theo năm
tài chính; nó sẽ thành "truy vấn này không đổi được kỳ".

## 5. Ảnh hưởng tới các dạng câu hỏi khác

| Dạng | Hôm nay | Sau spec |
| --- | --- | --- |
| Một chỉ số, một kỳ | Đúng | Không đổi (khớp) |
| So sánh hai kỳ | Đúng | Không đổi: kỳ gốc có `compare_period` |
| Câu hỏi tiếp | Có lúc mất cách chia (Manhattan/Brooklyn) | Kiểm cách chia từ slots |
| Năm/quý tài chính hỏi rõ | Đúng | Không đổi: `fiscal` cho phép bộ lọc tài chính |
| Năm/quý dương lịch | Có lúc bị đổi sang tài chính | Bị chặn ở cổng |
| Tồn kho cuối kỳ | Đúng | Không đổi: một ngày trong kỳ |
| Tài liệu, dự báo, SQL thăm dò | Không có `reading` đầy đủ | Không đổi, chỉ kiểm kỳ khi có |
| Giá trị không có trong dữ liệu (tài xế 1024) | Trả tổng dưới tên giá trị | Nói không có dữ liệu cho giá trị đó |

Rủi ro chính: hợp đồng đọc sai thì chặn nhầm một câu đang đúng. Để giảm rủi ro, hợp đồng chỉ chứa thứ đã
được đọc chắc chắn (kỳ bằng `find_period`, thành viên bằng bộ lọc kế hoạch tự khai). Ở cuối lượt, cổng
nói rõ phạm vi đã đọc chứ không từ chối trả lời.

## 6. Tệp và số dòng

| Tệp | Thay đổi |
| --- | --- |
| `agentic/read_contract.py` (mới) | `ReadContract`, `derive`, `check`, `said`, `feedback` (176 dòng) |
| `agentic/turn/compose.py` | `_read_contract`: replan một lần, rồi ghi phạm vi đã đọc vào `s.notes` (caveat) |
| `agentic/turn/grounding.py` | `_departures(s)`: hợp đồng của lượt, câu hỏi tiếp nhận ra từ chỉ số lượt trước |
| `agentic/turn/planning.py` | `_declare`: bộ lọc của lần đọc chỉ số đầu tiên, giữ trước khi `check_args` sửa |
| `agentic/turn/state.py`, `prepare.py` | `previous` (object slots), `declared`, `contract_rechecked` |
| `sqlgen/verified.py` | Lời từ chối trung tính (§4.4) |
| `agentic/turn/planning.py` | Xoá đoạn giữ kỳ sau `check_args` (dòng 93-97): cổng đã làm việc đó ở một chỗ |
| `docs/design/agent.md` | Mục mới "Hợp đồng đọc"; spec này bị xoá khi xong |

Có thể xoá thêm, chỉ khi có bằng chứng (§2 của CLAUDE.md: chạy eval cả hai bộ trước và sau): các nhánh
trong `_check_cut`, `_check_named` giờ đã do cổng lo. Từng cái được xét riêng; không cái nào bị xoá trước
khi có eval.

Ước tính: +170 dòng, trong đó khoảng 60 dòng test; −20 đến −80 dòng tuỳ số guard được xoá. Mục tiêu giảm
một nửa (§8b) chỉ đạt được nếu cổng thay được các guard; spec này không hứa điều đó.

## 7. Thứ tự làm

0. **Sửa scorer (nhóm B) trước, thành commit riêng.** Thành viên `null` khớp "(trống)". Kỳ và ngày so sau
   khi chuẩn hoá cách viết (`2024-01` ↔ "Tháng 1/2024", `2024-03-09` ↔ "09/03/2024"). Một mục có một giá
   trị thì đạt khi một figure khớp, không đòi đúng số figure. Chấm lại kết quả có sẵn bằng scorer mới
   (không hỏi lại) để có mốc mới. Nếu không làm bước này, mỗi lần đo đều nhầm 5/60.
1. `ReadContract` + `check`, test unit thuần trên `reading`: năm dương lịch so với bộ lọc tài chính, so
   sánh hai kỳ, câu hỏi tiếp, tồn kho cuối kỳ, bộ lọc bị bỏ.
2. Nối vào `compose.py`, test integration trên một lượt giả: lệch, replan, khớp; lệch hai lần, nói rõ
   phạm vi.
3. Agent-eval DS-AW và DS-TLC, so với mốc của bước 0. Đạt khi nhóm A không còn câu nào và không câu nào
   đang đúng bị trượt.
4. Xét xoá guard (§6), mỗi cái một eval.

## 8. Giới hạn

- SQL thăm dò chỉ được kiểm kỳ; bộ lọc và cách chia của nó chưa có `reading` chuẩn hoá.
- Giá trị câu hỏi nêu mà kế hoạch không bao giờ khai (planner bỏ sót ngay từ đầu) thì không vào hợp đồng.
  Gợi ý `<members>` giữ vai trò như hôm nay.
- Nhóm C, D, E không thuộc spec này.

## 9. Cần chủ sản phẩm quyết

1. Lệch hai lần thì **nói rõ phạm vi đã đọc và vẫn đưa số** (đề xuất) hay **không đưa số**?
2. Bước 0 (sửa scorer) làm trước như một commit riêng (đề xuất), hay gộp vào spec này?
3. Thành viên trong hợp đồng chỉ lấy từ bộ lọc kế hoạch tự khai (đề xuất, ít chặn nhầm) hay lấy cả gợi ý
   `<members>` (phủ được nhiều hơn, dễ chặn nhầm khi chữ trùng tình cờ)?
