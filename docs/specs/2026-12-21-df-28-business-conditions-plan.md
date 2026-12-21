# DF-28 Hạn định nghiệp vụ — Plan thực thi

Trạng thái: đang làm

> **Cho người thực thi:** đây là checklist Native (tự làm trong phiên). Spec đi kèm:
> [`2026-12-21-df-28-business-conditions.md`](2026-12-21-df-28-business-conditions.md). Mỗi task kết thúc
> bằng một deliverable kiểm được, commit riêng, chạy test mục tiêu của phần đổi.

**Goal:** Hạn định nghiệp vụ = đối tượng lớp ngữ cảnh có tên/phiên bản, là cây điều kiện định kiểu
AND/OR/NOT, nhiều metric tham chiếu bằng `code`, biên dịch thành WHERE bằng sqlglot.

**Kiến trúc:** Composite (cây) + Interpreter (dịch sang AST sqlglot), lá tái dùng `Filter`/`_condition`;
aggregate có phiên bản như `Metric`/`MetricVersion` (maker-checker, OCC). Backend + compiler + YAML (FE pha 2).

**Tech:** Python 3.12 (ảnh service), SQLAlchemy ORM sinh từ `csdl`, Alembic, sqlglot, pytest.

## Ràng buộc toàn cục (từ spec §3)

- Không ghép chuỗi SQL: lá là điều kiện định kiểu, giá trị là literal sqlglot.
- Mọi chiều qua BR-81 (`allowed_dimensions`) + chính sách dòng; chiều bị che trong hạn định được tham chiếu
  → **gãy biên dịch** `CompileError("CONTRACT_MISMATCH"|permission)` (Đ4, khớp P07).
- OCC (bất biến 5): `version` + If-Match. Maker-checker (D22): nhập YAML để `pending_review`.
- Nguồn schema là `backend/schema/csdl/source/tab3b.md`; **sửa nguồn rồi sinh lại**, không sửa tay file sinh
  (PL-36). ORM sinh ở `backend/libs/dataagent_db/models/context.py`; DDL baseline ở `backend/alembic/sql/`.
- Tương thích ngược: giữ `metric_version.filters` nội tuyến.

## Review Focus (ca spec ngụ ý, gắn test vào task sở hữu)

1. Cây `not` có ≠1 con, hoặc `and/or` 0 con, hoặc sâu quá `MAX_CONDITION_DEPTH` → `CONTRACT_MISMATCH` (Task 2).
2. Metric trỏ `code` hạn định không có trong `Layer` (chưa chứng nhận/đã xoá) → `CONTRACT_MISMATCH`, không
   bỏ im lặng (Task 3).
3. Hạn định có chiều người hỏi bị che → gãy biên dịch (Task 3).
4. Sửa/tắt/xóa hạn định đang được tham chiếu → bị chặn, chỉ cho sửa metadata (Task 5).
5. Regen `gen_ddl`/`gen_orm` làm trôi phần PL-36 không liên quan → diff phải gói trong `context` (Task 1).

---

### Task 1: Schema — hai bảng + cột tham chiếu

**Files:**
- Modify: `backend/schema/csdl/source/tab3b.md` (D4.5 Schema context)
- Sinh lại: `backend/schema/csdl/definitions.json`, `backend/libs/dataagent_db/models/context.py`,
  `backend/alembic/sql/dataagent.sql`
- Create: `backend/alembic/versions/v3_0100_business_condition.py`

**Produces:** ORM `context.BusinessCondition`, `context.BusinessConditionVersion`; cột
`metric_version.business_condition_codes text[] default '{}'`.

- [ ] **1.1** Trong tab3b.md §D4.5, thêm `#### context.business_condition` (soi gương `context.metric`:
  `data_space_id`, `code`, `display_name`, `description`, `current_version integer`,
  `status text default 'draft'`; cột chung đủ 6; UNIQUE (data_space_id, code); CHECK status IN
  ('draft','active','retired')) và `#### context.business_condition_version` (soi gương `metric_version`
  rút gọn: `business_condition_id uuid bắt buộc FK`, `version integer bắt buộc`, `display_name text`,
  `tree jsonb bắt buộc mặc định '{}'`, `status text default 'draft'` CHECK IN
  ('draft','testing','pending_review','certified','superseded','broken'), `certified_by`, `certified_at`,
  `valid_from`, `valid_to`, `proposal_id`; cột chung id/org_id/created_at; UNIQUE (business_condition_id,
  version); FK → context.business_condition(id); chỉ mục duy nhất (business_condition_id) WHERE
  status='certified').
- [ ] **1.2** Thêm dòng `| business_condition_codes | text[], bắt buộc, mặc định '{}' | logic → context.business_condition.code |`
  vào bảng cột `context.metric_version`.
- [ ] **1.3** Sinh lại: `cd backend/schema && python -m csdl.parse_d4 && python -m csdl.gen_orm && python -m csdl.gen_ddl`.
- [ ] **1.4** `git diff --stat` — diff chỉ được chạm `definitions.json`, `models/context.py`,
  `alembic/sql/dataagent.sql`, `coverage.md`. Nếu trôi phần khác (PL-36): hoàn tác regen, thêm tay vào
  `models/context.py` đúng hai model + cột, và ghi 1 dòng trong plan rằng regen sạch bị PL-36 chặn.
- [ ] **1.5** Viết `v3_0100_business_condition.py` (`revision="v3_0100"`, `down_revision="v3_0099"`):
  UP `SET LOCAL ROLE da_owner;` CREATE hai bảng + chỉ mục + `ALTER TABLE context.metric_version ADD COLUMN
  business_condition_codes text[] NOT NULL DEFAULT '{}';` `RESET ROLE;`. DOWN thả cột + hai bảng. DDL lấy
  từ `alembic/sql/dataagent.sql` vừa sinh.
- [ ] **1.6** `make test-integration INTEGRATION_SUITES=migrate:migrate` xanh. Commit:
  `feat(context): bảng business_condition + cột metric_version.business_condition_codes (DF-28)`.

### Task 2: Compiler — cây điều kiện (thuần)

**Files:**
- Modify: `backend/services/worker_agent/semantic/compiler.py` (cạnh `Filter` L185, `_condition` L230)
- Test: `tests/unit/worker_agent/test_compiler_conditions.py` (mới)

**Interfaces — Produces:**
- `ConditionNode(op, leaf: Filter | None, children: tuple[ConditionNode,...])` — `op ∈ {"and","or","not","leaf"}`.
- `condition_of(raw: Mapping) -> ConditionNode` — dựng + kiểm; dùng `filter_of`/`check_filter` cho lá.
- `compile_condition(node, dimension, alias_for) -> exp.Expr` — `dimension(code)->Dimension` và `alias_for`
  như trong `_side`; lá → `_condition(_qualify(dim.expression, alias_for(dim)), leaf)`.
- `MAX_CONDITION_DEPTH = 6`.

- [ ] **2.1** Viết test thất bại `test_compiler_conditions.py`: `and`/`or`/`not` ra đúng `exp.And/Or/Not`;
  lá `=`/`in`/`between` ra đúng điều kiện; literal được trích dẫn (so SQL chuỗi); `not` 2 con →
  `CompileError`; `and` 0 con → lỗi; sâu > `MAX_CONDITION_DEPTH` → lỗi; op lạ → lỗi.
- [ ] **2.2** Chạy: `make test-unit UNIT_SUITES=worker_agent:worker-agent PYTEST_ARGS="tests/unit/worker_agent/test_compiler_conditions.py -n 0"` → FAIL (chưa định nghĩa).
- [ ] **2.3** Thêm `ConditionNode`, `condition_of`, `compile_condition`, `MAX_CONDITION_DEPTH`. Lá tái dùng
  `filter_of`+`check_filter`; nhánh `exp.and_/or_/not_`.
- [ ] **2.4** Chạy test → PASS. `make type-v3`, `make lint-imports` sạch.
- [ ] **2.5** Commit: `feat(compiler): cây điều kiện AND/OR/NOT trên lá định kiểu (DF-28)`.

### Task 3: Metric tham chiếu hạn định (wiring compiler)

**Files:**
- Modify: `compiler.py` — `MetricVersion` (+`business_condition_codes: tuple[str,...]=()`), `Layer`
  (+`business_conditions: dict[str, ConditionNode] = {}`), phần lắp bộ lọc trong `_side`/`one_side` (L751–768)
- Test: `tests/unit/worker_agent/test_compiler_conditions.py`

**Interfaces — Consumes:** `compile_condition` (Task 2). **Produces:** compile nối AND cây mỗi hạn định
metric trỏ; mã thiếu → `CompileError("CONTRACT_MISMATCH")`.

- [ ] **3.1** Test thất bại: metric có `business_condition_codes=("c1",)` + `Layer.business_conditions`
  chứa `c1` → WHERE có điều kiện của `c1` nối AND; mã `"c2"` không trong Layer → `CONTRACT_MISMATCH`; hạn
  định dùng chiều không có trong `layer.dimensions` → `CONTRACT_MISMATCH` (phủ Review Focus 2, 3).
- [ ] **3.2** Chạy → FAIL.
- [ ] **3.3** Thêm trường vào `MetricVersion`/`Layer`; trong vòng lắp `conditions` (sau L763), với mỗi
  `code` trong `request.metric.business_condition_codes`: tra `layer.business_conditions[code]`
  (thiếu → `CompileError`), `conditions.append(compile_condition(node, dimension, alias_for))`.
- [ ] **3.4** Chạy → PASS; `make type-v3` sạch.
- [ ] **3.5** Commit: `feat(compiler): metric trỏ hạn định bằng code, nối AND (DF-28)`.

### Task 4: loader — nạp hạn định đang hiệu lực

**Files:**
- Modify: `backend/services/worker_agent/semantic/loader.py` (cạnh nạp MetricVersion L180–214)
- Test: `tests/integration/worker_agent/` (suite loader hiện có, hoặc `test_prep.py`)

**Interfaces — Produces:** `Layer.business_conditions` = `{code: ConditionNode}` cho mỗi hạn định của Data
Space ở phiên bản đang hiệu lực (certified, else current — đúng quy tắc L191–195); `MetricVersion.business_condition_codes`
hồi điền từ cột mới.

- [ ] **4.1** Test tích hợp: seed một `business_condition` + version certified, một metric trỏ nó → Layer
  nạp đúng; version chỉ `pending_review` → không vào Layer (gãy biên dịch khi metric trỏ, phủ Review Focus 2).
- [ ] **4.2** Chạy → FAIL.
- [ ] **4.3** Nạp `ctx.BusinessConditionVersion` theo Data Space, chọn bản hiệu lực như metric, dựng
  `condition_of(v.tree)` vào `Layer.business_conditions`; set `business_condition_codes` khi dựng `MetricVersion` (L204).
- [ ] **4.4** Chạy → PASS. Commit: `feat(loader): nạp hạn định đang hiệu lực vào Layer (DF-28)`.

### Task 5: API — CRUD + maker-checker + bảo vệ phụ thuộc + YAML

**Files:**
- Create: `backend/services/api/modules/context/business_conditions.py` (route + service, soi gương route metric)
- Modify: `backend/services/api/modules/context/semantic_yaml.py` (+khối `business_conditions:` xuất/nhập)
- Modify: đăng ký route trong `modules/context/` (router hiện có)
- Test: `tests/integration/api/test_business_conditions.py` (mới), bổ sung `test_semantic_yaml*.py`

**Interfaces — Consumes:** ORM Task 1. **Produces:** route tạo nháp / tạo phiên bản / gửi duyệt / chứng nhận;
OCC If-Match; guard phụ thuộc.

- [ ] **5.1** Test: tạo → `draft`; tạo version; OCC sai `version` → 409; chứng nhận qua inbox → `certified`;
  **sửa `tree`/tắt/xóa khi đang được metric tham chiếu → 409/422, sửa `display_name` thì được** (Review Focus 4);
  roundtrip `semantic-export`→`semantic-import` để hạn định ở `pending_review`.
- [ ] **5.2** Chạy → FAIL.
- [ ] **5.3** Viết route/service dùng lại khung capability A2 + maker-checker của metric/relationship;
  guard phụ thuộc: trước khi đổi định nghĩa/tắt/xóa, đếm metric có `code` trong `business_condition_codes`
  (và — vì Đ1 hoãn lồng — không cần quét hạn định khác); thêm khối YAML.
- [ ] **5.4** Chạy → PASS; `make type-v3`, `make lint-imports`, whole-tree mypy phần api sạch.
- [ ] **5.5** `make api-types` (OpenAPI đổi). Commit: `feat(api): CRUD hạn định + xuất/nhập YAML, bảo vệ phụ thuộc (DF-28)`.

### Task 6: Dogfood YAML + đối chiếu + receipt

**Files:**
- Modify: `deploy/docker/semantic/ds-aw.yaml` (chuyển 2 filter Actual/Budget sang `business_conditions:` + `business_condition_codes`)
- Modify: nơi ghi receipt của câu trả lời (+`business_condition_version_id[]`) — xác định bằng grep `metric_version_id`
  trong `qa`/`turn/persist.py`
- Test: `make tlc-reconcile`, `test_adventureworks_reconciliation.py`

- [ ] **6.1** Thêm khối `business_conditions:` vào ds-aw.yaml (`kich_ban_thuc_te`, `kich_ban_ngan_sach`),
  đổi 2 metric sang `business_condition_codes: [...]`, bỏ `filters:` nội tuyến tương ứng (spec §8).
- [ ] **6.2** `make adventureworks` (nạp lại semantic) rồi `test_adventureworks_reconciliation.py` xanh —
  **chứng minh tương đương, không đổi số** (Review Focus: đối chiếu).
- [ ] **6.3** Thêm `business_condition_version_id[]` vào receipt + 1 test tích hợp truy được.
- [ ] **6.4** Commit: `feat(context): dogfood hạn định Actual/Budget + receipt truy phiên bản (DF-28)`.

### Task 7: Docs + đóng backlog

- [ ] **7.1** `docs/design/analytics.md`: thêm khái niệm hạn định nghiệp vụ vào mục measure/metric (3–6 dòng).
- [ ] **7.2** Xóa dòng `DF-28` trong `docs/BACKLOG.md` (§2). Cập nhật trạng thái spec → "đã làm".
- [ ] **7.3** Commit: `docs(context): hạn định nghiệp vụ vào analytics.md; đóng DF-28`.

## Sau khi làm xong

Theo [[review-after-deploy]]: push từng task khi gate xanh, deploy một lần cuối (`make deploy-local`), rồi
một đợt review toàn nhánh (`/code-review`) + sửa. FE (bộ dựng cây + ManagePage) là pha 2, không trong plan này.
