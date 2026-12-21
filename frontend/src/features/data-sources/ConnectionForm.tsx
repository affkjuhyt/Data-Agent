import { useId, useState } from 'react';
import { Controller, type UseFormReturn } from 'react-hook-form';
import { z } from 'zod';
import { Button } from '../../design-system/Button';
import { Checkbox } from '../../design-system/Checkbox';
import { Drawer } from '../../design-system/Drawer';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import {
  createConnection,
  getConnection,
  patchConnection,
  type ConnectionDetail,
  type ConnectionPatch,
  type ConnectionRow,
} from '../../lib/v1/connections';
import { defaultTls, SSL_MODES, tlsOptions, type Connector } from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

const moved = (values: { host: string; port: number | null }, now: ConnectionRow) =>
  values.host !== (now.host ?? '') || values.port !== now.port;

/** `now` is the connection being edited: its stored account goes only to its own host and port. */
const schemaFor = (now: ConnectionRow | null) =>
  z
    .object({
      kind: z.string(),
      name: z.string().trim().min(1, 'Nhập tên kết nối.').max(200, 'Tối đa 200 ký tự.'),
      host: z.string().trim().min(1, 'Nhập máy chủ.').max(255, 'Tối đa 255 ký tự.'),
      port: z.coerce
        .number({ error: 'Nhập số cổng.' })
        .int('Cổng là số nguyên.')
        .min(1, 'Từ 1 đến 65535.')
        .max(65535, 'Từ 1 đến 65535.')
        .nullable(),
      database_name: z.string().trim().max(255, 'Tối đa 255 ký tự.'),
      username: z.string().trim().max(200, 'Tối đa 200 ký tự.'),
      password: z.string().max(1024, 'Tối đa 1024 ký tự.'),
      // Null: none was chosen, and the driver keeps its own default.
      sslmode: z.enum(SSL_MODES).nullable(),
      shared: z.boolean(),
    })
    .superRefine((values, context) => {
      if (values.username) return;
      const message =
        !now || (now.has_credentials && moved(values, now))
          ? 'Nhập tài khoản.'
          : values.password
            ? 'Nhập cả tài khoản của mật khẩu này.'
            : null;
      if (message) context.addIssue({ code: 'custom', path: ['username'], message });
    });
type Schema = ReturnType<typeof schemaFor>;
type Values = z.output<Schema>;
type ConnectionFormState = UseFormReturn<z.input<Schema>, unknown, Values>;

interface FormProps {
  connectors: Connector[];
  onSaved: (saved: { id: string; name: string; status: string }) => void;
  onClose: () => void;
}

/** Reads the connection as it is now, so the edit starts from, and is checked against, that read. */
export function ConnectionEditForm({ row, ...props }: FormProps & { row: ConnectionRow }) {
  // A key of its own per opening: an earlier answer would open the form on an old version.
  const [openedAt] = useState(() => Date.now());
  const current = useV1(['getConnection', row.id, openedAt], () => getConnection(row.id), {
    cache: false,
  });
  if (current.data) return <ConnectionForm connection={current.data} {...props} />;
  return (
    <Drawer open title={`Sửa ${row.name}`} onClose={props.onClose}>
      {current.error ? (
        <Notice tone="error">Không đọc được kết nối. {current.error.message}</Notice>
      ) : (
        <p className="text-[13px] text-muted-foreground">Đang đọc kết nối…</p>
      )}
    </Drawer>
  );
}

/** Creates a connection, or edits `connection`; `onSaved` gets it as the api answered. */
export function ConnectionForm({
  connection: read,
  connectors,
  onSaved,
  onClose,
}: FormProps & { connection: ConnectionDetail | null }) {
  const formId = useId();
  // The read the form was filled from: a later refetch must not lend it a newer version.
  const [connection] = useState(read);
  const first = connectors[0];
  const form = useSchemaForm(schemaFor(connection), {
    kind: connection?.kind ?? first?.code ?? '',
    name: connection?.name ?? '',
    host: connection?.host ?? '',
    port: connection ? connection.port : (first?.form?.default_port ?? null),
    database_name: connection?.database_name ?? '',
    username: '',
    password: '',
    sslmode: connection ? (connection.config.sslmode ?? null) : defaultTls(first?.code ?? ''),
    shared: connection?.shared ?? false,
  });
  const dirty = form.formState.dirtyFields;
  const save = useV1Mutation(
    (values: Values) => {
      const credentials = values.username
        ? { username: values.username, password: values.password }
        : undefined;
      const { kind, name, host, port, sslmode, shared } = values;
      const database_name = values.database_name || null;
      if (!connection)
        return createConnection({
          kind,
          name,
          host,
          port,
          database_name,
          sslmode,
          shared,
          credentials,
        });
      // Only what changed: a field another person edited meanwhile is not written back blind.
      const body: ConnectionPatch = {
        ...(dirty.name && { name }),
        ...(dirty.host && { host }),
        ...(dirty.port && { port }),
        ...(dirty.database_name && { database_name }),
        ...(dirty.sslmode && sslmode && { sslmode }),
        ...(dirty.shared && { shared }),
        ...(credentials && { credentials }),
      };
      return patchConnection(connection.id, body, connection.version);
    },
    {
      invalidates: [['listConnections'], ['getConnection'], ['railCounts']],
      onSuccess: onSaved,
    },
  );
  const stops =
    connection !== null &&
    connection.source_count > 0 &&
    Boolean(dirty.host || dirty.port || dirty.database_name || dirty.sslmode || dirty.username);

  return (
    <Drawer
      open
      title={connection ? `Sửa ${connection.name}` : 'Tạo kết nối'}
      description="Địa chỉ và tài khoản chỉ đọc của một cơ sở dữ liệu, dùng cho một hoặc nhiều nguồn."
      onClose={onClose}
      footer={
        <>
          <Button kind="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button
            kind="primary"
            type="submit"
            form={formId}
            loading={save.pending}
            disabled={!form.formState.isDirty}
          >
            Lưu và kiểm tra
          </Button>
        </>
      }
    >
      <form
        id={formId}
        noValidate
        onSubmit={form.handleSubmit((values) => save.run(values))}
        className="flex flex-col gap-4"
      >
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        {stops && (
          <Notice>
            {connection.source_count} nguồn đang dùng kết nối này sẽ tạm dừng tới khi kiểm tra đạt.
          </Notice>
        )}
        <ConnectionFields form={form} connection={connection} connectors={connectors} />
        <Controller
          control={form.control}
          name="shared"
          render={({ field }) => (
            <Checkbox checked={field.value} onChange={() => field.onChange(!field.value)}>
              Cho Data Space khác trong tổ chức dùng chung
            </Checkbox>
          )}
        />
      </form>
    </Drawer>
  );
}

function ConnectionFields({
  form,
  connection,
  connectors,
}: {
  form: ConnectionFormState;
  connection: ConnectionRow | null;
  connectors: Connector[];
}) {
  const errors = form.formState.errors;
  const [kind, host, port] = form.watch(['kind', 'host', 'port']);
  const connector = connectors.find((c) => c.code === kind);
  const keepsAccount =
    connection !== null &&
    connection.has_credentials &&
    !moved({ host: host.trim(), port: port ? Number(port) : null }, connection);
  const changeKind = (code: string) => {
    form.setValue('kind', code, { shouldDirty: true });
    const defaultPort = connectors.find((c) => c.code === code)?.form?.default_port ?? null;
    form.setValue('port', defaultPort, { shouldDirty: true });
    form.setValue('sslmode', defaultTls(code));
  };
  const accountHint = keepsAccount
    ? 'Đang lưu một tài khoản; để trống nếu không đổi.'
    : connection?.has_credentials
      ? 'Đổi máy chủ hoặc cổng thì phải nhập lại, để mật khẩu cũ không bị gửi sang máy khác.'
      : 'Tài khoản chỉ đọc.';

  return (
    <>
      {!connection && (
        <FormRow label="Loại">
          {() => (
            <Select
              label="Loại"
              value={kind}
              onChange={changeKind}
              options={connectors.map((c) => ({ value: c.code, label: c.name }))}
            />
          )}
        </FormRow>
      )}
      <FormRow label="Tên" error={errors.name?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('name')} />}
      </FormRow>
      <FormRow label="Máy chủ" error={errors.host?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('host')} />}
      </FormRow>
      <FormRow label="Cổng" error={errors.port?.message}>
        {(field) => (
          <Input
            {...field}
            type="number"
            inputMode="numeric"
            {...form.register('port', { setValueAs: (v) => (v === '' ? null : Number(v)) })}
          />
        )}
      </FormRow>
      <FormRow
        label={connector?.form?.database_label ?? 'Cơ sở dữ liệu'}
        error={errors.database_name?.message}
      >
        {(field) => <Input {...field} autoComplete="off" {...form.register('database_name')} />}
      </FormRow>
      <FormRow label="Tài khoản" error={errors.username?.message} hint={accountHint}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('username')} />}
      </FormRow>
      <FormRow label="Mật khẩu" error={errors.password?.message}>
        {(field) => (
          <Input
            {...field}
            type="password"
            autoComplete="new-password"
            placeholder={keepsAccount ? 'Giữ mật khẩu đã lưu' : 'Để trống nếu không có'}
            {...form.register('password')}
          />
        )}
      </FormRow>
      <FormRow label="Mã hoá TLS">
        {() => (
          <Controller
            control={form.control}
            name="sslmode"
            render={({ field }) => (
              <Select
                label="Mã hoá TLS"
                placeholder="Mặc định của loại này"
                value={field.value}
                onChange={field.onChange}
                options={tlsOptions(kind)}
              />
            )}
          />
        )}
      </FormRow>
    </>
  );
}
