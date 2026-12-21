import { AppLink } from '../../components/shell/AppLink';
import { Button } from '../../design-system/Button';
import type { Connector } from '../../lib/v1/sources';
import { ConnectorIcon } from './ConnectorPicker';
import { DOORS, doorOf, targetOf } from './sourceDoors';

/*
 * DeepEye's "connect data" step, limited to doors this product can read: pick a warehouse,
 * drop one monthly file, or register an ingest API. Documents stay a link, not a connector.
 */
export function DataDoors({
  connectors,
  onOpen,
}: {
  connectors: Connector[];
  onOpen: (target: { page: string; id?: string }) => void;
}) {
  const groups = DOORS.map((door) => ({
    ...door,
    items: connectors.filter((connector) => doorOf(connector.code) === door.id),
  })).filter((group) => group.items.length > 0);

  return (
    <div className="flex flex-col gap-da-xl">
      {groups.map((group) => (
        <section key={group.id} aria-label={group.title} className="flex flex-col gap-da-sm">
          <h3 className="text-foreground da-heading-3">{group.title}</h3>
          <p className="text-muted-foreground da-caption">{group.hint}</p>
          <ul className="flex flex-col gap-da-sm">
            {group.items.map((connector) => {
              const target = targetOf(connector);
              if (!target) return null;
              return (
                <li key={connector.code}>
                  <Button
                    wrap
                    kind="secondary"
                    onClick={() => onOpen(target)}
                    className="h-auto w-full justify-start gap-da-lg rounded-lg border border-border bg-card px-da-md py-da-sm text-left hover:border-border-strong hover:bg-subtle"
                  >
                    <ConnectorIcon code={connector.code} size={32} />
                    <span className="flex min-w-0 flex-col">
                      <span className="text-foreground da-body-strong">{connector.name}</span>
                      {connector.subtitle && (
                        <span className="text-muted-foreground da-caption">
                          {connector.subtitle}
                        </span>
                      )}
                    </span>
                  </Button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      <p className="text-muted-foreground da-body-small">
        Văn bản còn hiệu lực không gắn ở màn này.{' '}
        <AppLink area="data" page="DOCUMENTS" className="text-primary underline">
          Mở tài liệu
        </AppLink>
      </p>
    </div>
  );
}
