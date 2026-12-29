import { useState } from 'react';
import { Button } from '../../design-system/Button';
import { FormRow } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { RadioCard, RadioGroup } from '../../design-system/Radio';
import { StatusChip } from '../../design-system/StatusChip';
import type { ConnectionRow } from '../../lib/v1/connections';
import type { NewSource } from '../../lib/v1/sources';
import type { SourceChoice } from './connectDraft';
import { ConnectorIcon } from './ConnectorIcon';
import { connectionStatus } from './sourceFormat';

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

/** Step 2 of "Thêm nguồn": the connection read through, the source's name and how it reads. */
export function ConnectionStep({
  formId,
  connection,
  choice,
  onChoice,
  settled,
  onChange,
  onRestart,
  onSubmit,
}: {
  formId: string;
  connection: ConnectionRow;
  choice: SourceChoice;
  onChoice: (changed: Partial<SourceChoice>) => void;
  /** The source exists: its connection and mode are settled. */
  settled: boolean;
  /** "Đổi": back to the list of connections. */
  onChange: () => void;
  onRestart: () => void;
  onSubmit: () => void;
}) {
  const [tried, setTried] = useState(false);
  const status = connectionStatus(connection);
  return (
    <form
      id={formId}
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (choice.name.trim()) onSubmit();
      }}
      className="flex max-w-[756px] flex-col gap-da-xl px-da-3xl py-[20px]"
    >
      <section className="flex flex-col gap-da-sm">
        <h2 className="text-foreground da-heading-3">Đọc qua kết nối</h2>
        <div className="flex items-center gap-da-lg rounded-lg border border-border bg-subtle px-da-md py-da-sm">
          <ConnectorIcon code={connection.kind} size={32} />
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="text-foreground da-body-strong">{connection.name}</span>
            <span className="truncate text-muted-foreground da-mono">{connection.endpoint}</span>
          </span>
          <StatusChip tone={status.tone}>{status.label}</StatusChip>
          {!settled && (
            <Button kind="secondary" onClick={onChange}>
              Đổi
            </Button>
          )}
        </div>
      </section>
      <FormRow
        label="Tên nguồn"
        error={tried && !choice.name.trim() ? 'Nhập tên nguồn.' : undefined}
      >
        {(field) => (
          <Input
            {...field}
            value={choice.name}
            onChange={(e) => onChoice({ name: e.target.value })}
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
          Nguồn đã tạo qua kết nối này, cách dùng{' '}
          {MODES.find((m) => m.value === choice.mode)?.label.toLowerCase()}. Muốn đổi kết nối hay
          cách dùng thì bắt đầu lại.
        </Notice>
      ) : (
        <section className="flex flex-col gap-da-sm">
          <h2 className="text-foreground da-heading-3">Cách dùng dữ liệu</h2>
          <RadioGroup
            label="Cách dùng dữ liệu"
            value={choice.mode}
            onChange={(mode) => onChoice({ mode })}
            className="flex gap-da-md max-[767px]:flex-col"
          >
            {MODES.map((mode) => (
              <RadioCard key={mode.value} {...mode} />
            ))}
          </RadioGroup>
        </section>
      )}
    </form>
  );
}
