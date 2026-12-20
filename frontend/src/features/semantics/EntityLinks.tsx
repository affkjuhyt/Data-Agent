import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import { decideEntityLink, listPendingEntityLinks } from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

/** Aliases the pipeline matched to a reference entity and a person has not yet confirmed (BR-169). */
export function EntityLinks() {
  const toast = useToast();
  const links = useV1(['listPendingEntityLinks'], listPendingEntityLinks);
  const decide = useV1Mutation(
    (vars: { id: string; status: 'confirmed' | 'rejected'; reference: string | null }) =>
      decideEntityLink(vars.id, vars.status, vars.reference),
    {
      invalidates: [['listPendingEntityLinks']],
      onSuccess: (_, { status }) =>
        toast({
          tone: 'success',
          message: status === 'confirmed' ? 'Đã xác nhận liên kết.' : 'Đã bác liên kết.',
        }),
      // A link someone else decided (409) is gone from the list once it reloads.
      onError: () => links.reload(),
    },
  );

  return (
    <section className="flex flex-col gap-da-sm rounded-md border border-border bg-card p-da-md">
      <h2 className="text-foreground da-heading-3">Liên kết thực thể chờ quyết định</h2>
      <AsyncRegion state={links} what="liên kết thực thể">
        {(page) =>
          page.items.length === 0 ? (
            <p className="text-muted-foreground da-body-small">
              Không có liên kết nào chờ quyết định.
            </p>
          ) : (
            <>
              {decide.error && (
                <Notice tone="error">Không quyết định được: {decide.error.message}</Notice>
              )}
              <ul className="flex flex-col gap-da-sm">
                {page.items.map((link) => {
                  const busy = decide.pending && decide.variables?.id === link.id;
                  return (
                    <li key={link.id} className="flex items-center gap-da-md da-body-small">
                      <span className="min-w-0 flex-1 text-foreground">
                        <span className="da-mono">{link.source_key}</span> → {link.canonical_key}
                        <span className="ml-da-sm text-muted-foreground da-caption">
                          {link.entity_type} · {link.method}
                          {link.match_score !== null && ` · ${Number(link.match_score).toFixed(2)}`}
                        </span>
                      </span>
                      <Button
                        size="sm"
                        disabled={busy || !link.reference_entity_id}
                        title={
                          link.reference_entity_id
                            ? undefined
                            : 'Chưa có thực thể tham chiếu để xác nhận (BR-169); chỉ bác được.'
                        }
                        aria-label={`Xác nhận ${link.source_key}`}
                        onClick={() =>
                          decide.run({
                            id: link.id,
                            status: 'confirmed',
                            reference: link.reference_entity_id,
                          })
                        }
                      >
                        Xác nhận
                      </Button>
                      <Button
                        kind="ghost"
                        size="sm"
                        disabled={busy}
                        aria-label={`Bác ${link.source_key}`}
                        onClick={() =>
                          decide.run({ id: link.id, status: 'rejected', reference: null })
                        }
                      >
                        Bác
                      </Button>
                    </li>
                  );
                })}
              </ul>
              {page.next_page_token && (
                <p className="text-muted-foreground da-caption">
                  Còn liên kết khác; quyết định các dòng trên để xem tiếp.
                </p>
              )}
            </>
          )
        }
      </AsyncRegion>
    </section>
  );
}
