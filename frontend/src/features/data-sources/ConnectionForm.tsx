import { useId, useState } from 'react';
import { Controller } from 'react-hook-form';
import { Button } from '../../design-system/Button';
import { Checkbox } from '../../design-system/Checkbox';
import { Drawer } from '../../design-system/Drawer';
import { Notice } from '../../design-system/Notice';
import { getConnection, type ConnectionDetail, type ConnectionRow } from '../../lib/v1/connections';
import type { Connector } from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { ConnectionFields, saveConnection, useConnectionForm } from './ConnectionFields';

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
  const form = useConnectionForm(connectors, connection);
  const dirty = form.formState.dirtyFields;
  const save = useV1Mutation(
    (values: Parameters<typeof saveConnection>[0]) => saveConnection(values, dirty, connection),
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
        <ConnectionFields form={form} now={connection} connectors={connectors} />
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
