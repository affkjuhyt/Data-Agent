import { useMemo, useState } from 'react';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Icon } from '../../design-system/Icon';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { Button } from '../../design-system/Button';
import { cn } from '../../lib/utils';
import { getEntity, getEntityModel, type EntityModel } from '../../lib/v1/semanticLayer';
import { useV1 } from '../../lib/v1/useV1';
import { NODE_W, layoutEntities } from './entityLayout';
import { RelationshipList } from './RelationshipList';

/*
 * "v3.1 · Semantic · Mô hình thực thể" (2087:8090, UC-07-02): the business concepts of a Data
 * Space and how they connect to real data — the diagram of entities with their key columns and
 * relationship cardinalities, and on the right the selected entity: its key and grain, the sources
 * it maps to, its synonyms and the metrics built on it. Nodes sit in columns by relationship
 * (entityLayout); a relationship the agent infers arrives pending review (BR-100) and is drawn
 * dashed, marked "chờ duyệt". "Thêm thực thể" and "Nhờ agent đề xuất quan hệ" (2095:9259) have
 * no endpoint, so neither is drawn.
 */

export default function EntityModelPage() {
  const model = useV1(['getEntityModel'], getEntityModel);
  return (
    <AsyncRegion state={model} what="mô hình thực thể">
      {(m) => <ModelBody model={m} />}
    </AsyncRegion>
  );
}

function ModelBody({ model }: { model: EntityModel }) {
  const [focus, setFocus] = useState(model.focus);
  const detail = useV1(['getEntity', focus], () => getEntity(focus));
  const layout = useMemo(
    () => layoutEntities(model.entities, model.relationships),
    [model.entities, model.relationships],
  );
  const node = (key: string) => model.entities.find((e) => e.key === key);

  return (
    <div className="flex min-h-full max-[1023px]:flex-col">
      <div className="flex min-w-0 flex-1 flex-col gap-da-md px-da-xl pb-da-2xl pt-da-lg">
        <PageHeader
          breadcrumb={['Dữ liệu', 'Ngữ nghĩa', 'Mô hình thực thể']}
          title={`Mô hình thực thể · ${model.title}`}
        />
        <Notice tone="info">
          Thực thể là các khái niệm nghiệp vụ (khách hàng, đơn hàng…) và cách chúng nối với dữ liệu
          thật — agent dựa vào đây để hiểu câu hỏi.
        </Notice>
        <div className="overflow-auto rounded-md border border-border bg-card">
          <div
            role="group"
            aria-label="Sơ đồ thực thể"
            className="relative"
            style={{ width: layout.width, height: layout.height }}
          >
            <svg
              aria-hidden
              className="absolute inset-0"
              width={layout.width}
              height={layout.height}
            >
              {layout.edges.map((edge) => (
                <path
                  key={`${edge.from}-${edge.to}`}
                  d={edge.d}
                  fill="none"
                  stroke="var(--border-strong)"
                  strokeWidth={1}
                  strokeDasharray={edge.pending ? '4 3' : undefined}
                />
              ))}
            </svg>
            {layout.edges.map((edge) => (
              <span
                key={`label-${edge.from}-${edge.to}`}
                className="absolute -translate-x-1/2 -translate-y-1/2 bg-card px-da-xs text-muted-foreground da-caption"
                style={{ left: edge.labelX, top: edge.labelY }}
              >
                {edge.pending ? `${edge.cardinality} · chờ duyệt` : edge.cardinality}
              </span>
            ))}
            {layout.nodes.map((placed) => {
              const e = node(placed.key);
              if (!e) return null;
              return (
                <Button
                  kind="ghost"
                  size="sm"
                  key={e.key}
                  type="button"
                  aria-pressed={e.key === focus}
                  onClick={() => setFocus(e.key)}
                  className={cn(
                    'absolute h-auto flex-col overflow-hidden rounded-md border bg-card p-0 text-left',
                    e.key === focus
                      ? 'border-primary'
                      : 'border-border-strong hover:border-primary',
                  )}
                  style={{ left: placed.x, top: placed.y, width: NODE_W, height: placed.height }}
                >
                  <span className="flex flex-col border-b border-border bg-subtle px-da-sm py-da-xs">
                    <span
                      className={cn(
                        'da-body-small',
                        e.key === focus ? 'text-primary' : 'text-foreground',
                      )}
                    >
                      {e.name}
                    </span>
                    <span className="text-muted-foreground da-caption">{e.source_text}</span>
                  </span>
                  {e.columns.map((c) => (
                    <span key={c} className="px-da-sm py-[3px] text-foreground da-mono">
                      {c}
                    </span>
                  ))}
                </Button>
              );
            })}
          </div>
        </div>
      </div>
      <aside className="flex w-[360px] shrink-0 flex-col gap-da-md border-l border-border px-da-lg pt-da-lg max-[1023px]:w-full max-[1023px]:border-l-0">
        <AsyncRegion state={detail} what="thực thể">
          {(d) => (
            <>
              <h2 className="text-foreground da-heading-2">{d.name}</h2>
              <p className="text-muted-foreground da-body-small">{d.description}</p>
              <dl className="flex flex-col gap-da-sm da-body-small">
                {d.facts.map((f) => (
                  <div key={f.label} className="flex gap-da-md">
                    <dt className="w-[80px] shrink-0 text-muted-foreground da-caption">
                      {f.label}
                    </dt>
                    <dd className="text-foreground">{f.value}</dd>
                  </div>
                ))}
              </dl>
              <h3 className="text-muted-foreground da-overline">Ánh xạ nguồn</h3>
              <ul className="flex flex-col gap-da-sm da-body-small">
                {d.sources.map((s) => (
                  <li key={s.label} className="flex items-center gap-da-sm">
                    <Icon name="database" className="text-muted-foreground" />
                    <span className="min-w-0 flex-1 text-foreground">{s.label}</span>
                    {s.tone === 'neutral' ? (
                      <Badge tone="neutral">{s.role}</Badge>
                    ) : (
                      <StatusChip tone={s.tone}>{s.role}</StatusChip>
                    )}
                  </li>
                ))}
              </ul>
              {d.synonyms.length > 0 && (
                <>
                  <h3 className="text-muted-foreground da-overline">Từ đồng nghĩa</h3>
                  <p className="flex flex-wrap gap-x-da-md gap-y-da-xs da-body-small">
                    {d.synonyms.map((s) => (
                      <StatusChip key={s} tone="success">
                        {s}
                      </StatusChip>
                    ))}
                  </p>
                </>
              )}
              {d.metrics.length > 0 && (
                <>
                  <h3 className="text-muted-foreground da-overline">
                    Chỉ số dựa trên thực thể này
                  </h3>
                  <p className="flex flex-wrap items-center gap-x-da-md gap-y-da-xs da-body-small">
                    {d.metrics.map((m) => (
                      <StatusChip key={m} tone="success">
                        {m}
                      </StatusChip>
                    ))}
                    {d.more_metrics > 0 && <Badge tone="neutral">+ {d.more_metrics} chỉ số</Badge>}
                  </p>
                </>
              )}
              <RelationshipList rows={d.relationships} />
            </>
          )}
        </AsyncRegion>
      </aside>
    </div>
  );
}
