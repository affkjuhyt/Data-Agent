import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { AppLink } from '../../components/shell/AppLink';
import { Dialog } from '../../design-system/Dialog';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import {
  durationSeconds,
  getSourceSettings,
  listConnectors,
  patchSource,
  SSL_MODES,
  type SourceRow,
  type SslMode,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { connectorField } from './ConnectionFields';
import { doorOf } from './sourceDoors';

/*
 * The settings SourcePatch takes that a person edits here. Host, database and the account are
 * the connect flow's (they are tested before anything is read); status is the row's own actions.
 */
const AUTHORITY = [
  { value: 'level_1', label: 'Cấp 1, nguồn gốc' },
  { value: 'level_2', label: 'Cấp 2, đối chiếu được' },
  { value: 'level_3', label: 'Cấp 3, tham khảo nội bộ' },
  { value: 'reference', label: 'Tham chiếu ngoài' },
] as const;

const NUMBER = { type: 'number', inputMode: 'numeric' } as const;

const settings = z.object({
  name: z.string().trim().min(1, 'Nhập tên nguồn.').max(200, 'Tối đa 200 ký tự.'),
  // The api refuses null here (422): a source always has an authority.
  authority_level: z.enum(['level_1', 'level_2', 'level_3', 'reference']),
  freshness_minutes: z.coerce
    .number({ error: 'Nhập số phút.' })
    .int('Số phút là số nguyên.')
    .min(1, 'Ít nhất 1 phút.')
    .max(60 * 24 * 31, 'Tối đa 31 ngày.')
    .nullable(),
  query_timeout_s: z.coerce.number().int().min(5, 'Ít nhất 5 giây.').max(3600, 'Tối đa 3600 giây.'),
  max_concurrency: z.coerce.number().int().min(1, 'Ít nhất 1.').max(64, 'Tối đa 64.'),
  // Null: the source never chose one, and the driver keeps its own default.
  sslmode: z.enum(SSL_MODES).nullable(),
});
type Settings = z.output<typeof settings>;

/** The form opens on the source as it is now: nothing is sent from a guess, nothing typed is reset. */
export function SourceEditDialog({ source, onClose }: { source: SourceRow; onClose: () => void }) {
  const current = useV1(['getSourceSettings', source.id], () => getSourceSettings(source.id));
  const now = current.data;
  if (!now)
    return (
      <Dialog
        open
        title={`Sửa ${source.name}`}
        onClose={onClose}
        error={current.error ? `Không đọc được thiết lập. ${current.error.message}` : undefined}
      >
        {!current.error && <p className="text-[13px] text-muted-foreground">Đang đọc thiết lập…</p>}
      </Dialog>
    );
  const sla = durationSeconds(now.freshness_sla);
  return (
    <SettingsForm
      source={source}
      connectionId={now.connection_id ?? null}
      onClose={onClose}
      initial={{
        name: now.name,
        authority_level: now.authority_level as Settings['authority_level'],
        freshness_minutes: sla === null ? null : Math.round(sla / 60),
        query_timeout_s: now.query_timeout_s,
        max_concurrency: now.max_concurrency,
        sslmode: (now.conn_options as { sslmode?: SslMode } | null)?.sslmode ?? null,
      }}
    />
  );
}

function SettingsForm({
  source,
  connectionId,
  initial,
  onClose,
}: {
  source: SourceRow;
  connectionId: string | null;
  initial: Settings;
  onClose: () => void;
}) {
  const connectors = useV1(['listConnectors'], listConnectors);
  const tls = connectorField(
    connectors.data?.items.find((c) => c.code === source.connector),
    'sslmode',
  );
  const form = useSchemaForm(settings, initial);
  const save = useV1Mutation(
    (values: Settings) => {
      // Only what changed: a field another person edited meanwhile is not written back blind.
      const dirty = form.formState.dirtyFields;
      return patchSource(source.id, {
        ...(dirty.name && { name: values.name }),
        ...(dirty.authority_level && { authority_level: values.authority_level }),
        ...(dirty.freshness_minutes && {
          freshness_sla:
            values.freshness_minutes === null ? null : `PT${values.freshness_minutes}M`,
        }),
        ...(dirty.query_timeout_s && { query_timeout_s: values.query_timeout_s }),
        ...(dirty.max_concurrency && { max_concurrency: values.max_concurrency }),
        ...(dirty.sslmode && values.sslmode && { sslmode: values.sslmode }),
      });
    },
    { invalidates: [['listSourceRows'], ['getSource'], ['getSourceSettings']], onSuccess: onClose },
  );
  const errors = form.formState.errors;

  return (
    <Dialog
      open
      title={`Sửa ${source.name}`}
      description={
        connectionId ? (
          <>
            Máy chủ, cơ sở dữ liệu và tài khoản đổi ở{' '}
            <AppLink area="data" page="CONNECTIONS" id={connectionId} className="underline">
              kết nối của nguồn
            </AppLink>
            .
          </>
        ) : undefined
      }
      onClose={onClose}
      onSubmit={form.handleSubmit((values) => save.run(values))}
      submitLabel="Lưu"
      submitting={save.pending}
      canSubmit={form.formState.isDirty}
      error={save.error?.message}
    >
      <FormRow label="Tên" error={errors.name?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('name')} />}
      </FormRow>
      <FormRow label="Thẩm quyền" hint="Nguồn cấp cao hơn thắng khi hai nguồn lệch số.">
        {() => (
          <Controller
            control={form.control}
            name="authority_level"
            render={({ field }) => (
              <Select
                label="Thẩm quyền"
                value={field.value}
                onChange={field.onChange}
                options={[...AUTHORITY]}
              />
            )}
          />
        )}
      </FormRow>
      <FormRow
        label="Hạn làm mới (phút)"
        error={errors.freshness_minutes?.message}
        hint="Quá hạn này, số liệu từ nguồn được ghi là cũ. Để trống: không hạn."
      >
        {(field) => (
          <Input
            {...field}
            {...NUMBER}
            {...form.register('freshness_minutes', { setValueAs: (v) => (v === '' ? null : v) })}
          />
        )}
      </FormRow>
      <FormRow label="Giới hạn truy vấn (giây)" error={errors.query_timeout_s?.message}>
        {(field) => <Input {...field} {...NUMBER} {...form.register('query_timeout_s')} />}
      </FormRow>
      <FormRow label="Truy vấn song song" error={errors.max_concurrency?.message}>
        {(field) => <Input {...field} {...NUMBER} {...form.register('max_concurrency')} />}
      </FormRow>
      {doorOf(source.connector) === 'warehouse' && (
        <FormRow label="Mã hoá TLS" hint="Đổi thì nguồn về nháp và phải kiểm tra kết nối lại.">
          {() => (
            <Controller
              control={form.control}
              name="sslmode"
              render={({ field }) => (
                <Select
                  label="Mã hoá TLS"
                  placeholder="Mặc định của nguồn"
                  value={field.value}
                  onChange={field.onChange}
                  options={(tls?.options ?? []) as { value: SslMode; label: string }[]}
                />
              )}
            />
          )}
        </FormRow>
      )}
    </Dialog>
  );
}
