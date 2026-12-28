# Mô hình AI: provider ngoài (GPT, Gemini, Claude, Qwen, DeepSeek…) và tại chỗ, gán vai trò lúc chạy

Trạng thái: đang làm

Ngày: 28/12/2026. Nền: main c1e046282. Chủ sở hữu đồng ý làm ngay ("cứ làm đi, tí tôi sẽ thuê API để
tích hợp thử"). Màn: Quản trị > Hệ thống > Mô hình AI (`ModelsPage`, tab Provider).

## 1. Ý định

Người quản trị khai báo một provider bằng **mẫu có sẵn** (OpenAI, Google Gemini, Anthropic Claude, Qwen
DashScope, DeepSeek, OpenRouter, Mistral, xAI, endpoint OpenAI-compatible khác, vLLM/Ollama tại chỗ), **dán
khoá API một lần**, **lấy danh sách model** và **gọi thử**, rồi **gán vai trò** của agent (planner, responder…)
cho một model của provider đó, và **trả về tại chỗ** bằng một nút. Mô hình tại chỗ LiteLLM đang phục vụ hiện
trên cùng màn, theo vai trò.

## 2. Hiện trạng (main c1e046282)

- `/v1/admin/model-providers` list/create/patch/`:approve`/`:test` (governance/routes.py); probe chỉ
  `openai_compatible`, `anthropic_messages`; khoá là `secret_ref` gõ tay (đường OpenBao), api chỉ được **đọc**
  `secret/data/tenants/+/providers/*`.
- Worker gọi **vai trò LiteLLM** (planner, responder, text_to_sql, judge, …) và đọc hồ sơ model từ `model_info`
  của `/model/info` lúc khởi động (`worker_agent/model_profile.py`). LiteLLM đọc `config.yaml` tĩnh; đổi model
  chỉ bằng redeploy (`LLM_ROLE_MODELS`). **Provider khai báo trên màn không phục vụ gì** — lỗ hổng chính.
- Không có dòng provider `on_prem` nào được seed, nên mô hình tại chỗ không hiện ở đâu.

## 3. Thiết kế

### 3.1 Cơ chế phục vụ: model management API của chính LiteLLM (D116)

LiteLLM 1.105.1 (image đã pin) có `POST /model/new`, `POST /model/delete`, `GET /model/info`; với
`STORE_MODEL_IN_DB=True` deployment lưu ở bảng `LiteLLM_ProxyModelTable` của database `litellm` (đã có
`DATABASE_URL`, đã nằm trong `postgres-backup`), `litellm_params` mã hoá bằng master key, mọi pod đồng bộ từ DB.
Router của LiteLLM lọc deployment theo `order` (`utils.get_order_filtered_deployments`): khi một deployment
của nhóm có `order`, chỉ nhóm order nhỏ nhất phục vụ, deployment không có `order` (các dòng của `config.yaml`)
bị bỏ qua. Vậy:

- **Gán** vai trò R = `POST /model/new` `{model_name: R, litellm_params: {model: "<tiền tố>/<model>", api_base,
  api_key, drop_params}, model_info: {id: "dataagent-<org>-<R>", order: 1, …hồ sơ}}`. Tên vai trò giữ nguyên,
  **worker không phải đổi tên gọi**. Gán lại = xoá rồi thêm.
- **Trả về tại chỗ** = `POST /model/delete {id}`: còn lại dòng của `config.yaml`, như trước.
- Pattern: **Adapter** (api_style → tham số LiteLLM, không rẽ nhánh theo tên hãng) + **reconcile theo trạng thái
  mong muốn**: trạng thái mong muốn là `ai_setting` khoá `model_roles` của tổ chức (`{role: {provider_id,
  model_name, assigned_by, assigned_at}}`, có version + audit qua outbox như mọi `ai_setting`, không đổi schema);
  `reconcile()` đưa LiteLLM về đúng nó và **rút** mọi vai trò mà provider không còn được phép phục vụ.

Vì sao không tự viết định tuyến: luật của chủ (dùng cơ chế của framework mở). Phương án khác đã xét:
`router_settings.model_group_alias` qua `/config/update` (ít tài liệu, áp chậm theo vòng poll), sinh lại
ConfigMap + restart (cần quyền k8s cho api, mất vài phút, không phải "lúc chạy").

### 3.2 Mẫu provider là dữ liệu

`governance/model_catalogue.json`: `providers` (vendor, kind, api_style, endpoint mặc định, link trang lấy khoá,
vùng dữ liệu, ghi chú lưu dữ liệu, model gợi ý kèm hồ sơ: cửa sổ, output, structured output, reasoning) và
`roles` (vai trò LiteLLM → tác vụ governance, mô tả tiếng Việt, `assignable`, `local_only`). Code chỉ rẽ theo
`api_style`. `GET /v1/admin/model-provider-presets` trả `providers`.

### 3.3 Khoá API

`PUT /v1/admin/model-providers/{id}/api-key {api_key}` (và `api_key` khi tạo): api ghi OpenBao tại
`secret/tenants/<org>/providers/<id>/key-<uuid7>` (mỗi lần một đường mới, như tài khoản nguồn), chỉ lưu
`secret_ref`, xoá bản khoá cũ của provider đó. Đổi `secret_ref` của provider frontier ⇒ trigger
`model_provider_reapproval` tắt và xoá duyệt (A3 đã ghi "đổi khoá thì cần duyệt lại") ⇒ reconcile rút vai trò.
View chỉ có `has_api_key`. Policy `dataagent-api-policy` thêm `create, update` trên `providers/*` và
`delete` metadata trên `providers/*` (Ansible, `k8s_openbao/tasks/configure.yml`).

### 3.4 Kiểm tra kết nối

- `GET /v1/admin/model-providers/{id}/models`: gọi `/models` của hãng (OpenAI-compatible: `data[].id`;
  Anthropic: `data[].id` + header `anthropic-version`; Gemini: `models[].name`, lọc `generateContent`). Không gửi
  prompt nên dùng được **trước khi duyệt** để kiểm tra khoá.
- `:test` thêm `google_genai` (`models/{m}:generateContent`, header `x-goog-api-key`).
- Lỗi trả `503 model_unavailable` với lý do tiếng Việt theo mã HTTP (401/403 khoá bị từ chối, 404 sai địa
  chỉ/model, 429 hết hạn mức, quá giờ, không phân giải tên, TLS…); không bao giờ kèm khoá hay thân trả lời.
- SSRF: endpoint frontier vẫn qua `_public_address` + kết nối ghim địa chỉ, không theo redirect; tại chỗ được
  nội bộ (không theo redirect).

### 3.5 Vai trò (`/v1/admin/model-roles`)

- `GET`: mỗi vai trò của catalogue: tác vụ, đang phục vụ bởi gì (tại chỗ: model nội bộ, cửa sổ, hồ sơ, đọc từ
  `/model/info` bằng master key `LITELLM_API_KEY` api đã có), vai trò đã gán (provider, model, ai gán, lúc nào),
  `drift` khi LiteLLM khác trạng thái mong muốn; `gateway: ok | no_data`.
- `PUT /{role} {provider_id, model_name, accept_data_exposure}`, `DELETE /{role}`.
- Điều kiện gán (giữ mọi guard):
  1. Provider của tổ chức, `enabled`, `status = active`, có khoá nếu là frontier.
  2. Frontier: `approved_*` có (maker-checker cũ giữ nguyên: người duyệt không bật, người bật không duyệt),
     `zero_retention`, endpoint public https; vai trò không `local_only` (BR-180: SQL, PII, embedding không bao
     giờ ra ngoài); `frontier_routing.enabled` và tác vụ của vai trò nằm trong `frontier_routing.tasks`;
     `frontier_routing.data_space_ids` rỗng (vai trò LiteLLM không theo Data Space nên không giới hạn được).
  3. **`accept_data_exposure = true`** bắt buộc khi gán frontier: màn nói rõ "vai trò này đọc dữ liệu nội bộ của
     mọi Data Space; gán cho model ngoài nghĩa là dữ liệu đó rời hệ thống, mỗi lời gọi không còn được lọc theo
     nhãn Công khai". Đây là **ngoại lệ có chủ đích của BR-180 theo lời gọi** (xem §6).
  4. Cổng LiteLLM dùng chung cho cả cài đặt: chỉ tổ chức `LLM_GATEWAY_ORG_ID` (env của api) được gán, để vai trò
     của tổ chức này không phục vụ câu hỏi của tổ chức khác.
- Rút tự động: sau khi tắt, ngừng, đổi endpoint/khoá/vùng, mất duyệt, `reconcile()` xoá deployment; lỗi gọi
  LiteLLM khi rút không chặn việc tắt (dòng hiện `drift`, bấm "Áp dụng lại").

### 3.6 Worker (hai sửa nhỏ, tên vai trò không đổi)

- `model_profile.from_model_info`: chọn dòng đang phục vụ như router của LiteLLM (order nhỏ nhất) thay vì dòng
  đầu tiên.
- Hồ sơ đọc lại sau 60 giây ở lời gọi kế tiếp (không chặn vòng lặp), nên cửa sổ/structured output của model
  mới có hiệu lực không cần khởi động lại.

### 3.7 Màn

- Tab "Provider": dialog **Thêm provider theo mẫu** (chọn hãng → điền sẵn endpoint, vùng, ghi chú; dán khoá; chọn
  model gợi ý), mỗi dòng: Khoá (đã lưu/chưa có, Thay khoá), Lấy danh sách model, Gọi thử (độ trễ, lý do lỗi).
- Tab mới "Vai trò & model" (đầu tiên): bảng vai trò — tác vụ, đang dùng (Tại chỗ · model · cửa sổ, hoặc
  provider · model), thao tác Đổi model / Về tại chỗ; dialog đổi model cảnh báo dữ liệu khi chọn frontier.

## 4. Bất biến

- Khoá không bao giờ ở response, log, prompt, receipt, sự kiện outbox; OpenBao là nơi duy nhất (cùng LiteLLM DB,
  mã hoá). Lỗi của hãng không kèm thân trả lời.
- Frontier chỉ phục vụ khi: duyệt AC06 bởi người khác người bật, zero retention, https public, công tắc tổ chức và
  tác vụ cho phép, người gán xác nhận lộ dữ liệu; vai trò local-only không bao giờ.
- Một provider mất điều kiện thì vai trò của nó bị rút ở lần reconcile kế tiếp (ngay sau thay đổi).
- Tên hãng không xuất hiện trong nhánh code; chỉ `api_style`.

## 5. Tệp

- Mới: `governance/model_catalogue.json`, `governance/vendors.py` (HTTP tới hãng: probe, list models, transport
  ghim địa chỉ — chuyển từ routes.py), `governance/gateway.py` (LiteLLM client, reconcile, routes vai trò, presets).
- Sửa: `governance/routes.py` (khoá API, list models, dùng vendors), `schemas.py`, catalogue A2/A3 (6 endpoint),
  `worker_agent/model_profile.py`, `llm.py`; deploy: `STORE_MODEL_IN_DB` (litellm-env dev+prod),
  `LLM_GATEWAY_ORG_ID` (api-env dev), policy OpenBao; frontend `ModelProviders.tsx`, `ModelServing.tsx` (mới),
  `ModelsPage.tsx`, `lib/v1/adminPlatform.ts`, mock.
- Xoá: dialog thêm provider gõ tay cũ (thay bằng dialog theo mẫu), transport trùng trong routes.py.

## 6. Còn để chủ quyết

- Gán vai trò cho frontier gửi **mọi** ngữ cảnh của vai trò (kể cả nội bộ, mật) ra ngoài; BR-180 theo lời gọi
  (chỉ ngữ cảnh Công khai) cần worker chọn alias theo nhãn ngữ cảnh (`responder` vs `responder-public`). Hiện giữ
  bằng: công tắc + danh sách tác vụ + duyệt AC06 + xác nhận rõ ràng + audit.
- Receipt `frontier_used` vẫn ghi `false` (worker `receipts.py`); `model_info.dataagent_frontier` đã có để worker
  đọc ở bước sau.
- Ngân sách tháng của provider chưa chặn lời gọi qua LiteLLM (chi phí nằm ở spend log của LiteLLM, không ở
  `model_route_decision`).
- Cổng dùng chung nhiều tổ chức: cần alias theo tổ chức ở worker.

## 7. Kiểm thử

- Integration (api, PostgreSQL thật, HTTP hãng và LiteLLM giả bằng monkeypatch): khoá ghi OpenBao giả và không
  trả về; đổi khoá tắt frontier; list models ba kiểu; gán/trả vai trò gọi đúng `/model/new`, `/model/delete`;
  từ chối frontier chưa duyệt, local-only, thiếu công tắc, thiếu xác nhận, tổ chức khác cổng; tắt provider rút vai
  trò.
- Unit: adapter api_style → litellm_params; phân loại lỗi; `from_model_info` chọn order nhỏ nhất.
- Vitest: dialog theo mẫu điền sẵn, bảng vai trò, cảnh báo frontier.
