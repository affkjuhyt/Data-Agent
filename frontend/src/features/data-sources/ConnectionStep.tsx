import { useEffect, useState } from 'react';
import { AppLink } from '../../components/shell/AppLink';
import { Button } from '../../design-system/Button';
import { FormRow } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { RadioCard, RadioGroup, RadioOption } from '../../design-system/Radio';
import { Select } from '../../design-system/Select';
import type { ConnectionDetail, ConnectionRow } from '../../lib/v1/connections';
import type { Connector, NewSource } from '../../lib/v1/sources';
import {
  ConnectionFields,
  saveConnection,
  useConnectionForm,
  type TypedConnection,
} from './ConnectionFields';
import { connectionStatus } from './sourceFormat';

/** Step 2 of "Kết nối nguồn": the source's name, the connection it reads through, and how. */
export type SourceChoice = {
  name: string;
  mode: NewSource['mode'];
  way: 'existing' | 'new';
  existingId: string | null;
};

const MODES: { value: NewSource['mode']; label: string; description: string }[] = [
  {
    value: 'federated',
    label: 'Truy vấn tại chỗ',
    description:
      'Agent chạy câu lệnh chỉ đọc trên nguồn. Dữ liệu luôn mới, không sao chép; tải lên nguồn tăng khi hỏi nhiều.',
  },
  {
    value: 'ingest',
    label: 'Nạp về',
    description:
      'Sao dữ liệu theo lịch hoặc liên tục (CDC). Hỏi nhanh, có lịch sử theo thời điểm; cần thiết lập job nạp.',
  },
];

interface Props {
  formId: string;
  connector: Connector;
  choice: SourceChoice;
  onChoice: (changed: Partial<SourceChoice>) => void;
  /** The connections of this kind the Data Space may use, shared ones included. */
  connections: ConnectionRow[];
  /** The connection this flow made, edited here until the source exists. */
  made: ConnectionDetail | null;
  typed: TypedConnection | undefined;
  onTyped: (typed: TypedConnection) => void;
  /** The source exists: its connection and mode are settled. */
  settled: ConnectionDetail | null;
  onRestart: () => void;
  /** `save` writes the connection first; null when an existing one is used. */
  onSubmit: (save: (() => Promise<{ id: string; status: string }>) | null) => void;
}

export function ConnectionStep(props: Props) {
  // Another connection, another form: what it starts from is read once.
  return <StepForm key={props.made?.id ?? 'new'} {...props} />;
}

function StepForm({
  formId,
  connector,
  choice,
  onChoice,
  connections,
  made,
  typed,
  onTyped,
  settled,
  onRestart,
  onSubmit,
}: Props) {
  const [tried, setTried] = useState(false);
  const form = useConnectionForm([connector], made, made ? undefined : typed);
  // Read while rendering, so the form keeps track of it.
  const dirty = form.formState.dirtyFields;
  useEffect(() => {
    const watching = form.watch(({ secret: _secret, ...kept }) => onTyped(kept));
    return () => watching.unsubscribe();
  }, [form, onTyped]);
  const [host, port, username] = form.watch(['host', 'port', 'username']);

  const isNew = !settled && choice.way === 'new';
  const picked = settled ?? connections.find((c) => c.id === choice.existingId) ?? null;
  const nameError = tried && !choice.name.trim() ? 'Nhập tên hiển thị.' : undefined;
  const pickError = tried && !isNew && !picked ? 'Chọn một kết nối.' : undefined;

  const rename = (name: string) => {
    // A new connection is called as its source until it is given a name of its own.
    if (!made && form.getValues('name') === choice.name) form.setValue('name', name);
    onChoice({ name });
  };
  const submit = () => {
    setTried(true);
    if (!choice.name.trim()) {
      if (isNew) void form.trigger();
      return;
    }
    if (isNew)
      void form.handleSubmit((values) => onSubmit(() => saveConnection(values, dirty, made)))();
    else if (picked) onSubmit(null);
  };

  const address = isNew ? { host, port } : { host: picked?.host, port: picked?.port };
  const said: Record<string, string> = {
    host: address.host || '…',
    port: String(address.port ?? '…'),
    user: (isNew && username) || '…',
  };
  const fill = (template: string) =>
    template.replace(/\{(\w+)\}/g, (whole, key: string) => said[key] ?? whole);

  return (
    <div className="flex flex-1 max-[1023px]:flex-col">
      <form
        id={formId}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
        className="flex w-[620px] shrink-0 flex-col gap-4 border-r border-border pl-da-3xl pr-da-2xl py-[20px] max-[1023px]:w-full max-[1023px]:border-r-0 max-[1023px]:pr-da-3xl"
      >
        <FormRow label="Tên hiển thị" error={nameError}>
          {(field) => (
            <Input
              {...field}
              value={choice.name}
              onChange={(e) => rename(e.target.value)}
              placeholder="Hệ thống thẻ tín dụng"
            />
          )}
        </FormRow>
        {settled ? (
          <Notice
            tone="info"
            action={
              <Button kind="secondary" size="sm" onClick={onRestart}>
                Bắt đầu lại
              </Button>
            }
          >
            Nguồn đã tạo qua kết nối {settled.name} ({settled.endpoint}), chế độ{' '}
            {MODES.find((m) => m.value === choice.mode)?.label.toLowerCase()}. Muốn đổi kết nối hay
            chế độ thì bắt đầu lại.
          </Notice>
        ) : (
          <>
            {connections.length > 0 && (
              <RadioGroup
                label="Kết nối"
                value={choice.way}
                onChange={(way) => onChoice({ way })}
                orientation="horizontal"
              >
                <RadioOption value="existing">Dùng kết nối có sẵn</RadioOption>
                <RadioOption value="new">Tạo kết nối mới</RadioOption>
              </RadioGroup>
            )}
            {isNew ? (
              <ConnectionFields
                form={form}
                now={made}
                connectors={[connector]}
                nameLabel="Tên kết nối"
              />
            ) : (
              <>
                <FormRow label="Kết nối" error={pickError}>
                  {() => (
                    <Select
                      label="Kết nối có sẵn"
                      placeholder="Chọn kết nối"
                      value={choice.existingId}
                      onChange={(existingId) => onChoice({ existingId })}
                      options={connections.map((c) => ({
                        value: c.id,
                        label: [
                          c.name,
                          c.endpoint,
                          connectionStatus(c).label,
                          ...(c.shared ? ['Dùng chung'] : []),
                        ].join(' · '),
                      }))}
                    />
                  )}
                </FormRow>
                <p className="text-muted-foreground da-caption">
                  Dùng tài khoản và mật khẩu đã lưu của kết nối. Sửa địa chỉ hay mật khẩu ở{' '}
                  <AppLink
                    area="data"
                    page="CONNECTIONS"
                    id={picked?.id}
                    className="underline underline-offset-2"
                  >
                    màn Kết nối
                  </AppLink>
                  .
                </p>
              </>
            )}
            <span className="text-foreground da-label">Chế độ dùng dữ liệu</span>
            <RadioGroup
              label="Chế độ dùng dữ liệu"
              value={choice.mode}
              onChange={(mode) => onChoice({ mode })}
              className="flex gap-da-md max-[767px]:flex-col"
            >
              {MODES.map((mode) => (
                <RadioCard key={mode.value} {...mode} />
              ))}
            </RadioGroup>
          </>
        )}
      </form>
      <aside className="flex min-w-0 flex-1 flex-col gap-[10px] bg-background px-da-3xl pt-[20px] max-[1023px]:pb-da-xl">
        <h2 className="text-foreground da-heading-3">Cần chuẩn bị từ đội quản trị CSDL</h2>
        {connector.prep_notes.map((note) => (
          <p key={note} className="text-foreground da-body-small">
            · {fill(note)}
          </p>
        ))}
        {connector.sample_sql && (
          <>
            <h2 className="text-foreground da-heading-3">Câu lệnh mẫu</h2>
            <pre className="whitespace-pre-wrap rounded-sm border border-border bg-card px-da-lg py-[10px] text-foreground da-mono">
              {fill(connector.sample_sql)}
            </pre>
          </>
        )}
      </aside>
    </div>
  );
}
