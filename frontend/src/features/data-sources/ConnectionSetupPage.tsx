import { useId, useState } from 'react';
import { Controller } from 'react-hook-form';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Checkbox } from '../../design-system/Checkbox';
import { Icon } from '../../design-system/Icon';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import { folds } from '../../lib/fold';
import { cn } from '../../lib/utils';
import {
  connectionTested,
  getConnection,
  testConnection,
  type ConnectionDetail,
} from '../../lib/v1/connections';
import { listConnectors, type Connector, type ConnectorCategory } from '../../lib/v1/sources';
import { invalidateV1, useV1 } from '../../lib/v1/useV1';
import { CheckList } from './CheckList';
import {
  ConnectionFields,
  saveConnection,
  switchKind,
  useConnectionForm,
} from './ConnectionFields';
import { ConnectorIcon } from './ConnectorIcon';
import { doorOf } from './sourceDoors';

const GROUP: Partial<Record<ConnectorCategory, string>> = {
  database: 'Cơ sở dữ liệu SQL',
  warehouse: 'Kho đám mây',
};

/*
 * Tạo kết nối, and Sửa on the same page (/data/connection_setup/<id>): the kinds on the left,
 * the chosen kind's form on the right. Opened from "Thêm nguồn" (?from=connect), a passed test
 * goes back to its step 2 on this connection.
 */
export default function ConnectionSetupPage() {
  const { routeId } = useAppState();
  // A failed test reads the connection again, and the form starts over from that read.
  const [round, setRound] = useState(0);
  // Kept here: a page opened again on the connection it made still says what went wrong.
  const [error, setError] = useState<string | null>(null);
  const connectors = useV1(['listConnectors'], listConnectors);
  const current = useV1(
    ['getConnection', routeId, round],
    routeId ? () => getConnection(routeId) : null,
    { cache: false, keepPrevious: false },
  );
  const again = () => setRound((r) => r + 1);
  return (
    <AsyncRegion state={connectors} what="loại kết nối">
      {(page) => {
        const kinds = page.items.filter((c) => c.form && doorOf(c.code) === 'warehouse');
        const shared = { kinds, error, setError, onFailed: again };
        if (!routeId) return <SetupForm {...shared} connection={null} />;
        return (
          <AsyncRegion state={current} what="kết nối">
            {(read) => <SetupForm key={round} {...shared} connection={read} />}
          </AsyncRegion>
        );
      }}
    </AsyncRegion>
  );
}

function SetupForm({
  kinds,
  connection,
  error,
  setError,
  onFailed,
}: {
  kinds: Connector[];
  connection: ConnectionDetail | null;
  error: string | null;
  setError: (error: string | null) => void;
  onFailed: () => void;
}) {
  const { navigate, searchStr } = useAppState();
  const toast = useToast();
  const formId = useId();
  const fromConnect = new URLSearchParams(searchStr).get('from') === 'connect';
  const [kindQuery, setKindQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const offered = connection ? kinds.filter((c) => c.code === connection.kind) : kinds;
  const form = useConnectionForm(offered, connection);
  const dirty = form.formState.dirtyFields;
  const [kind, host, port, username] = form.watch(['kind', 'host', 'port', 'username']);
  const connector = offered.find((c) => c.code === kind);
  const pausesSources =
    connection !== null &&
    connection.source_count > 0 &&
    Boolean(dirty.host || dirty.port || dirty.database_name || dirty.sslmode || dirty.username);

  // `from` is dropped: navigate keeps the query string, and the next page is not the setup's.
  const leave = (id?: string) =>
    fromConnect
      ? navigate('data', 'CONNECT', id, { query: { from: '' } })
      : navigate('data', 'CONNECTIONS', id ?? connection?.id, { query: { from: '' } });
  // The page stays on the connection it made, so the next try edits it instead of making another.
  const stayOn = (id: string) =>
    connection ? onFailed() : navigate('data', 'CONNECTION_SETUP', id, { replace: true });
  const unchanged = connection !== null && !form.formState.isDirty;

  const save = form.handleSubmit(async (values) => {
    setBusy(true);
    setError(null);
    let made: string | null = null;
    try {
      let tested: ConnectionDetail | null;
      if (unchanged) {
        // Nothing to save: a connection that has not passed is only tested again.
        tested = await testConnection(connection.id);
      } else {
        const saved = await saveConnection(values, dirty, connection);
        if (!connection) made = saved.id;
        invalidateV1([['listConnections'], ['getConnection'], ['listSourceRows']]);
        // The api asks for the test of a changed address itself; a new one is tested here.
        tested =
          saved.status === 'testing'
            ? await connectionTested(saved.id)
            : connection
              ? null
              : await testConnection(saved.id);
      }
      const id = made ?? connection?.id ?? '';
      if (!tested || tested.status === 'ok') {
        toast({
          tone: 'success',
          message: tested ? `${tested.name}: kết nối được.` : `Đã lưu ${values.name}.`,
        });
        return leave(id);
      }
      stayOn(id);
    } catch (e) {
      setError((e as Error).message);
      // Made, then its test failed to answer: never made a second time.
      if (made) stayOn(made);
    } finally {
      setBusy(false);
    }
  });

  const typed: Record<string, string> = {
    host: host || '…',
    port: String(port ?? '…'),
    user: username || '…',
  };
  const fill = (template: string) =>
    template.replace(/\{(\w+)\}/g, (whole, key: string) => typed[key] ?? whole);
  const shown = offered.filter((c) => !kindQuery.trim() || folds(c.name, kindQuery));
  const groups = Object.entries(GROUP).flatMap(([category, label]) => {
    const items = shown.filter((c) => c.category === category);
    return items.length ? [{ label, items }] : [];
  });

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={[
          'Dữ liệu',
          'Nguồn dữ liệu',
          'Kết nối',
          connection ? 'Sửa kết nối' : 'Tạo kết nối',
        ]}
        title={connection ? `Sửa ${connection.name}` : 'Tạo kết nối'}
        actions={
          <>
            <Button kind="ghost" onClick={() => leave()}>
              Huỷ
            </Button>
            <Button
              kind="primary"
              type="submit"
              form={formId}
              loading={busy}
              disabled={unchanged && connection.status === 'ok'}
            >
              {busy ? 'Đang kiểm tra…' : 'Lưu và kiểm tra'}
            </Button>
          </>
        }
      />
      <div className="flex flex-col gap-da-lg px-da-3xl py-da-xl">
        {fromConnect && (
          <Notice tone="info">
            Bạn đang thêm nguồn. Kiểm tra đạt thì quay lại bước Thiết lập, dùng luôn kết nối này.
          </Notice>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        <div className="flex rounded-lg border border-border bg-card max-[1023px]:flex-col">
          <nav
            aria-label="Loại kết nối"
            className="flex w-[260px] shrink-0 flex-col gap-da-md border-r border-border p-da-md max-[1023px]:w-full max-[1023px]:border-b max-[1023px]:border-r-0"
          >
            <Input
              icon="search"
              placeholder="Tìm loại kết nối"
              aria-label="Tìm loại kết nối"
              value={kindQuery}
              onChange={(e) => setKindQuery(e.target.value)}
              disabled={connection !== null}
            />
            {groups.map((group) => (
              <section key={group.label} className="flex flex-col gap-1">
                <h2 className="px-da-sm text-muted-foreground da-label">{group.label}</h2>
                {group.items.map((item) => (
                  <Button
                    key={item.code}
                    kind="ghost"
                    aria-pressed={item.code === kind}
                    disabled={connection !== null}
                    onClick={() => switchKind(form, item)}
                    className={cn(
                      'h-auto justify-start gap-da-md rounded-md border px-da-sm py-1.5',
                      item.code === kind ? 'border-foreground bg-subtle' : 'border-transparent',
                    )}
                  >
                    <ConnectorIcon code={item.code} size={24} />
                    {item.name}
                  </Button>
                ))}
              </section>
            ))}
            {groups.length === 0 && (
              <p className="px-da-sm text-muted-foreground da-caption">Không có loại nào khớp.</p>
            )}
          </nav>
          <form
            id={formId}
            noValidate
            onSubmit={(event) => void save(event)}
            className="flex min-w-0 flex-1 flex-col gap-4 p-da-xl"
          >
            {connector && (
              <div className="flex items-center gap-da-md">
                <ConnectorIcon code={connector.code} size={32} />
                <span className="flex flex-col">
                  <span className="text-foreground da-body-strong">{connector.name}</span>
                  <span className="text-muted-foreground da-caption">
                    Lưu lại một lần, dùng cho nhiều nguồn.
                  </span>
                </span>
              </div>
            )}
            {connection?.status === 'failed' && (
              <Notice tone="error">
                Không kết nối được.{' '}
                {!connection.last_test &&
                  connection.status_reason &&
                  `${connection.status_reason} `}
                Sửa rồi lưu và kiểm tra lại.
              </Notice>
            )}
            {connection?.status === 'failed' && connection.last_test && (
              <CheckList checks={connection.last_test.checks} />
            )}
            {pausesSources && (
              <Notice>
                {connection.source_count} nguồn đang dùng kết nối này sẽ tạm dừng tới khi kiểm tra
                đạt.
              </Notice>
            )}
            <div className="flex max-w-[640px] flex-col gap-4">
              <ConnectionFields form={form} now={connection} connector={connector} />
              <Controller
                control={form.control}
                name="shared"
                render={({ field }) => (
                  <Checkbox checked={field.value} onChange={() => field.onChange(!field.value)}>
                    Cho Data Space khác trong tổ chức dùng chung
                  </Checkbox>
                )}
              />
            </div>
            {connector && connector.prep_notes.length > 0 && (
              <Preparation
                notes={connector.prep_notes.map(fill)}
                sql={connector.sample_sql && fill(connector.sample_sql)}
              />
            )}
          </form>
        </div>
      </div>
    </div>
  );
}

/** What the database team prepares (a read-only account), folded until asked for. */
function Preparation({ notes, sql }: { notes: string[]; sql: string | null | undefined }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="flex max-w-[640px] flex-col gap-da-sm border-t border-border pt-da-md">
      <Button
        kind="ghost"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="justify-start gap-da-sm px-0"
      >
        <Icon name={open ? 'chevron-down' : 'chevron-right'} />
        Cần chuẩn bị gì từ đội quản trị CSDL?
      </Button>
      {open && (
        <>
          {notes.map((note) => (
            <p key={note} className="text-foreground da-body-small">
              · {note}
            </p>
          ))}
          {sql && (
            <pre className="whitespace-pre-wrap rounded-sm border border-border bg-subtle px-da-lg py-[10px] text-foreground da-mono">
              {sql}
            </pre>
          )}
        </>
      )}
    </section>
  );
}
