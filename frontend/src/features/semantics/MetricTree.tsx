import { Button } from '../../design-system/Button';
import type { MetricIdentity } from '../../lib/v1/metrics';

/*
 * "Cây chỉ số" (AN-07, after Elton's input/output metrics): which metrics this one is made of and
 * which it is part of, read off the definitions in force — so a manager sees the levers behind an
 * outcome (revenue = orders × order value) and the agent splits a change the same way when asked
 * why it moved. Nothing here is declared by hand: changing a formula changes the tree.
 */
const KIND: Record<MetricIdentity['kind'], string> = {
  sum: 'Cộng từ',
  product: 'Nhân từ',
  ratio: 'Chia từ',
};

export function MetricTree({
  madeOf,
  partOf,
  onOpen,
}: {
  madeOf: MetricIdentity[];
  partOf: MetricIdentity[];
  onOpen: (metricId: string) => void;
}) {
  if (madeOf.length === 0 && partOf.length === 0) return null;
  return (
    <section
      aria-label="Cây chỉ số"
      className="flex flex-col gap-[10px] border-b border-border py-da-xl"
    >
      <h2 className="text-foreground da-heading-3">Cây chỉ số</h2>
      <p className="m-0 text-muted-foreground da-caption">
        Đọc từ công thức các chỉ số đang dùng. Hỏi “vì sao thay đổi”, agent tách biến động theo các
        chỉ số thành phần này.
      </p>
      {madeOf.length > 0 && (
        <Group title="Được tạo thành từ" identities={madeOf} onOpen={onOpen} self="metric" />
      )}
      {partOf.length > 0 && (
        <Group title="Là thành phần của" identities={partOf} onOpen={onOpen} self="parts" />
      )}
    </section>
  );
}

function Group({
  title,
  identities,
  onOpen,
  self,
}: {
  title: string;
  identities: MetricIdentity[];
  onOpen: (metricId: string) => void;
  /** Which side of each identity is this metric: its other side is what links away. */
  self: 'metric' | 'parts';
}) {
  return (
    <div className="flex flex-col gap-da-xs">
      <p className="m-0 text-muted-foreground da-caption">{title}</p>
      <ul className="m-0 flex list-none flex-col gap-da-sm p-0">
        {identities.map((identity) => {
          const links = self === 'metric' ? identity.parts : [identity.metric];
          return (
            <li
              key={identity.text}
              className="flex flex-col gap-da-xs rounded-sm border border-border px-da-lg py-[10px]"
            >
              <span className="text-foreground da-body-small">{identity.text}</span>
              <span className="flex flex-wrap items-center gap-da-sm da-caption">
                <span className="text-muted-foreground">
                  {self === 'metric' ? KIND[identity.kind] : 'Mở'}
                </span>
                {links.map((node) => (
                  <Button
                    key={node.metric_id}
                    kind="ghost"
                    size="sm"
                    onClick={() => onOpen(node.metric_id)}
                    className="h-auto px-0 py-0 text-primary underline-offset-2 hover:underline"
                  >
                    {node.name}
                  </Button>
                ))}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
