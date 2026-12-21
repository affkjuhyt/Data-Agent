import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import {
  createConnection,
  patchConnection,
  type ConnectionDetail,
  type ConnectionPatch,
  type ConnectionRow,
} from '../../lib/v1/connections';
import { SSL_MODES, type Connector, type ConnectorField } from '../../lib/v1/sources';

/*
 * The form of a connection, drawn from the fields its kind declares (GET /v1/connectors), for the
 * Kết nối screen and for step 2 of "Kết nối nguồn". A new kind adds its fields in the driver
 * registry, not here.
 */
const moved = (values: { host: string; port: number | null }, now: ConnectionRow) =>
  values.host !== (now.host ?? '') || values.port !== now.port;

export const connectorField = (
  connector: Connector | undefined,
  name: ConnectorField['name'],
): ConnectorField | undefined => connector?.form?.find((field) => field.name === name);

/** `now` is the connection being edited: its stored account goes only to its own host and port. */
const schemaFor = (connectors: Connector[], now: ConnectionRow | null) =>
  z
    .object({
      kind: z.string(),
      name: z.string().trim().min(1, 'Nhập tên kết nối.').max(200, 'Tối đa 200 ký tự.'),
      host: z.string().trim().max(255, 'Tối đa 255 ký tự.'),
      port: z.coerce
        .number({ error: 'Nhập số cổng.' })
        .int('Cổng là số nguyên.')
        .min(1, 'Từ 1 đến 65535.')
        .max(65535, 'Từ 1 đến 65535.')
        .nullable(),
      database_name: z.string().trim().max(255, 'Tối đa 255 ký tự.'),
      username: z.string().trim().max(200, 'Tối đa 200 ký tự.'),
      secret: z.string().max(1024, 'Tối đa 1024 ký tự.'),
      // Null: none was chosen, and the driver keeps its own default.
      sslmode: z.enum(SSL_MODES).nullable(),
      shared: z.boolean(),
    })
    .superRefine((values, context) => {
      const refuse = (path: string, message: string) =>
        context.addIssue({ code: 'custom', path: [path], message });
      // An edit may leave out what the connection has, or never had.
      const mayLeaveOut = (name: ConnectorField['name']) =>
        now !== null &&
        ((name === 'username' && !(now.has_credentials && moved(values, now))) ||
          (name === 'port' && now.port === null));
      for (const field of connectors.find((c) => c.code === values.kind)?.form ?? [])
        if (field.required && !values[field.name] && !mayLeaveOut(field.name))
          refuse(field.name, `Nhập ${field.label.toLowerCase()}.`);
      if (mayLeaveOut('username') && values.secret && !values.username)
        refuse('username', 'Nhập cả tài khoản của mật khẩu này.');
    });

export type ConnectionValues = z.input<ReturnType<typeof schemaFor>>;
type SavedValues = z.output<ReturnType<typeof schemaFor>>;
/** What may be kept in the tab across a reload. */
export type TypedConnection = Partial<Omit<ConnectionValues, 'secret'>>;

const defaultsOf = (connector: Connector | undefined) => ({
  port: (connectorField(connector, 'port')?.default ?? null) as number | null,
  sslmode: (connectorField(connector, 'sslmode')?.default ?? null) as ConnectionValues['sslmode'],
});

/** The first connector is the kind a new connection starts with. */
export const useConnectionForm = (
  connectors: Connector[],
  now: ConnectionDetail | null,
  typed?: TypedConnection,
) =>
  useSchemaForm(schemaFor(connectors, now), {
    kind: now?.kind ?? connectors[0]?.code ?? '',
    name: now?.name ?? '',
    host: now?.host ?? '',
    database_name: now?.database_name ?? '',
    username: '',
    secret: '',
    shared: now?.shared ?? false,
    ...(now ? { port: now.port, sslmode: now.config.sslmode ?? null } : defaultsOf(connectors[0])),
    ...typed,
  });

type ConnectionFormState = ReturnType<typeof useConnectionForm>;

/** Creates the connection, or sends only what changed of `now`. */
export function saveConnection(
  values: SavedValues,
  dirty: ConnectionFormState['formState']['dirtyFields'],
  now: ConnectionDetail | null,
) {
  const { kind, name, host, port, sslmode, shared, username, secret } = values;
  const credentials = username ? { username, password: secret } : undefined;
  const database_name = values.database_name || null;
  if (!now)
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
  // A field another person edited meanwhile is not written back blind.
  const body: ConnectionPatch = {
    ...(dirty.name && { name }),
    ...(dirty.host && { host }),
    ...(dirty.port && { port }),
    ...(dirty.database_name && { database_name }),
    ...(dirty.sslmode && sslmode && { sslmode }),
    ...(dirty.shared && { shared }),
    ...(credentials && { credentials }),
  };
  return patchConnection(now.id, body, now.version);
}

export function ConnectionFields({
  form,
  now,
  connectors,
  nameLabel = 'Tên',
}: {
  form: ConnectionFormState;
  now: ConnectionRow | null;
  connectors: Connector[];
  nameLabel?: string;
}) {
  const errors = form.formState.errors;
  const [kind, host, port] = form.watch(['kind', 'host', 'port']);
  const connector = connectors.find((c) => c.code === kind);
  const keepsAccount =
    now !== null &&
    now.has_credentials &&
    !moved({ host: host.trim(), port: port ? Number(port) : null }, now);
  const changeKind = (code: string) => {
    const defaults = defaultsOf(connectors.find((c) => c.code === code));
    form.setValue('kind', code, { shouldDirty: true });
    form.setValue('port', defaults.port, { shouldDirty: true });
    form.setValue('sslmode', defaults.sslmode);
  };
  const hintOf = (field: ConnectorField) => {
    if (field.name !== 'username' || !now?.has_credentials) return field.hint ?? undefined;
    return keepsAccount
      ? 'Đang lưu một tài khoản; để trống nếu không đổi.'
      : 'Đổi máy chủ hoặc cổng thì phải nhập lại, để mật khẩu cũ không bị gửi sang máy khác.';
  };

  return (
    <>
      {!now && connectors.length > 1 && (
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
      <FormRow label={nameLabel} error={errors.name?.message}>
        {(field) => <Input {...field} autoComplete="off" {...form.register('name')} />}
      </FormRow>
      {(connector?.form ?? []).map((spec) => (
        <FormRow
          key={spec.name}
          label={spec.label}
          error={errors[spec.name]?.message}
          hint={hintOf(spec)}
        >
          {(field) => {
            const placeholder = spec.placeholder ?? undefined;
            if (spec.type === 'select')
              return (
                <Controller
                  control={form.control}
                  name={spec.name}
                  render={({ field: { value, onChange } }) => (
                    <Select
                      label={spec.label}
                      placeholder="Mặc định của loại này"
                      value={value === null ? null : String(value)}
                      onChange={onChange}
                      options={spec.options}
                    />
                  )}
                />
              );
            if (spec.type === 'number')
              return (
                <Input
                  {...field}
                  type="number"
                  inputMode="numeric"
                  placeholder={placeholder}
                  {...form.register(spec.name, {
                    setValueAs: (v) => (v === '' || v === null ? null : Number(v)),
                  })}
                />
              );
            const secret = spec.type === 'secret';
            return (
              <Input
                {...field}
                type={secret ? 'password' : 'text'}
                autoComplete={secret ? 'new-password' : 'off'}
                placeholder={secret && keepsAccount ? 'Giữ mật khẩu đã lưu' : placeholder}
                {...form.register(spec.name)}
              />
            );
          }}
        </FormRow>
      ))}
    </>
  );
}
