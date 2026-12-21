# AE-35: làm giàu glossary planner — alias, viết tắt, nguồn cho mỗi thuật ngữ

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main `5cf702894`. Backlog: AE-35 (agent). Tham chiếu qOntology
(`docs/research/qontology/object-model-and-rules.md`: `OmTermDO.enName/alias/abbr/source`);
[`design/agent.md`](../design/agent.md) §5. Lấy *ý tất định* (khoá khớp + nguồn), không bê mô hình ontology.

## 1. Ý định

Hôm nay planner chỉ nhận được định nghĩa một thuật ngữ khi câu hỏi **viết đúng nguyên chữ** thuật ngữ đó
(`glossary.named()` khớp cả cụm `term_norm`). Nếu người hỏi dùng **tên khác** ("khách VIP" ↔ "khách ưu tiên")
hay **viết tắt** ("ARPU", "NPL"), planner không thấy thuật ngữ → đọc theo nghĩa mô hình tự suy (đúng vấn đề
`glossary.py` được sinh ra để chặn). AE-35: mỗi thuật ngữ khai thêm **alias**, **viết tắt** và **nguồn**; planner
khớp theo mọi khoá đó và nêu **nguồn** của cách đọc trong khối ngữ cảnh.

## 2. Hiện trạng (main 5cf702894)

- Mô hình: `context.GlossaryTerm` ([models/context.py:588](../../backend/libs/dataagent_db/models/context.py)):
  `term`, `term_norm`, `definition`, `meanings` (jsonb nhiều nghĩa + `default_meaning`), `legal_basis` (nullable,
  "cơ sở pháp lý"), `status` (`pending_review`/`active`/`retired`), maker-checker. **Không có** alias/viết tắt.
- Planner đọc: [`agentic/glossary.py`](../../backend/services/worker_agent/agentic/glossary.py) — `Term`, `load()`,
  `named()` (khớp cả cụm `term_norm`, bỏ dấu/hoa thường qua `libs.language.norm`), `render()` (khối `<glossary>`),
  `readings()` (chip "cách hiểu"). `MAX_TERMS=30`, `MAX_TEXT=300`.
- Ghi: `context/routes_semantic.py` CRUD glossary (UC-07-09, §1690+), phát `glossary_term.created/changed`, qua
  duyệt (pending_review→active); `context/schemas.py` `GlossaryTermIn/View`; `semantic_yaml.py` nhập/xuất; mô tả
  đề xuất ở `inbox/describe.py`.
- FE: [`semantics/GlossaryPage.tsx`](../../frontend/src/features/semantics/GlossaryPage.tsx); chip cách hiểu ở Hỏi đáp
  ([ui.md](../design/ui.md) §5) ăn từ `readings()`.

## 3. Phạm vi

**Làm**

- Thêm **alias** (tên gọi khác) và **viết tắt** cho mỗi thuật ngữ; planner khớp câu hỏi theo `term_norm` **hoặc**
  alias **hoặc** viết tắt (whole-word, bỏ dấu/hoa thường như hiện tại).
- Nêu **nguồn** của thuật ngữ trong khối `<glossary>` planner đọc, và trong chip cách hiểu.
- Lộ các trường mới qua CRUD glossary, YAML nhập/xuất, và màn `GlossaryPage`.

**Không làm**

- Không đổi cách planner **quyết** cách đọc (vẫn là việc của planner, `prompts.PLANNER` rule 9; `glossary.py`
  docstring "Nothing here decides a reading"). Chỉ thêm khoá khớp + nguồn hiển thị.
- Không thêm luật tin cậy/receipt mới; nguồn là ngữ cảnh planner *có thể* dẫn, không phải mã tin cậy.
- Không bê quan hệ ontology (OmTerm graph), không materialize.
- Không đụng `meanings`/`default_meaning`/`UserTermPref` (BR-123 giữ nguyên).

**Không được xảy ra**

- Viết tắt khớp **trong** một từ khác ("VIP" khớp "VIPER", "NPL" khớp "NPLUS") — phải khớp nguyên token.
- Alias/viết tắt vào ngữ cảnh mà **không** qua duyệt (maker-checker: trường mới là nội dung được duyệt, tạo/sửa
  vẫn `pending_review` tới khi chủ dữ liệu duyệt — bất biến "LLM đề xuất, người chốt").
- Khối `<glossary>` phình quá cửa sổ: alias/viết tắt chỉ ảnh hưởng **khớp**, render vẫn 1 dòng/thuật ngữ + nguồn,
  giữ `MAX_TERMS`/`MAX_TEXT`.

## 4. Thiết kế

### 4.1 Mẫu

"Làm giàu bản ghi + khớp nhiều khoá chuẩn hoá": thêm cột mảng, worker chuẩn hoá khoá lúc `load`, `named()` khớp
hợp nhiều khoá, `render()` kèm nguồn. Giữ nguyên đường duyệt.

### 4.2 Dữ liệu

- `context.glossary_term` thêm `aliases text[]` và `abbreviations text[]` (server_default `'{}'`).
  **Lưu ý (PL-36):** ORM sinh từ `backend/schema` (design export → definitions.json → DDL/ORM,
  [database.md](../design/database.md)); đổi schema đi theo generator + migration alembic `backend/alembic`
  (v3_00xx kế tiếp), **không sửa tay** model sinh. Khớp theo `norm()` tính lúc `load` (danh sách ngắn), không
  thêm cột `_norm` (khác `term_norm` có sẵn — giữ nguyên).
- **Nguồn**: *đề xuất R1* dùng lại `legal_basis` (đã có, nullable) và render nhãn "nguồn/cơ sở"; không thêm cột.
  Nếu owner muốn tách "nguồn mềm" (tài liệu/chính sách/người định nghĩa) khỏi "cơ sở pháp lý" thì thêm cột
  `source text` — xem §7 QĐ1.

### 4.3 Planner (`glossary.py`)

- `Term` thêm `aliases: tuple[str,...]`, `abbreviations: tuple[str,...]`, `source: str | None`.
- `load()` đọc hai cột mới, chuẩn hoá qua `norm()`.
- `named()`: khớp khi `term_norm` **hoặc** một alias-norm **hoặc** một abbr-norm nằm nguyên token trong câu
  (giữ nguyên cách bọc `f" {..} "`).
- `render()`: dòng thuật ngữ thêm hậu tố `(nguồn: …)` khi có; nếu khớp nhờ alias/viết tắt, ghi `(câu hỏi dùng
  "ARPU")`. `readings()` chip thêm `source` của thuật ngữ (không đổi khoá `source` đang là chosen/default —
  dùng tên khác, ví dụ `term_source`, để không lẫn).

### 4.4 API + YAML + FE

- `GlossaryTermIn/View` (+ bản YAML) thêm `aliases`, `abbreviations` (+ `source` nếu QĐ1 chọn cột riêng);
  `routes_semantic` CRUD mang theo; maker-checker **không đổi**; `inbox/describe.py` nêu trường mới trong mô tả
  đề xuất. `make api-types` sinh lại `schema.ts`.
- `semantic_yaml.py` nhập/xuất mang theo; nhập vẫn để `pending_review` (như `make semantic-import` hôm nay).
- `GlossaryPage.tsx`: thêm ô nhập alias/viết tắt (chip nhiều giá trị) + nguồn; hiển thị ở panel.

## 5. Tệp (ước lượng)

| Tệp | Việc | Dòng |
| --- | --- | --- |
| `backend/schema/…` + `backend/alembic/versions/v3_00xx_*` | 2 cột mảng (qua generator + migration) | ~40 |
| `backend/libs/dataagent_db/models/context.py` | 2 cột trên `GlossaryTerm` (do generator sinh) | ~4 |
| `backend/services/worker_agent/agentic/glossary.py` | Term + load + named + render + readings | +40/−8 |
| `backend/services/api/modules/context/schemas.py` + `routes_semantic.py` + `inbox/describe.py` | trường mới + CRUD + mô tả | +30 |
| `backend/services/api/modules/context/semantic_yaml.py` | nhập/xuất trường mới | +15 |
| `frontend/src/lib/v1/{schema.ts,semanticLayer.ts}` + `features/semantics/GlossaryPage.tsx` | type + ô nhập/chip | +50 |
| test (worker glossary, api glossary, yaml round-trip, FE) | các ca §6 | ~120 |

## 6. Kiểm thử

- Worker `test_glossary` (hoặc `test_agentic_core`): `named()` khớp qua **alias** và qua **viết tắt**; whole-word
  ("VIP" không khớp trong "VIPER"); `render()` nêu nguồn và `(câu hỏi dùng "…")`; khớp nhiều khoá không nhân đôi.
- API: CRUD round-trip `aliases`/`abbreviations`(+`source`); sửa → `pending_review` (maker-checker giữ nguyên).
- YAML: xuất rồi nhập round-trip trường mới; nhập để `pending_review`.
- `make test-unit UNIT_SUITES=worker_agent:worker-agent` + `UNIT_SUITES=api:api` (hợp đồng A3 nếu đổi body),
  `make frontend-test`, `make type`, `make lint`.

## 7. Quyết định owner (đã chốt 21/12/2026)

1. **"Nguồn" = dùng lại `legal_basis`** (render nhãn "nguồn/cơ sở"), **0 cột mới**. Thêm `source` riêng để sau nếu cần. ✅
2. **Tách 2 cột** `aliases` và `abbreviations`. ✅
3. **Theo thuật ngữ** (alias/viết tắt dùng chung mọi nghĩa; nghĩa vẫn chọn như hôm nay). ✅

## 9. Plan triển khai (phase)

Một nhánh; mỗi pha tự xanh gate; đẩy từng pha, deploy một lần ở cuối.

- **Pha 1 — schema**: 2 cột mảng `aliases`/`abbreviations` trên `context.glossary_term` qua `backend/schema`
  generator → DDL/ORM; migration alembic `v3_00xx`. Gate: `make type`, migration chạy được trên cluster.
- **Pha 2 — planner**: `glossary.py` (Term + load + named khớp đa khoá whole-word + render nêu nguồn +
  readings `term_source`). Test worker. Gate: `make test-unit UNIT_SUITES=worker_agent:worker-agent`, `type-v3`.
- **Pha 3 — API + YAML**: `schemas.py`/`routes_semantic.py`/`inbox/describe.py`/`semantic_yaml.py` mang 2
  trường, maker-checker giữ nguyên; `make api-types`. Test api + yaml round-trip. Gate: `UNIT_SUITES=api:api`.
- **Pha 4 — FE**: `GlossaryPage.tsx` ô nhập alias/viết tắt (chip) + hiển thị nguồn; type `semanticLayer.ts`.
  Gate: `make frontend-lint`, `make frontend-test`.
- **Pha 5 — dọn + docs + deploy**: gộp vào `design/agent.md` §5 + `ui.md` §5, xoá spec; gates toàn phần;
  deploy một lần; (eval glossary nếu có case) — kiểm planner khớp viết tắt trên DS thật.

## 8. Xoá

Không xoá (thuần thêm). Có thể gộp cách render `legal_basis` vào nhãn "nguồn" nếu QĐ1 chọn dùng lại.

Xong spec này và được nhận xét, tôi viết plan rồi mới đụng mã; gộp phần đúng vào `design/agent.md` §5 + `ui.md`
§5 khi hoàn tất, và xoá spec này.
