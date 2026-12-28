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

### 3.1 Cơ chế phục vụ: model management API của chính LiteLLM (D117)

LiteLLM 1.105.1 (image đã pin) có `POST /model/new`, `POST /model/delete`, `GET /model/info`; với
`STORE_MODEL_IN_DB=True` deployment lưu ở bảng `LiteLLM_ProxyModelTable` của database `litellm` (đã có
`DATABASE_URL`, đã nằm trong `postgres-backup`), `litellm_params` mã hoá bằng `LITELLM_SALT_KEY` (riêng, để master
key xoay được), mọi pod đồng bộ từ DB.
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
- SSRF: **mọi** lời gọi (`vendors._call`) kiểm lại endpoint của provider (`endpoint_address`) rồi kết nối tới
  đúng địa chỉ vừa phân giải (`_PinnedHTTPConnection`/`_PinnedHTTPSConnection`, SNI và chứng chỉ theo tên), URL
  của lời gọi phải cùng scheme, host, port với endpoint; không opener urllib nên không `file:`/`ftp:`, không
  redirect. Loopback, link-local, unspecified, multicast và địa chỉ metadata (169.254.0.0/16, fd00:ec2::254,
  100.100.100.200, `metadata.google.internal`…) luôn bị chặn; frontier chỉ địa chỉ public; on_prem chỉ địa chỉ
  không public, trừ host có trong `LLM_ONPREM_HOSTS` (env của api, do người vận hành bảo đảm). Tên máy của
  on_prem còn phải là địa chỉ IP, tên một nhãn (`may-gpu`) hoặc có đuôi nội bộ (`.svc`, `.cluster.local`,
  `.internal`, `.local`; `LLM_ONPREM_SUFFIXES` thay bộ này): LiteLLM phân giải lại tên lúc phục vụ, nên một tên
  công khai trả địa chỉ riêng lúc kiểm không chứng minh gì (DNS rebinding).
- Khoá api lưu kèm `origin` (scheme://host:cổng) nó được dán cho; mỗi lần đọc khoá để gửi (thử, danh sách model,
  reconcile) so `origin` với endpoint hiện tại, lệch thì không gửi (503); khoá api lưu mà thiếu `origin` cũng không gửi (dán lại). Khoá người vận hành tự ghi vào OpenBao
  (đường gõ tay) không bắt buộc `origin`: phạm vi của nó do người vận hành giữ. `secret_ref` chỉ gồm `[A-Za-z0-9._-]` mỗi đoạn.
- Khoá gắn với máy nó được dán cho: sửa endpoint sang scheme/host/cổng khác thì on_prem mất khoá (xoá khỏi
  OpenBao, phải dán lại), frontier bị từ chối 422 (tạo provider mới, CSDL bắt frontier luôn có khoá).

### 3.5 Vai trò (`/v1/admin/model-roles`)

- `GET`: mỗi vai trò của catalogue: tác vụ, đang phục vụ bởi gì (tại chỗ: model nội bộ, cửa sổ, hồ sơ, đọc từ
  `/model/info` bằng master key `LITELLM_ADMIN_KEY`, chỉ api giữ), vai trò đã gán (provider, model, ai gán, lúc
  nào), `drift` khi LiteLLM khác trạng thái mong muốn; `gateway: ok | no_data`; `served_externally`;
  `assign_blocked_reason` khi không gán được. Tổ chức không giữ cổng chỉ thấy vai trò chạy tại chỗ hay bên ngoài,
  không thấy deployment, host hay model nào, và không bao giờ thấy deployment của tổ chức khác.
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
  4. Cổng LiteLLM dùng chung cho cả cài đặt: chỉ tổ chức `LLM_GATEWAY_ORG_ID` (env của api) được gán, và chỉ khi
     cài đặt có **một** tổ chức (`org.organization_count()`, SECURITY DEFINER vì RLS che các tổ chức khác): có tổ
     chức thứ hai thì gán trả 409, reconcile rút mọi vai trò, màn hiện lý do.
  5. Provider on_prem phải phân giải ra địa chỉ không public (hoặc nằm trong `LLM_ONPREM_HOSTS`), kiểm ở tạo, sửa,
     gán, `refusal()` và mỗi lần reconcile (phân giải lại: đổi DNS sau khi gán thì vai trò bị rút).
  6. Khoá, endpoint và tên model không được là tham chiếu bí mật của LiteLLM (`os.environ/`, `oidc/`, …: LiteLLM
     sẽ đọc biến môi trường của chính nó, kể cả master key); khoá theo bộ ký tự an toàn, tối đa 512; endpoint
     http(s), không user:pass, query hay fragment. Kiểm ở đầu vào và lại trong `deployment()`.
- Rút **fail-closed**: tắt, ngừng, đổi endpoint/khoá/vùng, mất duyệt, đổi `frontier_routing` chạy `apply_change`
  trong cùng giao dịch: bỏ vai trò không còn hợp lệ khỏi `model_roles` rồi reconcile trước commit; LiteLLM không
  rút được thì 503 và rollback, thay đổi không được lưu (khoá mới vừa ghi OpenBao bị xoá, khoá cũ giữ). Mọi
  thay đổi vai trò của một tổ chức nối tiếp nhau qua `pg_advisory_xact_lock` + `FOR UPDATE` trên `model_roles`.
- Reconcile định kỳ (`MODEL_ROLES_RECONCILE_S`, mặc định 300 s, chạy trong lifespan của api khi có
  `LITELLM_BASE_URL` + `LITELLM_ADMIN_KEY`): xoá deployment vai trò cũ hoặc lạ (id `dataagent-…`, hoặc
  `db_model` mang tên vai trò), thêm lại cái thiếu, kiểm lại mọi điều kiện kể cả địa chỉ.
- Gán frontier ghi `data_exposure_accepted {by, at, role, task, provider_id, provider_kind, data_region}` vào
  assignment, nên audit của `ai_setting` mang lời chấp nhận.

### 3.6 Worker (hai sửa nhỏ, tên vai trò không đổi)

- `model_profile.from_model_info`: chọn dòng đang phục vụ như router của LiteLLM (order nhỏ nhất) thay vì dòng
  đầu tiên.
- Hồ sơ đọc lại sau 60 giây ở lời gọi kế tiếp (không chặn vòng lặp), nên cửa sổ/structured output của model
  mới có hiệu lực không cần khởi động lại.
- Receipt `frontier_used`: mỗi lời gọi đọc header `x-litellm-model-id` (deployment đã trả lời) và đánh
  `frontier` trong `models` của turn trace theo `model_info.dataagent_frontier` của deployment đó (id
  `dataagent-…` chưa biết thì coi là bên ngoài); `frontier_used` là có lời gọi nào như vậy. Các model ngoài
  của `models.yaml` mang `dataagent_frontier: true`.
- Worker gọi LiteLLM bằng **virtual key** `LITELLM_WORKER_KEY` (`allowed_routes: llm_api_routes`, chỉ các model
  vai trò của `config.yaml`), do Ansible `roles/k8s_litellm` tạo hoặc cập nhật qua `/key/generate`/`/key/update`
  mỗi lần deploy; worker không tạo được deployment, đọc khoá hay tạo key.

### 3.7 Màn

- Tab "Provider": dialog **Thêm provider theo mẫu** (chọn hãng → điền sẵn endpoint, vùng, ghi chú; dán khoá; chọn
  model gợi ý), mỗi dòng: Khoá (đã lưu/chưa có, Thay khoá), Lấy danh sách model, Gọi thử (độ trễ, lý do lỗi).
- Tab mới "Vai trò & model" (đầu tiên): bảng vai trò — tác vụ, đang dùng (Tại chỗ · model · cửa sổ, hoặc
  provider · model), thao tác Đổi model / Về tại chỗ; dialog đổi model cảnh báo dữ liệu khi chọn frontier, hiện
  host của endpoint, hỏi lại xác nhận khi đổi provider hay model. Chưa bật frontier cho tổ chức thì ô chọn nói
  rõ "bật cho cả tổ chức" và các tác vụ cũng sẽ được dùng; trước khi ghi đọc lại chính sách và ghi kèm
  `expected_version` (khác thì 409).
- Thêm provider: đổi hãng xoá khoá đã dán và zero retention; đổi host của endpoint xoá khoá đã dán.

## 4. Bất biến

- Khoá không bao giờ ở response, log, prompt, receipt, sự kiện outbox; OpenBao là nơi duy nhất (cùng LiteLLM DB,
  mã hoá). Lỗi của hãng không kèm thân trả lời.
- Frontier chỉ phục vụ khi: duyệt AC06 bởi người khác người bật, zero retention, https public, công tắc tổ chức và
  tác vụ cho phép, người gán xác nhận lộ dữ liệu; vai trò local-only không bao giờ.
- Một provider mất điều kiện thì vai trò của nó bị rút trước khi thay đổi được lưu; không rút được thì thay đổi
  không được lưu (503). Reconcile định kỳ dọn mọi deployment vai trò không mong muốn.
- Provider on_prem không bao giờ là địa chỉ public ngoài `LLM_ONPREM_HOSTS`; không lời gọi nào tới loopback,
  link-local hay metadata.
- Không chuỗi nào từ người dùng tới LiteLLM là tham chiếu bí mật của nó.
- Vai trò chỉ được gán khi cài đặt có một tổ chức; tổ chức khác không thấy deployment của tổ chức gán.
- Master key chỉ LiteLLM và api giữ; worker có virtual key chỉ gọi suy luận.
- Receipt ghi `frontier_used` khi model ngoài tổ chức trả lời.
- Tên hãng không xuất hiện trong nhánh code; chỉ `api_style`.

### 4.1 Mối đe doạ còn lại và chốt chặn

- **DNS rebinding lúc phục vụ**: api kiểm và ghim địa chỉ ở mỗi lời gọi của chính nó, nhưng LiteLLM tự phân giải
  `api_base` ở mỗi lời gọi suy luận. Reconcile phân giải lại định kỳ và rút vai trò, nhưng giữa hai lần reconcile
  một tên đổi bản ghi vẫn đi được. Chốt chặn lúc phục vụ ở production là **egress proxy có allow-list** cho pod
  `litellm` (NetworkPolicy chỉ mở tới proxy và GPU host; proxy chỉ cho các host của provider đã duyệt). Dev không
  có proxy: chỉ một tổ chức, mạng LAN.
- **LiteLLM trên LAN**: dev Service là ClusterIP (NodePort cũ để lộ `/model/new`, `/key/*`); muốn gọi từ máy thì
  `kubectl port-forward`. LiteLLM bản miễn phí không có `allowed_ips` nên không chặn route quản trị theo nguồn được.
- **Master key cũ**: bản cài trước đây mã hoá `litellm_params` bằng master key; đặt `vault_litellm_salt_key` bằng
  master key cũ, hoặc gán lại các vai trò một lần.

## 5. Tệp

- Mới: `governance/model_catalogue.json`, `governance/vendors.py` (HTTP tới hãng: probe, list models, transport
  ghim địa chỉ — chuyển từ routes.py), `governance/gateway.py` (LiteLLM client, reconcile, routes vai trò, presets).
- Sửa: `governance/routes.py` (khoá API, list models, dùng vendors), `schemas.py`, catalogue A2/A3 (6 endpoint),
  `worker_agent/model_profile.py`, `llm.py`; deploy: `STORE_MODEL_IN_DB` (litellm-env dev+prod),
  `LLM_GATEWAY_ORG_ID` + `LLM_ONPREM_HOSTS` (api-env), policy OpenBao, `LITELLM_ADMIN_KEY`/`LITELLM_WORKER_KEY`/
  `LITELLM_SALT_KEY` (`create-secrets.sh`, `secrets.yml`), `roles/k8s_litellm` (virtual key), Service LiteLLM dev
  ClusterIP, routine `org.organization_count()` + migration v3_0113; worker `receipts.py`, `turn_trace.py`; frontend `ModelProviders.tsx`, `ModelServing.tsx` (mới),
  `ModelsPage.tsx`, `lib/v1/adminPlatform.ts`, mock.
- Xoá: dialog thêm provider gõ tay cũ (thay bằng dialog theo mẫu), transport trùng trong routes.py.

## 6. Còn để chủ quyết

- **CHỦ QUYẾT (chưa làm)**: gán vai trò cho frontier gửi **mọi** ngữ cảnh của vai trò (kể cả nội bộ, mật) ra
  ngoài; BR-180 theo lời gọi (chỉ ngữ cảnh Công khai) cần worker chọn alias theo nhãn ngữ cảnh (`responder` vs
  `responder-public`). Hiện giữ bằng: công tắc + danh sách tác vụ + duyệt AC06 + xác nhận rõ ràng có ghi kiểm toán
  (`data_exposure_accepted`) + receipt `frontier_used`. Không tự làm định tuyến theo nhãn khi chủ chưa quyết.
- Ngân sách tháng của provider chưa chặn lời gọi qua LiteLLM (chi phí nằm ở spend log của LiteLLM, không ở
  `model_route_decision`).
- Cổng dùng chung nhiều tổ chức: hiện từ chối gán khi có hơn một tổ chức; cho phép thì cần alias theo tổ chức
  ở worker.

## 7. Kiểm thử

- Integration (api, PostgreSQL thật, HTTP hãng và LiteLLM giả bằng monkeypatch): khoá ghi OpenBao giả và không
  trả về; đổi khoá tắt frontier; list models ba kiểu; gán/trả vai trò gọi đúng `/model/new`, `/model/delete`;
  từ chối frontier chưa duyệt, local-only, thiếu công tắc, thiếu xác nhận, tổ chức khác cổng; tắt provider rút vai
  trò.
- Integration thêm: API công khai khai báo on_prem bị từ chối ở tạo, sửa, gán và rút khi DNS đổi; nhiều tổ chức
  thì 409 và rút; LiteLLM không rút được thì 503 và không lưu; reconcile định kỳ xoá dòng cũ; tổ chức không giữ
  cổng chỉ thấy nơi chạy; audit có lời chấp nhận; `expected_version` cũ thì 409; khoá/model là tham chiếu bí mật
  thì 422; migration `organization_count`.
- Unit: adapter api_style → litellm_params; phân loại lỗi; `from_model_info` chọn order nhỏ nhất; property
  (hypothesis): địa chỉ cấm/riêng/public, hình dạng URL, tham chiếu bí mật, bộ ký tự khoá, mỗi lời gọi kiểm lại
  endpoint; receipt `frontier_used` theo deployment đã trả lời; mọi vai trò gán được nằm trong virtual key.
- Vitest: dialog theo mẫu điền sẵn, bảng vai trò, cảnh báo frontier, host endpoint, xác nhận hỏi lại khi đổi
  model, bật frontier cho tổ chức chỉ khi chọn rõ và theo version, lý do không gán được, khoá bị xoá khi đổi hãng
  hoặc host.
