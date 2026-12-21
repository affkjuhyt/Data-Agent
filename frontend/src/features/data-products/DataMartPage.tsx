import { useEffect, useState, type CSSProperties } from 'react';
import { useAppState } from '../../AppStateContext';
import { AppLink } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { useToast } from '../../design-system/Toast';
import { formatDateTime } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  createDataProduct,
  getMart,
  listMarts,
  publishDataProduct,
  type DataMart,
  type MartTable,
} from '../../lib/v1/dataProducts';
import { useV1 } from '../../lib/v1/useV1';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { CreateMartDialog } from './CreateMartDialog';
import { SuggestMartDialog } from './SuggestMartDialog';

/*
 * UC-06-06: one mart at a time. The list is every mart of the Data Space (the route without an id
 * opens the first). The star is the model — every dimension, not the six slots the frame was
 * drawn with — and the profile is the DataMartView itself: grain, measures, relations, the
 * relation check, and the contract a publish would commit to.
 */

const STATUS_LABEL: Record<DataMart['status'], string> = {
  draft: 'Nháp',
  active: 'Đang dùng',
  retired: 'Ngừng',
};

const AGG_LABEL: Record<string, string> = { sum: 'tổng', avg: 'trung bình', count: 'đếm' };

const relationFailureText = (failure: string): string => {
  const unmatched = /^(.*) → (.*) is not an active relationship of the fact$/.exec(failure);
  if (unmatched)
    return `${unmatched[1]} → ${unmatched[2]} không phải liên kết đang bật của bảng sự kiện.`;
  if (failure === 'relation is an object') return 'Quan hệ không đúng dạng.';
  return failure;
};

const checkHeadline = (mart: DataMart): string => {
  const relation = mart.checks.find((check) => check.kind === 'relation');
  if (mart.relation_check_passed) return 'Đã kiểm tra liên kết';
  if (relation && !relation.passed) return 'Kiểm tra liên kết thất bại';
  return 'Đang chờ kiểm tra liên kết';
};

const listCheck = (mart: DataMart): string => {
  if (mart.relation_check_passed) return 'Đã kiểm tra';
  return mart.checks.some((check) => check.kind === 'relation' && !check.passed)
    ? 'Chưa đạt'
    : 'Chờ kiểm tra';
};

export default function DataMartPage() {
  const { routeId, navigate } = useAppState();
  const marts = useV1(['listMarts'], listMarts);
  const id = routeId ?? marts.data?.items[0]?.id;
  const [creating, setCreating] = useState(false);

  return (
    <>
      {id ? (
        <MartView id={id} marts={marts.data?.items ?? []} onCreate={() => setCreating(true)} />
      ) : (
        <div className="px-da-3xl py-da-2xl">
          <AsyncRegion
            state={marts}
            what="data mart"
            isEmpty={(data) => data.items.length === 0}
            empty={
              <EmptyState
                icon="database"
                title="Chưa có data mart"
                description="Tạo từ bảng sự kiện trong catalog; chiều lấy từ các liên kết đã duyệt."
                action={
                  <Button kind="primary" onClick={() => setCreating(true)}>
                    Tạo data mart
                  </Button>
                }
              />
            }
          >
            {() => null}
          </AsyncRegion>
        </div>
      )}
      <CreateMartDialog
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(next) => {
          setCreating(false);
          marts.reload();
          navigate('data', 'DATA_MARTS', next);
        }}
      />
    </>
  );
}

function MartView({
  id,
  marts,
  onCreate,
}: {
  id: string;
  marts: DataMart[];
  onCreate: () => void;
}) {
  const { navigate } = useAppState();
  const mart = useV1(['getMart', id], () => getMart(id));
  const toast = useToast();
  const [suggesting, setSuggesting] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [publishError, setPublishError] = useState<string>();
  const [reviewing, setReviewing] = useState(false);
  const [checking, setChecking] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const m = mart.data;

  useEffect(() => setSelected(null), [id]);

  const publish = async () => {
    if (!m) return;
    setPublishing(true);
    setPublishError(undefined);
    try {
      const created = await createDataProduct({
        mart_id: m.id,
        name: m.product_draft.name,
        version: m.product_draft.version,
      });
      const done = await publishDataProduct(created.id);
      setReviewing(false);
      // Figma Toast · published (2094:7831) and · certSent (2094:7844); "Xem" opens the product.
      const view = { label: 'Xem', onClick: () => navigate('data', 'DATA_PRODUCTS', done.id) };
      toast(
        done.status === 'published'
          ? { tone: 'success', message: 'Đã xuất bản · người dùng nhận thông báo', action: view }
          : {
              tone: 'success',
              message: `Đã gửi chứng nhận ${done.name} v${done.version} · chờ chủ sở hữu`,
              action: view,
            },
      );
    } catch (e) {
      setPublishError((e as Error).message);
    } finally {
      setPublishing(false);
    }
  };

  const forbidden = forbiddenOf(mart.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  const blocked = !m?.relation_check_passed;
  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Data mart', m?.name ?? '…']}
        title={m?.name ?? 'Data mart'}
        description={m?.summary_text}
        actions={
          <>
            <Button kind="secondary" disabled={!m} onClick={() => setChecking(true)}>
              Kiểm tra
            </Button>
            <Button
              kind="primary"
              disabled={blocked}
              title={
                m && !m.relation_check_passed
                  ? 'Kiểm tra liên kết chưa đạt, chưa phát hành được.'
                  : undefined
              }
              onClick={() => {
                setPublishError(undefined);
                setReviewing(true);
              }}
            >
              Phát hành sản phẩm dữ liệu
            </Button>
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col min-[1024px]:flex-row">
        <nav
          aria-label="Data mart"
          className="flex w-full shrink-0 flex-col gap-da-xs border-b border-border p-da-md min-[1024px]:w-[240px] min-[1024px]:border-b-0 min-[1024px]:border-r"
        >
          {marts.map((item) => (
            <AppLink
              key={item.id}
              area="data"
              page="DATA_MARTS"
              id={item.id}
              aria-current={item.id === id ? 'page' : undefined}
              className={cn(
                'flex flex-col gap-[2px] rounded-md px-da-md py-da-sm',
                item.id === id ? 'bg-accent' : 'hover:bg-subtle',
              )}
            >
              <span className="truncate text-foreground da-body-small">{item.name}</span>
              <span className="text-muted-foreground da-caption">
                {STATUS_LABEL[item.status]} · {listCheck(item)}
              </span>
            </AppLink>
          ))}
          <Button kind="secondary" size="sm" className="mt-da-sm" onClick={onCreate}>
            Tạo data mart
          </Button>
        </nav>
        <div className="min-w-0 flex-1 overflow-auto bg-background p-da-lg">
          <AsyncRegion state={mart} what="data mart" skeletonRows={6}>
            {(data) => (
              <StarModel
                mart={data}
                selected={selected}
                onSelect={setSelected}
                onSuggestion={() => setSuggesting(true)}
              />
            )}
          </AsyncRegion>
        </div>
        {m && <MartProfile mart={m} selected={selected} />}
      </div>
      {m?.suggestion && (
        <SuggestMartDialog
          open={suggesting}
          mart={m}
          onClose={() => setSuggesting(false)}
          onApplied={() => {
            setSuggesting(false);
            mart.reload();
          }}
        />
      )}
      {m && (
        <>
          <CheckDialog open={checking} mart={m} onClose={() => setChecking(false)} />
          <PublishDialog
            open={reviewing}
            mart={m}
            publishing={publishing}
            error={publishError}
            onClose={() => setReviewing(false)}
            onConfirm={publish}
          />
        </>
      )}
    </div>
  );
}

function MartProfile({ mart, selected }: { mart: DataMart; selected: string | null }) {
  const picked =
    selected === 'fact'
      ? mart.fact
      : (mart.dimensions.find((dimension) => dimension.name === selected) ?? null);
  const failures = mart.checks.flatMap((check) => check.failures);
  return (
    <aside
      aria-label="Hồ sơ data mart"
      className="flex w-full shrink-0 flex-col gap-[10px] border-t border-border px-da-2xl py-da-lg min-[1024px]:w-[380px] min-[1024px]:border-l min-[1024px]:border-t-0"
    >
      <Badge
        tone={
          mart.status === 'active' ? 'success' : mart.status === 'retired' ? 'warning' : 'neutral'
        }
      >
        {STATUS_LABEL[mart.status]}
      </Badge>
      {picked && (
        <div className="flex flex-col gap-[2px]">
          <h2 className="text-foreground da-heading-3">Đang chọn</h2>
          <p className="text-foreground da-mono">{picked.name}</p>
          {picked.lines.map((line) => (
            <p key={line} className="text-muted-foreground da-caption">
              {line}
            </p>
          ))}
        </div>
      )}
      <Fact label="Hạt" value={mart.grain || '—'} />
      <div className="flex flex-col gap-[2px] pb-da-sm">
        <p className="text-muted-foreground da-caption">Bảng sự kiện</p>
        {mart.fact_dataset_id ? (
          <AppLink
            area="data"
            page="TABLE"
            id={mart.fact_dataset_id}
            className="text-primary da-body-small"
          >
            {mart.fact.name}
          </AppLink>
        ) : (
          <p className="text-foreground da-body-small">{mart.fact.name}</p>
        )}
      </div>
      <h2 className="text-foreground da-heading-3">Độ đo</h2>
      {mart.measure_rows.length === 0 ? (
        <p className="text-muted-foreground da-body-small">Chưa có độ đo.</p>
      ) : (
        mart.measure_rows.map((measure) => (
          <p key={measure.name} className="text-foreground da-body-small">
            {measure.agg
              ? `${measure.name} · ${AGG_LABEL[measure.agg] ?? measure.agg}`
              : measure.name}
          </p>
        ))
      )}
      {mart.relations.length > 0 && (
        <>
          <h2 className="text-foreground da-heading-3">Quan hệ</h2>
          {mart.relations.map((relation) => (
            <p key={`${relation.from}-${relation.to}`} className="text-foreground da-body-small">
              {relation.from} → {relation.to}
            </p>
          ))}
        </>
      )}
      <h2 className="text-foreground da-heading-3">Kiểm tra liên kết</h2>
      <p
        className={cn(
          'da-body-small',
          mart.relation_check_passed ? 'text-foreground' : 'text-error',
        )}
      >
        {checkHeadline(mart)}
      </p>
      {failures.map((failure) => (
        <p key={failure} className="text-error da-body-small">
          {relationFailureText(failure)}
        </p>
      ))}
      {mart.updated_at && <Fact label="Cập nhật" value={formatDateTime(mart.updated_at)} />}
      {mart.product_draft.breaking_note && (
        <p className="text-warning da-body-small">{mart.product_draft.breaking_note}</p>
      )}
    </aside>
  );
}

function CheckDialog({
  open,
  mart,
  onClose,
}: {
  open: boolean;
  mart: DataMart;
  onClose: () => void;
}) {
  const relation = mart.checks.find((check) => check.kind === 'relation');
  return (
    <Dialog
      open={open}
      title="Kiểm tra liên kết"
      description="Khoá chiều phải trùng một liên kết đang bật của bảng sự kiện."
      onClose={onClose}
    >
      <p className="text-foreground da-body-small">{checkHeadline(mart)}</p>
      {relation?.checked_at && (
        <p className="text-muted-foreground da-caption">
          Lúc {formatDateTime(relation.checked_at)}
        </p>
      )}
      {(relation?.failures ?? []).map((failure) => (
        <p key={failure} className="text-error da-body-small">
          {relationFailureText(failure)}
        </p>
      ))}
      {relation?.passed && relation.failures.length === 0 && (
        <p className="text-muted-foreground da-body-small">Không có dòng lỗi.</p>
      )}
    </Dialog>
  );
}

function PublishDialog({
  open,
  mart,
  publishing,
  error,
  onClose,
  onConfirm,
}: {
  open: boolean;
  mart: DataMart;
  publishing: boolean;
  error?: string;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const ready = mart.contract_columns.length > 0;
  return (
    <Dialog
      open={open}
      title="Phát hành sản phẩm dữ liệu"
      description={mart.product_draft.name}
      onClose={onClose}
      onSubmit={onConfirm}
      submitLabel="Xác nhận phát hành"
      submitting={publishing}
      canSubmit={ready}
      error={error}
    >
      <p className="text-foreground da-body-small">{mart.product_draft.version_text}</p>
      {mart.product_draft.breaking_note && (
        <p className="text-warning da-body-small">{mart.product_draft.breaking_note}</p>
      )}
      <h2 className="text-foreground da-heading-3">Hợp đồng</h2>
      {ready ? (
        <ul className="flex flex-col gap-da-xs">
          {mart.contract_columns.map((column) => (
            <li key={column.name} className="text-foreground da-body-small">
              <span className="da-mono">{column.name}</span>
              <span className="text-muted-foreground"> · {column.type}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-muted-foreground da-body-small">
          Mart chưa có chiều hay độ đo nào để cam kết trong hợp đồng sản phẩm.
        </p>
      )}
    </Dialog>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-[2px] pb-da-sm">
      <p className="text-muted-foreground da-caption">{label}</p>
      <p className="text-foreground da-body-small">{value}</p>
    </div>
  );
}

/*
 * Dimensions sit on an ellipse around the fact. The radius starts at the frame's compact
 * ellipse and grows only until neighbouring cards, including a tall one, no longer overlap.
 * The frame scrolls instead of letting that ellipse stretch the page.
 */
const DIM_WIDTH = 180;
export const STAR_SLOT_HEIGHT = 72;
const CARD_GAP = 16;

function cardHeight(lineCount: number) {
  return 40 + lineCount * 24;
}

function cardsClear(count: number, rx: number, ry: number, slotHeight: number) {
  if (count <= 1) return true;
  const centres = Array.from({ length: count }, (_, index) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * index) / count;
    return { x: rx * Math.cos(angle), y: ry * Math.sin(angle) };
  });
  const collides = (a: { x: number; y: number }, b: { x: number; y: number }) =>
    Math.abs(a.x - b.x) < DIM_WIDTH + CARD_GAP && Math.abs(a.y - b.y) < slotHeight + CARD_GAP;
  return centres.every((centre, index) => {
    const coversFact =
      Math.abs(centre.x) < 110 + DIM_WIDTH / 2 && Math.abs(centre.y) < 48 + slotHeight / 2;
    return !collides(centre, centres[(index + 1) % count]) && !coversFact;
  });
}

export function starLayout(count: number, slotHeight = STAR_SLOT_HEIGHT) {
  const pad = 24;
  const baseRx = 280;
  const baseRy = 200;
  let scale = 1;
  while (!cardsClear(count, baseRx * scale, baseRy * scale, slotHeight) && scale < 8) {
    scale = Math.round((scale + 0.1) * 10) / 10;
  }
  const rx = baseRx * scale;
  const ry = baseRy * scale;
  const width = Math.round(rx * 2 + DIM_WIDTH + pad * 2);
  const height = Math.round(ry * 2 + slotHeight + pad * 2);
  const cx = width / 2;
  const cy = height / 2;
  return {
    width,
    height,
    fact: { left: cx - 110, top: cy - 48, width: 220 },
    slots: Array.from({ length: count }, (_, index) => {
      const angle = -Math.PI / 2 + (2 * Math.PI * index) / count;
      return {
        left: cx + rx * Math.cos(angle) - DIM_WIDTH / 2,
        top: cy + ry * Math.sin(angle) - slotHeight / 2,
      };
    }),
  };
}

function StarModel({
  mart,
  selected,
  onSelect,
  onSuggestion,
}: {
  mart: DataMart;
  selected: string | null;
  onSelect: (key: string) => void;
  onSuggestion: () => void;
}) {
  const slotHeight = Math.max(
    STAR_SLOT_HEIGHT,
    cardHeight(mart.fact.lines.length),
    ...mart.dimensions.map((dimension) => cardHeight(dimension.lines.length)),
  );
  const layout = starLayout(mart.dimensions.length, slotHeight);
  const factCentre = {
    x: layout.fact.left + layout.fact.width / 2,
    y: layout.fact.top + 48,
  };
  return (
    <div role="group" aria-label="Mô hình sao" className="max-h-[520px] overflow-auto">
      <div className="relative" style={{ width: layout.width, height: layout.height }}>
        <svg className="absolute inset-0" width={layout.width} height={layout.height} aria-hidden>
          {mart.dimensions.map((dimension, index) => (
            <line
              key={`${dimension.name}-${index}`}
              x1={layout.slots[index].left + DIM_WIDTH / 2}
              y1={layout.slots[index].top + slotHeight / 2}
              x2={factCentre.x}
              y2={factCentre.y}
              stroke="var(--border-strong)"
              strokeDasharray={dimension.suggested ? '4 3' : undefined}
            />
          ))}
        </svg>
        <Button
          wrap
          kind="secondary"
          size="sm"
          type="button"
          aria-pressed={selected === 'fact'}
          aria-label={`Bảng sự kiện ${mart.fact.name}`}
          className="h-auto absolute text-left"
          style={layout.fact}
          onClick={() => onSelect('fact')}
        >
          <TableBox table={mart.fact} strong selected={selected === 'fact'} />
        </Button>
        {mart.dimensions.map((dimension, index) => {
          const suggested = dimension.suggested && mart.suggestion;
          return (
            <Button
              wrap
              kind="secondary"
              size="sm"
              key={`${dimension.name}-${index}`}
              type="button"
              aria-pressed={selected === dimension.name}
              aria-label={
                suggested ? `${dimension.name}: chiều agent gợi ý, xem đề xuất` : dimension.name
              }
              className="h-auto absolute text-left"
              style={{ ...layout.slots[index], width: DIM_WIDTH }}
              onClick={() => (suggested ? onSuggestion() : onSelect(dimension.name))}
            >
              <TableBox
                table={dimension}
                dashed={Boolean(dimension.suggested)}
                selected={selected === dimension.name}
              />
            </Button>
          );
        })}
      </div>
    </div>
  );
}

function TableBox({
  table,
  strong = false,
  dashed = false,
  selected = false,
  style,
}: {
  table: MartTable;
  strong?: boolean;
  dashed?: boolean;
  selected?: boolean;
  style?: CSSProperties;
}) {
  return (
    <div
      style={style}
      className={cn(
        'flex flex-col overflow-hidden rounded-sm border bg-card',
        style && 'absolute',
        strong ? 'border-foreground' : 'border-border',
        dashed && 'border-dashed border-border-strong hover:bg-subtle',
        selected && 'ring-2 ring-primary',
      )}
    >
      <p className="border-b border-border px-[10px] py-da-sm text-foreground da-mono">
        {table.name}
      </p>
      {table.lines.map((line) => (
        <p
          key={line}
          title={line}
          className="truncate px-[10px] py-[3px] text-muted-foreground da-caption"
        >
          {line}
        </p>
      ))}
    </div>
  );
}
