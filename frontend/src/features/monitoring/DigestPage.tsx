import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { cn } from '../../lib/utils';
import { getReportRun, listMyDigests, type ReportRun } from '../../lib/v1/reports';
import { useV1 } from '../../lib/v1/useV1';

/*
 * "P08 · Bản tin · Đọc" (2272:16218, UC-08-04): the reports and digests sent to the reader, newest
 * first and unread ones dotted, beside the one being read — what changed, the key figures, why, and
 * what waits on a decision (open ones open the bell on Chờ bạn). Opened without an id, the newest is shown.
 * The api's run has only its status and rendered files, so a block the run does not carry is
 * left out rather than drawn empty.
 */
const DELTA = { up_bad: 'text-error', up_good: 'text-success', neutral: 'text-muted-foreground' };

export default function DigestPage() {
  const { routeId, navigate, openInbox } = useAppState();
  const list = useV1(['listMyDigests'], listMyDigests);
  const id = routeId || list.data?.items[0]?.id;
  const run = useV1(['getReportRun', id], id ? () => getReportRun(id) : null);
  return (
    <div className="flex min-h-full max-[1023px]:flex-col">
      <nav
        aria-label="Bản tin"
        className="flex w-[260px] shrink-0 flex-col border-r border-border max-[1023px]:w-full max-[1023px]:border-r-0 max-[1023px]:border-b"
      >
        <h2 className="px-da-xl pb-da-md pt-da-xl text-foreground da-heading-3">Bản tin</h2>
        <AsyncRegion state={list} what="bản tin">
          {(page) => (
            <ul className="flex flex-col">
              {page.items.map((d) => (
                <li key={d.id}>
                  <Button
                    wrap
                    kind="ghost"
                    aria-current={d.id === id ? 'page' : undefined}
                    onClick={() => navigate('analyst', 'DIGEST', d.id)}
                    className={cn(
                      'h-auto w-full flex-col gap-[2px] rounded-none px-da-xl py-da-md text-left',
                      d.id === id ? 'bg-subtle' : 'hover:bg-subtle',
                    )}
                  >
                    <span className="flex items-center gap-da-sm text-foreground da-body-small">
                      {d.unread && (
                        <span
                          aria-label="chưa đọc"
                          className="size-[7px] shrink-0 rounded-full bg-primary"
                        />
                      )}
                      {d.title}
                    </span>
                    <span className="text-muted-foreground da-caption">{d.meta_text}</span>
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </AsyncRegion>
      </nav>
      <div className="min-w-0 flex-1 px-da-3xl pb-da-2xl pt-da-2xl">
        {list.data && list.data.items.length === 0 ? (
          <EmptyState
            title="Chưa có bản tin"
            description="Bản tin và báo cáo gửi cho bạn sẽ hiện ở đây."
          />
        ) : (
          <AsyncRegion state={run} what="bản tin">
            {(r) => (
              <Reading
                run={r}
                title={r.title ?? list.data?.items.find((d) => d.id === r.id)?.title ?? 'Bản tin'}
                onOpenDecision={() => openInbox(true)}
              />
            )}
          </AsyncRegion>
        )}
      </div>
    </div>
  );
}

function Reading({
  run,
  title,
  onOpenDecision,
}: {
  run: ReportRun;
  title: string;
  onOpenDecision: () => void;
}) {
  const empty = !run.changed && !run.kpis.length && !run.why && !run.decisions.length;
  return (
    <article className="mx-auto flex w-[680px] max-w-full flex-col gap-da-lg">
      <header className="flex flex-col gap-da-md">
        <h1 className="text-foreground da-display">{title}</h1>
        <p className="text-muted-foreground da-body-small">{run.meta_text}</p>
      </header>
      {empty && (
        <Notice tone="info">
          {run.outputs.some((o) => o.stored)
            ? 'Nội dung của bản này nằm trong tệp đã gửi qua kênh của bạn; ứng dụng chưa mở được tệp đó.'
            : 'Bản này chưa có nội dung để đọc trong ứng dụng.'}
        </Notice>
      )}
      {run.changed && (
        <>
          <h2 className="pt-da-sm text-foreground da-heading-2">Điều gì thay đổi</h2>
          <p className="text-foreground da-reading">{run.changed}</p>
        </>
      )}
      {run.kpis.length > 0 && (
        <dl className="grid grid-cols-3 overflow-hidden rounded-md border border-border max-[767px]:grid-cols-1">
          {run.kpis.map((k) => (
            <div
              key={k.label}
              className="flex flex-col gap-[2px] border-r border-border px-da-lg py-da-md last:border-r-0"
            >
              <dt className="text-muted-foreground da-caption">{k.label}</dt>
              <dd className="text-foreground da-metric">{k.value}</dd>
              <dd className={cn('da-caption', DELTA[k.tone])}>{k.delta}</dd>
            </div>
          ))}
        </dl>
      )}
      {run.why && (
        <>
          <h2 className="pt-da-sm text-foreground da-heading-2">Vì sao</h2>
          <p className="text-foreground da-reading">{run.why}</p>
        </>
      )}
      {run.decisions.length > 0 && (
        <>
          <h2 className="pt-da-sm text-foreground da-heading-2">Cần quyết định</h2>
          <ul className="flex flex-col border-t border-border">
            {run.decisions.map((d) => (
              <li
                key={d.text}
                className="flex items-center gap-da-md border-b border-border py-[10px]"
              >
                {d.hitl_id ? (
                  <Button
                    wrap
                    kind="ghost"
                    size="sm"
                    onClick={onOpenDecision}
                    className="h-auto min-w-0 flex-1 px-0 py-0 text-left text-foreground da-body underline-offset-2 hover:underline"
                  >
                    {d.text}
                  </Button>
                ) : (
                  <span className="min-w-0 flex-1 text-foreground da-body">{d.text}</span>
                )}
                <span className="shrink-0 text-muted-foreground da-caption">{d.who_text}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {run.footer_text && <p className="text-muted-foreground da-caption">{run.footer_text}</p>}
      {/* The run's rendered files; the api has no download route for them yet, so no link. */}
      {run.outputs.length > 0 && (
        <section aria-labelledby="digest-files" className="flex flex-col gap-da-sm">
          <h2 id="digest-files" className="pt-da-sm text-foreground da-heading-3">
            Tệp của bản này
          </h2>
          <ul className="flex flex-col border-t border-border">
            {run.outputs.map((o, i) => (
              <li
                key={`${o.format}-${i}`}
                className="flex items-center gap-da-md border-b border-border py-da-sm da-body-small"
              >
                <span className="min-w-0 flex-1 text-foreground">{o.format}</span>
                <span
                  className={cn(
                    'shrink-0 da-caption',
                    o.stored ? 'text-muted-foreground' : 'text-warning',
                  )}
                >
                  {o.text}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
