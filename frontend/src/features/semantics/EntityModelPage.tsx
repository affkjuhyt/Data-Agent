import { useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Icon } from '../../design-system/Icon';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { Button } from '../../design-system/Button';
import { Input } from '../../design-system/Input';
import { cn } from '../../lib/utils';
import { getEntity, getEntityModel, type EntityModel } from '../../lib/v1/semanticLayer';
import { useV1 } from '../../lib/v1/useV1';
import { NODE_W, layoutEntities } from './entityLayout';
import { CreateRelationshipDialog } from './CreateRelationshipDialog';
import { EntityChanges } from './EntityChanges';
import { EntityDialog } from './EntityDialog';
import { EntityLinks } from './EntityLinks';
import { RelationshipList } from './RelationshipList';

/*
 * "v3.1 · Semantic · Mô hình thực thể" (2087:8090, UC-07-02): the business concepts of a Data
 * Space and how they connect to real data — the diagram of entities with their key columns and
 * relationship cardinalities, and on the right the selected entity: its key and grain, the sources
 * it maps to, its synonyms and the metrics built on it. Nodes sit in columns by relationship
 * (entityLayout); a relationship the agent infers arrives pending review (BR-100) and is drawn
 * dashed, marked "chờ duyệt"; so is an entity not yet accepted. The canvas zooms and finds a node
 * by name. A steward creates, edits and retires entities and declares relationships, each waiting
 * for review (EntityChanges); a steward or admin_data decides the entity links waiting on a person.
 * /data/entities/<id> opens on that entity. "Nhờ agent đề xuất quan hệ" (2095:9259) has no
 * endpoint, so it is not drawn.
 */

const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5];

export default function EntityModelPage() {
  const model = useV1(['getEntityModel'], getEntityModel);
  const { routeId } = useAppState();
  return (
    <AsyncRegion state={model} what="mô hình thực thể">
      {(m) => <ModelBody key={routeId} model={m} routeId={routeId} />}
    </AsyncRegion>
  );
}

function ModelBody({ model, routeId }: { model: EntityModel; routeId?: string }) {
  const caps = useCapabilities();
  const [focus, setFocus] = useState(
    model.entities.find((e) => routeId && e.id === routeId)?.key ?? model.focus,
  );
  const [zoom, setZoom] = useState(1);
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [creatingEntity, setCreatingEntity] = useState(false);
  const detail = useV1(['getEntity', focus], () => getEntity(focus));
  const layout = useMemo(
    () => layoutEntities(model.entities, model.relationships),
    [model.entities, model.relationships],
  );
  const node = (key: string) => model.entities.find((e) => e.key === key);
  const needle = query.trim().toLowerCase();
  const matches = (e: EntityModel['entities'][number]) =>
    !needle || `${e.name} ${e.key} ${e.columns.join(' ')}`.toLowerCase().includes(needle);
  const found = model.entities.filter(matches);
  const focusFirstMatch = () => {
    const first = needle ? found[0] : undefined;
    if (!first) return;
    setFocus(first.key);
    document
      .getElementById(`entity-node-${first.key}`)
      ?.scrollIntoView?.({ block: 'center', inline: 'center' });
  };
  const step = (direction: 1 | -1) =>
    setZoom((z) => ZOOM_STEPS[ZOOM_STEPS.indexOf(z) + direction] ?? z);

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
        <div className="flex flex-wrap items-center gap-da-sm">
          <Input
            type="search"
            aria-label="Tìm thực thể"
            placeholder="Tìm thực thể hoặc cột"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && focusFirstMatch()}
            className="w-[260px]"
          />
          {needle && (
            <span className="text-muted-foreground da-caption">
              {found.length} / {model.entities.length} thực thể
            </span>
          )}
          <div className="ml-auto flex items-center gap-da-xs">
            {caps.has('steward') && (
              <Button size="sm" icon="plus" onClick={() => setCreatingEntity(true)}>
                Tạo thực thể
              </Button>
            )}
            <Button
              kind="ghost"
              size="sm"
              aria-label="Thu nhỏ"
              disabled={zoom === ZOOM_STEPS[0]}
              onClick={() => step(-1)}
            >
              −
            </Button>
            <span className="w-[44px] text-center da-caption" aria-live="polite">
              {Math.round(zoom * 100)}%
            </span>
            <Button
              kind="ghost"
              size="sm"
              aria-label="Phóng to"
              disabled={zoom === ZOOM_STEPS[ZOOM_STEPS.length - 1]}
              onClick={() => step(1)}
            >
              +
            </Button>
          </div>
        </div>
        <div className="overflow-auto rounded-md border border-border bg-card">
          <div style={{ width: layout.width * zoom, height: layout.height * zoom }}>
            <div
              role="group"
              aria-label="Sơ đồ thực thể"
              className="relative origin-top-left"
              style={{ width: layout.width, height: layout.height, transform: `scale(${zoom})` }}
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
                    wrap
                    kind="ghost"
                    size="sm"
                    key={e.key}
                    id={`entity-node-${e.key}`}
                    type="button"
                    aria-pressed={e.key === focus}
                    onClick={() => setFocus(e.key)}
                    className={cn(
                      'absolute h-auto flex-col overflow-hidden rounded-md border bg-card p-0 text-left',
                      e.draft && 'border-dashed',
                      !matches(e) && 'opacity-30',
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
                      {e.draft && (
                        <span className="text-muted-foreground da-caption">
                          {e.pending ? 'nháp · chờ duyệt' : 'nháp'}
                        </span>
                      )}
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
        {(caps.has('admin_data') || caps.has('steward')) && <EntityLinks />}
      </div>
      {creatingEntity && (
        <EntityDialog mode="create" onCreated={setFocus} onClose={() => setCreatingEntity(false)} />
      )}
      {creating && (
        <CreateRelationshipDialog
          entities={model.entities}
          initialKey={focus}
          onClose={() => setCreating(false)}
        />
      )}
      <aside className="flex w-[360px] shrink-0 flex-col gap-da-md border-l border-border px-da-lg pt-da-lg max-[1023px]:w-full max-[1023px]:border-l-0">
        <AsyncRegion state={detail} what="thực thể">
          {(d) => (
            <>
              <div className="flex items-center gap-da-sm">
                <h2 className="min-w-0 flex-1 text-foreground da-heading-2">{d.name}</h2>
                {caps.has('steward') && (
                  <Button size="sm" icon="plus" onClick={() => setCreating(true)}>
                    Tạo quan hệ
                  </Button>
                )}
              </div>
              <p className="text-muted-foreground da-body-small">{d.description}</p>
              {caps.has('steward') && <EntityChanges entity={d} />}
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
              <FieldList
                title="Chiều"
                rows={d.dimensions.map((x) => ({
                  id: x.id,
                  name: x.name,
                  detail: [x.code, x.is_time && 'thời gian'].filter(Boolean).join(' · '),
                }))}
              />
              <FieldList
                title="Measure"
                rows={d.measures.map((x) => ({
                  id: x.id,
                  name: x.name,
                  detail: [x.code, x.aggregation, x.additivity, x.unit].filter(Boolean).join(' · '),
                }))}
              />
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

function FieldList({
  title,
  rows,
}: {
  title: string;
  rows: { id: string; name: string; detail: string }[];
}) {
  if (rows.length === 0) return null;
  return (
    <>
      <h3 className="text-muted-foreground da-overline">
        {title} · {rows.length}
      </h3>
      <ul aria-label={title} className="flex flex-col gap-da-xs da-body-small">
        {rows.map((r) => (
          <li key={r.id} className="flex items-baseline gap-da-sm">
            <span className="text-foreground">{r.name}</span>
            <span className="text-muted-foreground da-mono">{r.detail}</span>
          </li>
        ))}
      </ul>
    </>
  );
}
