import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { KindTile, kindIcon, type ObjectKind } from '../../design-system/KindTile';
import { folds } from '../../lib/fold';
import { cn } from '../../lib/utils';
import {
  getLineage,
  listLineageTargets,
  type LineageGraph,
  type LineageNode,
  type LineageTarget,
} from '../../lib/v1/dataPrep';
import { useV1 } from '../../lib/v1/useV1';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import {
  NODE_H,
  NODE_W,
  layoutLineage,
  lineageToSvg,
  type LineageLayout,
  type LineageSvgTheme,
} from './lineageLayout';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';

/*
 * What a table, metric or report is built from and what uses it (pattern D). Opened without an
 * object it asks for one rather than drawing the Data Space's first table, which has nothing to do
 * with where the reader came from.
 */
const NODE_KIND: Record<LineageNode['kind'], ObjectKind> = {
  source: 'source',
  raw_table: 'dataset',
  pipeline_table: 'pipeline',
  mart: 'dataset',
  metric: 'model',
  report: 'document',
  agent: 'agent',
};

export default function LineagePage() {
  const { navigate, routeId } = useAppState();
  const graph = useV1(['getLineage', routeId], routeId ? () => getLineage(routeId) : null);
  const [picking, setPicking] = useState(false);

  const forbidden = forbiddenOf(graph.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Dòng dữ liệu']}
        title={routeId && graph.data ? `${graph.data.title} đi từ đâu` : 'Dòng dữ liệu'}
        description="Chọn một bảng, chỉ số hoặc báo cáo để xem nó được tạo từ những nguồn và bước nào"
        actions={
          <>
            <Button onClick={() => setPicking(true)}>Đổi đối tượng</Button>
            <Button
              kind="ghost"
              disabled={!routeId || !graph.data}
              onClick={() => graph.data && exportSvg(graph.data)}
            >
              Xuất sơ đồ
            </Button>
          </>
        }
      />
      {routeId ? (
        <AsyncRegion state={graph} what="dòng dữ liệu" skeletonRows={6}>
          {(g) => <LineageView key={g.focus_id} graph={g} />}
        </AsyncRegion>
      ) : (
        <EmptyState
          className="m-8"
          icon="lineage"
          title="Chọn một đối tượng để xem dòng dữ liệu"
          description="Dòng dữ liệu vẽ những nguồn và bước tạo ra một bảng, và những gì đang dùng nó."
          action={<Button onClick={() => setPicking(true)}>Chọn đối tượng</Button>}
        />
      )}
      <TargetDialog
        open={picking}
        current={
          routeId && graph.data ? { id: graph.data.target_id, label: graph.data.title } : undefined
        }
        onClose={() => setPicking(false)}
        onPick={(id) => {
          setPicking(false);
          navigate('data', 'LINEAGE', id);
        }}
      />
    </div>
  );
}

const MIN_SCALE = 0.5;
const MAX_SCALE = 2;

const EDGE = {
  plain: 'var(--border-strong)',
  late: 'var(--warning)',
  picked: 'var(--ring)',
} as const;

function nextScale(current: number, delta: number) {
  const stepped = Math.round((current + delta) * 4) / 4;
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, stepped));
}

/** The page a node opens on; a report or an agent has none in this area. */
const OPEN_PAGE: Partial<Record<LineageNode['kind'], string>> = {
  source: 'SOURCE',
  raw_table: 'TABLE',
  pipeline_table: 'TABLE',
  mart: 'TABLE',
  metric: 'METRIC',
};

function LineageView({ graph }: { graph: LineageGraph }) {
  const { navigate } = useAppState();
  const layout = useMemo<LineageLayout>(() => layoutLineage(graph), [graph]);
  const [scale, setScale] = useState(1);
  const canvas = useRef<HTMLDivElement>(null);
  /** Scrolls a node to the middle of the frame at the scale given. */
  const bringIntoView = (id: string, at: number) => {
    const box = canvas.current;
    const target = layout.nodes.find((n) => n.id === id);
    if (!box || !target) return;
    box.scrollLeft = Math.max(0, (target.x + NODE_W / 2) * at - box.clientWidth / 2);
    box.scrollTop = Math.max(0, (target.y + NODE_H / 2) * at - box.clientHeight / 2);
  };
  // Opens fitted to the frame (never larger than life); a graph too wide even at the floor
  // scale opens on its focus, not on its left edge. Before paint, so 100% never flashes.
  const fit = () => {
    const box = canvas.current;
    if (!box || box.clientWidth === 0) return;
    const next = Math.max(
      MIN_SCALE,
      Math.min(1, (box.clientWidth - 16) / layout.width, (box.clientHeight - 16) / layout.height),
    );
    setScale(next);
    requestAnimationFrame(() => bringIntoView(graph.focus_id, next));
  };
  useLayoutEffect(fit, [layout.width, layout.height]);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<
    { kind: 'node'; id: string } | { kind: 'edge'; from: string; to: string }
  >({ kind: 'node', id: graph.focus_id });
  const node =
    selected.kind === 'node'
      ? (layout.nodes.find((n) => n.id === selected.id) ?? layout.nodes.find((n) => n.focus))
      : undefined;
  const edge =
    selected.kind === 'edge'
      ? layout.edges.find((e) => e.from === selected.from && e.to === selected.to)
      : undefined;
  const labelOf = (id: string) => layout.nodes.find((n) => n.id === id)?.label ?? id;

  return (
    <div className="flex min-h-0 flex-1 max-[1023px]:flex-col">
      <div className="flex min-w-0 flex-1 flex-col bg-background">
        <div className="flex items-center gap-1.5 border-b border-border px-3 py-1.5">
          <Button
            kind="ghost"
            disabled={scale <= MIN_SCALE}
            onClick={() => setScale((current) => nextScale(current, -0.25))}
          >
            Thu nhỏ
          </Button>
          <span className="text-muted-foreground da-caption">{Math.round(scale * 100)}%</span>
          <Button
            kind="ghost"
            disabled={scale >= MAX_SCALE}
            onClick={() => setScale((current) => nextScale(current, 0.25))}
          >
            Phóng to
          </Button>
          <Button kind="ghost" onClick={fit}>
            Vừa khung
          </Button>
          <span className="flex-1" />
          <Input
            icon="search"
            aria-label="Tìm trong sơ đồ"
            placeholder="Tìm bảng, chỉ số…"
            className="w-[240px]"
            value={query}
            onChange={(event) => {
              const text = event.target.value;
              setQuery(text);
              const found = text.trim()
                ? layout.nodes.find((n) => folds(n.label, text.trim()))
                : undefined;
              if (found) {
                setSelected({ kind: 'node', id: found.id });
                bringIntoView(found.id, scale);
              }
            }}
          />
        </div>
        <div
          ref={canvas}
          className="min-h-0 flex-1 overflow-auto bg-[radial-gradient(var(--border)_1px,transparent_1px)] [background-size:16px_16px]"
        >
          <div style={{ width: layout.width * scale, height: layout.height * scale }}>
            <div
              role="group"
              aria-label="Sơ đồ dòng dữ liệu"
              className="relative isolate"
              style={{
                width: layout.width,
                height: layout.height,
                transform: `scale(${scale})`,
                transformOrigin: 'top left',
              }}
            >
              {layout.nodes.map((n) => (
                <Button
                  wrap
                  key={n.id}
                  kind="ghost"
                  aria-pressed={n.id === node?.id}
                  onClick={() => setSelected({ kind: 'node', id: n.id })}
                  style={{ left: n.x, top: n.y, width: NODE_W, height: NODE_H }}
                  className={cn(
                    'absolute z-10 h-auto flex-row items-center gap-2 overflow-hidden rounded-md border bg-card px-2 py-1.5 text-left',
                    n.focus
                      ? 'border-foreground shadow-[inset_0_0_0_0.5px_var(--foreground)]'
                      : n.late
                        ? 'border-warning'
                        : 'border-border',
                    n.id === node?.id && !n.focus && 'ring-2 ring-ring',
                  )}
                >
                  <KindTile kind={NODE_KIND[n.kind]} />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-[13px] font-medium text-foreground">
                      {n.label}
                    </span>
                    <span
                      className={cn(
                        'truncate text-[12px]',
                        n.late ? 'text-warning' : 'text-muted-foreground',
                      )}
                    >
                      {n.detail_text}
                    </span>
                  </span>
                </Button>
              ))}
              <svg width={layout.width} height={layout.height} className="absolute inset-0 z-0">
                <defs>
                  {(['plain', 'late', 'picked'] as const).map((tone) => (
                    <marker
                      key={tone}
                      id={`lineage-arrow-${tone}`}
                      viewBox="0 0 8 8"
                      refX="7"
                      refY="4"
                      markerWidth="8"
                      markerHeight="8"
                      orient="auto"
                    >
                      <path d="M0,0 L8,4 L0,8 z" style={{ fill: EDGE[tone] }} />
                    </marker>
                  ))}
                </defs>
                {layout.edges.map((e) => {
                  const pressed =
                    selected.kind === 'edge' && selected.from === e.from && selected.to === e.to;
                  const tone = pressed ? 'picked' : e.late ? 'late' : 'plain';
                  const pick = () => setSelected({ kind: 'edge', from: e.from, to: e.to });
                  return (
                    <g
                      key={`${e.from}-${e.to}`}
                      role="button"
                      tabIndex={0}
                      aria-pressed={pressed}
                      aria-label={`Từ ${labelOf(e.from)} đến ${labelOf(e.to)}`}
                      style={{ '--edge': EDGE[tone] } as CSSProperties}
                      className="cursor-pointer outline-none [&:focus-visible>path:last-of-type]:[stroke-width:2.5] [&:focus-visible>path:last-of-type]:[stroke:var(--ring)]"
                      onClick={pick}
                      onKeyDown={(event) => {
                        if (event.key !== 'Enter' && event.key !== ' ') return;
                        event.preventDefault();
                        pick();
                      }}
                    >
                      <path d={e.d} fill="none" stroke="transparent" strokeWidth={12} />
                      <path
                        d={e.d}
                        fill="none"
                        strokeWidth={pressed ? 2 : 1.25}
                        markerEnd={`url(#lineage-arrow-${tone})`}
                        className="[stroke:var(--edge)]"
                      />
                    </g>
                  );
                })}
              </svg>
            </div>
          </div>
        </div>
      </div>
      <aside
        aria-label="Chi tiết"
        className="flex w-[340px] shrink-0 flex-col gap-2.5 border-l border-border px-6 pt-5 max-[1023px]:w-full"
      >
        {edge && (
          <>
            <h2 className="text-foreground da-heading-3">
              {labelOf(edge.from)} → {labelOf(edge.to)}
            </h2>
            <p className="text-foreground da-body-small">
              Dữ liệu đi từ {labelOf(edge.from)} sang {labelOf(edge.to)}.
            </p>
            {edge.late && (
              <p className="text-warning da-body-small">Nguồn của đường này đang trễ.</p>
            )}
          </>
        )}
        {node && (
          <>
            <h2 className="text-foreground da-heading-3">{node.label}</h2>
            <div className="flex flex-wrap gap-2">
              {OPEN_PAGE[node.kind] && (
                <Button size="sm" onClick={() => navigate('data', OPEN_PAGE[node.kind]!, node.id)}>
                  Mở
                </Button>
              )}
              {!node.focus && (
                <Button size="sm" kind="ghost" onClick={() => navigate('data', 'LINEAGE', node.id)}>
                  Dòng dữ liệu từ đây
                </Button>
              )}
            </div>
            {node.facts.length === 0 && (
              <p className="text-muted-foreground da-body-small">{node.detail_text}</p>
            )}
            <dl className="flex flex-col gap-2.5">
              {node.facts.map((f) => (
                <div key={f.label} className="flex flex-col gap-0.5 pb-1.5">
                  <dt className="text-muted-foreground da-caption">{f.label}</dt>
                  <dd className="text-foreground da-body-small">{f.text}</dd>
                </div>
              ))}
            </dl>
          </>
        )}
        <p className="text-muted-foreground da-caption">
          Bấm một nút hoặc một đường nối để xem chi tiết. Đường đi từ nguồn trễ tô màu cảnh báo.
        </p>
      </aside>
    </div>
  );
}

function exportSvg(graph: LineageGraph) {
  const css = getComputedStyle(document.documentElement);
  const token = (name: string) => css.getPropertyValue(name).trim() || 'currentColor';
  const tiles = Object.fromEntries(
    Object.entries(NODE_KIND).map(([nodeKind, kind]) => [
      nodeKind,
      { color: token(`--kind-${kind}`), icon: iconMarkup(kind) },
    ]),
  ) as LineageSvgTheme['tiles'];
  const svg = lineageToSvg(layoutLineage(graph), {
    card: token('--card'),
    border: token('--border-strong'),
    foreground: token('--foreground'),
    muted: token('--muted-foreground'),
    warning: token('--warning'),
    background: token('--background'),
    font: token('--font-sans'),
    tiles,
  });
  const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `dong-du-lieu-${graph.target_id}.svg`;
  a.click();
  URL.revokeObjectURL(url);
}

// The icons are React components; rendering one off-screen is how its SVG becomes text.
function iconMarkup(kind: ObjectKind) {
  const Icon = kindIcon(kind);
  const host = document.createElement('div');
  const root = createRoot(host);
  flushSync(() => root.render(<Icon size={16} strokeWidth={1.5} />));
  const markup = host.innerHTML;
  root.unmount();
  return markup;
}

// Typing waits this long before it searches, so a word costs one call, not one per key.
const SEARCH_DELAY_MS = 250;

interface TargetList {
  items: LineageTarget[];
  next_page_token: string;
  loading: boolean;
  failed: boolean;
}

const NO_TARGETS: TargetList = { items: [], next_page_token: '', loading: true, failed: false };

/*
 * The picker searches the Data Space's datasets on the api (?q) and pages through them: a space
 * holds more of them than one list can carry, and every one must be reachable.
 */
function TargetDialog({
  open,
  current,
  onClose,
  onPick,
}: {
  open: boolean;
  current: { id: string; label: string } | undefined;
  onClose: () => void;
  onPick: (id: string) => void;
}) {
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState('');
  const [list, setList] = useState<TargetList>(NO_TARGETS);
  const [value, setValue] = useState<string | null>(null);
  const searched = useRef(q);
  const chosen = value ?? current?.id ?? null;

  useEffect(() => {
    if (open) return;
    setTyped('');
    setQ('');
    setValue(null);
  }, [open]);

  useEffect(() => {
    const wait = setTimeout(() => setQ(typed.trim()), SEARCH_DELAY_MS);
    return () => clearTimeout(wait);
  }, [typed]);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    searched.current = q;
    setList(NO_TARGETS);
    listLineageTargets({ q })
      .then((page) => alive && setList({ ...page, loading: false, failed: false }))
      .catch(() => alive && setList({ ...NO_TARGETS, loading: false, failed: true }));
    return () => {
      alive = false;
    };
  }, [open, q]);

  const more = () => {
    const forQ = q;
    setList((l) => ({ ...l, loading: true }));
    listLineageTargets({ q: forQ, page_token: list.next_page_token })
      .then(
        (page) =>
          searched.current === forQ &&
          setList((l) => ({
            items: [...l.items, ...page.items],
            next_page_token: page.next_page_token,
            loading: false,
            failed: false,
          })),
      )
      .catch(
        () => searched.current === forQ && setList((l) => ({ ...l, loading: false, failed: true })),
      );
  };

  return (
    <Dialog
      open={open}
      title="Đổi đối tượng"
      onClose={onClose}
      footer={
        <>
          <Button kind="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button kind="primary" disabled={!chosen} onClick={() => chosen && onPick(chosen)}>
            Xem dòng dữ liệu
          </Button>
        </>
      }
    >
      <Field label="Bảng, chỉ số hoặc báo cáo">
        <Input
          type="search"
          icon="search"
          aria-label="Tìm đối tượng"
          placeholder="Tìm theo tên…"
          className="w-full"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
      </Field>
      {current && <p className="text-muted-foreground da-caption">Đang xem: {current.label}</p>}
      <ul
        role="listbox"
        aria-label="Đối tượng"
        className="flex max-h-72 flex-col overflow-y-auto rounded-md border border-border p-1"
      >
        {list.items.map((t) => (
          <li
            key={t.id}
            role="option"
            aria-selected={t.id === chosen}
            tabIndex={0}
            onClick={() => setValue(t.id)}
            onKeyDown={(e) => {
              if (e.key !== 'Enter' && e.key !== ' ') return;
              e.preventDefault();
              setValue(t.id);
            }}
            className={cn(
              'flex h-8 cursor-pointer items-center rounded-sm px-2 da-body-small',
              t.id === chosen ? 'bg-accent text-primary' : 'text-foreground hover:bg-subtle',
            )}
          >
            <span className="min-w-0 flex-1 truncate">{t.label}</span>
          </li>
        ))}
        {!list.loading && !list.failed && list.items.length === 0 && (
          <li className="px-2 py-1.5 text-muted-foreground da-caption">Không có đối tượng khớp</li>
        )}
      </ul>
      {list.failed && <Notice tone="error">Không tải được danh sách đối tượng.</Notice>}
      {list.loading ? (
        <p className="text-muted-foreground da-caption">Đang tải…</p>
      ) : (
        list.next_page_token && (
          <Button kind="ghost" onClick={more}>
            Xem thêm
          </Button>
        )
      )}
    </Dialog>
  );
}
