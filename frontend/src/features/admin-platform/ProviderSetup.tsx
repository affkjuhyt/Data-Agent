import { useState } from 'react';
import { Checkbox } from '../../design-system/Checkbox';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { parseNumber } from '../../lib/formatVN';
import {
  addProvider,
  listProviderModels,
  listProviderPresets,
  endpointHost,
  setProviderKey,
  type AiProvider,
  type ProviderPreset,
} from '../../lib/v1/adminPlatform';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { formatLatency } from './format';

/** A model id typed, or picked from the provider's suggestions. */
export function ModelNameInput({
  listId,
  value,
  onChange,
  models,
}: {
  listId: string;
  value: string;
  onChange: (value: string) => void;
  models: string[];
}) {
  return (
    <>
      <Input
        value={value}
        list={listId}
        onChange={(e) => onChange(e.target.value)}
        placeholder="tên model"
      />
      <datalist id={listId}>
        {models.map((id) => (
          <option key={id} value={id} />
        ))}
      </datalist>
    </>
  );
}

/*
 * Declaring a provider from a preset (D117): the vendor fills the endpoint, API style, data region
 * and suggested models, the admin pastes the key once. The key goes to the api, which stores it in
 * OpenBao; the screen only ever learns whether one is stored.
 */

export function AddProviderDialog({
  onClose,
  onAdded,
}: {
  onClose: () => void;
  onAdded: (provider: AiProvider) => void;
}) {
  const presets = useV1(['listProviderPresets'], listProviderPresets);
  const [presetId, setPresetId] = useState<string | null>(null);
  const preset = presets.data?.find((p) => p.id === presetId) ?? null;
  const [form, setForm] = useState({
    name: '',
    endpoint: '',
    region: '',
    model: '',
    key: '',
    budget: '',
    zeroRetention: false,
  });
  const [keyCleared, setKeyCleared] = useState(false);
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  // A key pasted for one vendor or host is never sent to another.
  const choose = (p: ProviderPreset) => {
    setPresetId(p.id);
    setKeyCleared(false);
    setForm((f) => ({
      ...f,
      name: p.vendor,
      endpoint: p.endpoint,
      region: p.data_region ?? '',
      model: p.models[0]?.id ?? '',
      key: '',
      zeroRetention: false,
    }));
  };
  const setEndpoint = (endpoint: string) => {
    const moved = form.key !== '' && endpointHost(endpoint) !== endpointHost(form.endpoint);
    if (moved) setKeyCleared(true);
    set(moved ? { endpoint, key: '' } : { endpoint });
  };

  const frontier = preset?.kind === 'frontier';
  const budget = parseNumber(form.budget) ?? NaN;
  const ready =
    preset !== null &&
    Boolean(form.name.trim() && form.endpoint.trim()) &&
    (!frontier || (form.key.trim() !== '' && form.region.trim() !== '' && budget > 0));

  const add = useV1Mutation(
    () =>
      addProvider({
        name: form.name.trim(),
        kind: frontier ? 'frontier' : 'local',
        api_style: preset?.api_style,
        model_name: form.model.trim(),
        endpoint: form.endpoint.trim(),
        region: form.region.trim(),
        month_budget_vnd: frontier ? Math.round(budget * 1e6) : null,
        api_key: form.key.trim() || undefined,
        zero_retention: frontier && form.zeroRetention,
      }),
    { invalidates: [['listProviders']], onSuccess: onAdded },
  );

  return (
    <Dialog
      size="md"
      open
      title="Thêm provider"
      description="Chọn hãng: endpoint, kiểu API và model gợi ý được điền sẵn. Provider mới ở trạng thái tắt."
      submitLabel="Thêm provider"
      submitting={add.pending}
      canSubmit={ready}
      error={add.error?.message ?? presets.error?.message}
      onSubmit={() => add.run()}
      onClose={onClose}
    >
      <Field label="Hãng">
        <Select
          label="Hãng"
          placeholder="Chọn hãng hoặc mô hình tại chỗ"
          options={(presets.data ?? []).map((p) => ({
            value: p.id,
            label: `${p.vendor}${p.kind === 'on_prem' ? ' · tại chỗ' : ''}`,
          }))}
          value={presetId}
          onChange={(id) => {
            const next = presets.data?.find((p) => p.id === id);
            if (next) choose(next);
          }}
        />
      </Field>
      {preset && (
        <>
          <Field label="Tên hiển thị">
            <Input value={form.name} onChange={(e) => set({ name: e.target.value })} />
          </Field>
          <Field
            label="Endpoint"
            hint={
              preset.kind === 'on_prem'
                ? 'Địa chỉ máy trong mạng nội bộ, ví dụ http://10.0.0.5:11434/v1.'
                : undefined
            }
          >
            <Input
              value={form.endpoint}
              onChange={(e) => setEndpoint(e.target.value)}
              placeholder="https://api.nhacungcap.example/v1"
            />
          </Field>
          <Field
            label={frontier ? 'Khoá API' : 'Khoá API (nếu máy chủ yêu cầu)'}
            hint={
              keyCleared
                ? 'Máy chủ đã đổi nên khoá vừa dán đã được xoá: dán khoá của máy chủ mới.'
                : 'Dán một lần; được lưu ở kho bí mật OpenBao và không bao giờ hiện lại.'
            }
          >
            <Input
              type="password"
              autoComplete="off"
              value={form.key}
              onChange={(e) => {
                setKeyCleared(false);
                set({ key: e.target.value });
              }}
              placeholder="sk-…"
            />
          </Field>
          {preset.key_url && (
            <p className="da-caption text-muted-foreground">
              Lấy khoá tại{' '}
              <a
                className="text-primary underline"
                href={preset.key_url}
                target="_blank"
                rel="noreferrer"
              >
                {new URL(preset.key_url).host}
              </a>
              .
            </p>
          )}
          <Field
            label="Model mặc định"
            hint="Danh sách thật của hãng: bấm “Kiểm tra khoá” sau khi thêm."
          >
            <ModelNameInput
              listId="provider-models"
              value={form.model}
              onChange={(model) => set({ model })}
              models={preset.models.map((m) => m.id)}
            />
          </Field>
          {frontier && (
            <>
              <Field label="Vùng dữ liệu">
                <Input value={form.region} onChange={(e) => set({ region: e.target.value })} />
              </Field>
              <Field label="Ngân sách tháng (triệu đ)">
                <Input
                  value={form.budget}
                  inputMode="decimal"
                  onChange={(e) => set({ budget: e.target.value })}
                  placeholder="10"
                />
              </Field>
              <Checkbox checked={form.zeroRetention} onChange={(v) => set({ zeroRetention: v })}>
                Đã có thoả thuận không lưu dữ liệu (zero retention) với hãng
              </Checkbox>
              <Notice tone="info">
                {preset.retention_note} Provider bên ngoài chỉ được bật sau khi AC06 (tuân thủ)
                duyệt, bởi một quản trị khác người duyệt.
              </Notice>
            </>
          )}
        </>
      )}
    </Dialog>
  );
}

/** Paste a new key; a frontier provider is switched off until approved again. */
export function ProviderKeyDialog({
  provider,
  onClose,
  onSaved,
}: {
  provider: AiProvider;
  onClose: () => void;
  onSaved: (provider: AiProvider) => void;
}) {
  const [key, setKey] = useState('');
  const save = useV1Mutation(() => setProviderKey(provider.id, key.trim()), {
    invalidates: [['listProviders'], ['listModelRoles']],
    onSuccess: onSaved,
  });
  return (
    <Dialog
      size="sm"
      open
      title={
        provider.has_api_key
          ? `Thay khoá API · ${provider.name}`
          : `Lưu khoá API · ${provider.name}`
      }
      description="Khoá được lưu ở kho bí mật OpenBao; màn này không bao giờ hiện lại khoá."
      submitLabel="Lưu khoá"
      submitting={save.pending}
      canSubmit={key.trim() !== ''}
      error={save.error?.message}
      onSubmit={() => save.run()}
      onClose={onClose}
    >
      <Field label="Khoá API">
        <Input
          type="password"
          autoComplete="off"
          value={key}
          onChange={(e) => setKey(e.target.value)}
        />
      </Field>
      {provider.kind === 'frontier' && (
        <Notice tone="warning">
          Đổi khoá của provider bên ngoài thì provider tự tắt và cần AC06 duyệt lại; vai trò đang
          dùng nó trở về mô hình tại chỗ.
        </Notice>
      )}
    </Dialog>
  );
}

/** The provider's own model list, read with the stored key: proves the key before approval. */
export function ProviderModelsDialog({
  provider,
  onClose,
}: {
  provider: AiProvider;
  onClose: () => void;
}) {
  const models = useV1(['listProviderModels', provider.id], () => listProviderModels(provider.id));
  return (
    <Dialog size="sm" open title={`Model của ${provider.name}`} onClose={onClose}>
      {models.loading && <p className="da-body-small text-muted-foreground">Đang hỏi provider…</p>}
      {models.error && <Notice tone="error">{models.error.message}</Notice>}
      {models.data && (
        <>
          <Notice tone="success">
            Khoá hợp lệ: {models.data.models.length} model, trả lời sau{' '}
            {formatLatency(models.data.latency_ms)}.
          </Notice>
          <ul className="flex max-h-[320px] flex-col gap-da-xs overflow-auto da-body-small">
            {models.data.models.map((id) => (
              <li key={id} className="da-mono text-foreground">
                {id}
              </li>
            ))}
          </ul>
        </>
      )}
    </Dialog>
  );
}
