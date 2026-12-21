# Cô lập Data Space: đường dẫn bí mật, dataset dẫn xuất, replay của policy backtest

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main fedbe6a0b. Nguồn: đợt rà soát toàn bộ code 21/12, đợt B (security).

## 1. Ý định

Sửa ba chỗ mà ranh giới Data Space hoặc policy truy cập bị vượt qua dù RLS theo org vẫn đúng:

1. Một admin của Data Space B **gọi tên được đường dẫn OpenBao của Data Space A** khi tạo connection hay source.
   Có thể dùng tài khoản DB của A, hoặc gửi một tài khoản chưa dùng sang host tuỳ ý để lấy mật khẩu.
2. **Dataset dẫn xuất không mang theo row, column và mask policy của bảng gốc.** Thành viên bị giới hạn ở bảng
   gốc thấy đủ dòng và cột ở bảng dẫn xuất.
3. **Policy backtest chạy lại SQL thô** (`sql_generated`) của mọi run, kể cả run đã bị từ chối. Nó chạy bằng tài
   khoản dịch vụ, bỏ qua row scope và các policy khác của người hỏi. Nó còn so hash với kết quả đã áp policy, nên
   số "kết quả đổi" bị sai.

Ngoài phạm vi: policy OpenBao riêng cho từng Data Space (việc vận hành, cần đổi cây đường dẫn; ghi ở §6).

## 2. Hiện trạng (main fedbe6a0b)

| Lỗi | Chỗ |
|---|---|
| `check_secret_ref` chỉ đòi đường dẫn nằm dưới `secret/tenants/<org>/` và không phải tài khoản do api tự lưu. Không kiểm Data Space. `_refuse_other_server` chỉ chặn host khác khi đường dẫn đã có nguồn dùng | [catalog/rules.py:56](../../backend/services/api/modules/catalog/rules.py), [catalog/common.py:95-139](../../backend/services/api/modules/catalog/common.py) |
| AppRole của worker đọc được `secret/data/tenants/*` (cả org). `worker_agent/query/secrets.py` chỉ kiểm prefix org | `deploy/rollout/roles/k8s_openbao/tasks/configure.yml:22` |
| `:derive` và `POST /v1/derived-tables` đăng ký dataset `scope = data_space` (mặc định). Không chép policy nào sang dataset mới, trong khi policy gắn theo `dataset_id` | [catalog/routes.py:1577-1690](../../backend/services/api/modules/catalog/routes.py), [worker_agent/derived.py](../../backend/services/worker_agent/derived.py) |
| Backtest chọn run theo cửa sổ thời gian, không lọc `status`, và replay `run.sql_generated`. Có N+1: hai truy vấn nhóm, một lookup nguồn và một lookup người dùng cho mỗi run | [policy_backtests.py:150-195](../../backend/services/worker_agent/policy_backtests.py) |

`query_run.sql_executed` đã có sẵn SQL sau khi engine áp policy, row scope và trần dòng. Đó là SQL đúng để replay.

## 3. Thiết kế

### 3.1 Đường dẫn bí mật thuộc về Data Space (mẫu: Policy / Specification gói trong một hàm)

Một hàm `allowed_secret_ref(session, principal, space, ref, host)` thay cặp `checked_ref` + `_refuse_other_server`.
Hàm đi qua ba bước, dừng ở bước đầu tiên khớp:

1. **Kiểm hình dạng như hôm nay.** Đường dẫn phải ở dưới org, mỗi đoạn hợp lệ, và không phải tài khoản do api tự lưu.
2. **Đường dẫn đã có chủ.** Nếu một source hay connection chưa xoá (`secret_ref` hoặc `writeback_secret_ref`) đang
   dùng đường dẫn này:
   - được nhận khi **mọi** chủ đó nằm trong Data Space của người gọi, **và** host trùng;
   - ngược lại trả 422 `secret_ref_other_space`.

   Chủ là connection dùng chung thì Data Space là của connection đó.
3. **Đường dẫn chưa ai dùng** (đặt tay vào OpenBao, như `demo-postgres` của seed): được nhận chỉ khi người gọi có
   năng lực `admin` (quản trị tổ chức). `admin_data` của một Data Space không đủ.

Hệ quả là admin của Data Space B không còn với tới tài khoản của A, cũng không gửi được một đường dẫn đặt tay sang
host lạ. Người gọi vẫn nhập được username/password; api tự lưu tài khoản đó vào thư mục của connection (như hôm nay).

### 3.2 Dataset dẫn xuất từ bảng có policy thì riêng tư (mẫu: Fail-closed default)

Khi worker dựng một dataset dẫn xuất (`derived.py`), nó đã biết các dataset đầu vào:

- `:derive`: `source_dataset_id`;
- SQL: các bảng mà `tables_of` đọc ra, nối với dataset.

Nếu **bất kỳ** dataset đầu vào nào có một access policy đang bật (`row`, `column` hoặc `mask`), thì dataset dẫn
xuất được đặt `scope = personal`, chỉ người tạo đọc được. Description thêm một câu nói lý do. Steward mở lại
`data_space` sau khi gắn policy cho chính dataset dẫn xuất. Hôm nay `DatasetPatch` chưa có `scope`, nên đợt này thêm
`scope: Literal["personal", "data_space"] | None`. Chỉ steward của dataset hoặc người có `admin_data` trong Data Space
được đổi, và việc đổi được ghi audit như các trường khác của PATCH.

Không chép policy sang dataset dẫn xuất, vì biểu thức row policy viết trên cột của bảng gốc. Bảng dẫn xuất có thể
đổi tên, bỏ hay gộp cột, nên một bản chép có thể không áp được, hoặc áp sai mà không ai biết.

### 3.3 Backtest replay đúng SQL đã chạy

- Chỉ chọn run `status = 'succeeded'` có `sql_executed <> ''`.
- SQL ứng viên là `sql_executed` cộng **thêm** policy đang thử. Policy row viết lại tham chiếu tới bảng của nó;
  policy column hay mask áp lên kết quả như hôm nay. Vì `sql_executed` đã có row scope, policy khác và trần dòng,
  kết quả ứng viên so được với `run.result_hash`.
- Chạy với role đã dùng (`executed_as`) khi nguồn là PostgreSQL và role đó khác tài khoản dịch vụ, như executor
  đang làm.
- Bỏ N+1:
  - nạp một lần các nguồn và dataset liên quan;
  - nạp một lần người dùng của các run;
  - nhóm và role của mỗi người hỏi được nhớ trong một dict.

## 4. File

| File | Đổi |
|---|---|
| `backend/services/api/modules/catalog/common.py` | `allowed_secret_ref` thay `checked_ref` + `_refuse_other_server`; `credentials_path` nhận `space` |
| `backend/services/api/modules/catalog/rules.py` | giữ `check_secret_ref` (bước 1) |
| các route tạo và sửa connection, source, writeback trong `catalog/routes.py` | truyền `space` |
| `backend/services/worker_agent/derived.py` | đầu vào có policy thì `scope = personal` cộng lý do |
| `backend/services/api/modules/catalog/schemas.py`, route PATCH `/v1/datasets/{id}` | `scope` đổi được bởi steward hoặc `admin_data`; `make api-types` sinh lại kiểu cho frontend |
| `backend/services/worker_agent/policy_backtests.py` | lọc run thành công, replay `sql_executed`, role `executed_as`, nạp theo lô |
| `docs/design/data.md` §11, `docs/SECURITY.md` | đường dẫn bí mật theo Data Space, dataset dẫn xuất riêng tư |

## 5. Bất biến và test

1. Một đường dẫn đang dùng ở Data Space A không bao giờ được nhận cho một connection hay source của Data Space B.
   Test integration api: 422 `secret_ref_other_space`; cùng Data Space và cùng host thì nhận.
2. Một đường dẫn chưa ai dùng chỉ được nhận khi người gọi là quản trị org. Test: admin Data Space nhận 403/422,
   quản trị org được nhận; host khác với nơi đã dùng vẫn bị từ chối.
3. Dataset dẫn xuất từ bảng có policy đang bật là `personal`. Test integration worker_agent cho cả `:derive` và SQL:
   - một thành viên khác không đọc được;
   - người tạo đọc được;
   - bảng gốc không có policy thì vẫn là `data_space`.
4. Backtest không bao giờ chạy run thất bại, bị từ chối hay hết giờ. Với run thành công, policy rỗng thì hash ứng
   viên bằng `result_hash` (đổi = 0). Test integration trên run đã có sẵn row scope.
5. Gate: `make lint`, `make type`, unit và integration của api và worker_agent.

## 6. Cần chủ sản phẩm quyết

1. **Đường dẫn chưa ai dùng**: chỉ quản trị org gọi tên được (đề xuất), hay cấm hẳn và chỉ nhận đường dẫn đã có chủ
   trong Data Space hoặc tài khoản nhập tay?
2. **Dataset dẫn xuất từ bảng có policy**: `personal` cho tới khi steward mở (đề xuất), hay từ chối dựng luôn?
3. **Policy OpenBao theo Data Space** (đọc `tenants/<org>/spaces/<space>/*` thay vì `tenants/*`): đây là lớp phòng
   thủ thứ hai thật sự, nhưng phải dời đường dẫn hiện có và đổi role của Ansible. Đề xuất: ghi vào BACKLOG, không
   làm ở đợt B.
