import { useEffect, useMemo, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Icon } from '../../design-system/Icon';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Segmented } from '../../design-system/Segmented';
import { SkeletonRows } from '../../design-system/SkeletonRow';
import { useToast } from '../../design-system/Toast';
import { downloadCsv } from '../../lib/csv';
import { requestAccess } from '../../lib/v1/adminAccess';
import { V1Error } from '../../lib/v1/client';
import {
  getExploreExplanation,
  getExploreModel,
  getExploreRows,
  interpretQuestion,
  runExploreQuery,
  saveExploreToSession,
  type ExploreModel,
  type ExploreResult,
  type ExploreRow,
  type ExploreRows,
  type NextStep,
} from '../../lib/v1/explore';
import { sampleQuestion } from '../../lib/sampleQuestion';
import { useV1 } from '../../lib/v1/useV1';
import { cn } from '../../lib/utils';
import { DetailRows } from './DetailRows';
import { ExplainPanel } from './ExplainPanel';
import { FieldList, type FieldRef } from './FieldList';
import { clearHandoff, pendingHandoff, shelvesOf } from './handoff';
import { ResultChart, ValueTable, type ChartKind } from './ResultChart';
import { SaveToSessionDialog } from './SaveToSessionDialog';
import { Shelves, type ShelfState } from './Shelves';
import { useMetricYears } from './useMetricYears';

/*
 * Self-service exploration over the certified semantic layer (UC-01-04), pattern C: fields left,
 * shelves and chart in the middle, the agent's explanation right. Under 1280px both side columns
 * open as overlays from their buttons.
 */
type Mode = 'drag' | 'ask';
const EMPTY: ShelfState = { metric_ids: [], dimension_ids: [], filters: [] };

/** A side column: in the flow from 1280px, an overlay below it while open, hidden otherwise. */
const sideColumn = (open: boolean, side: 'left' | 'right') =>
  open
    ? cn(
        'max-[1279px]:absolute max-[1279px]:inset-y-0 max-[1279px]:z-[var(--z-popover)] max-[1279px]:shadow-lg',
        side === 'left' ? 'max-[1279px]:left-0' : 'max-[1279px]:right-0',
      )
    : 'max-[1279px]:hidden';

export default function ExplorePage() {
  const model = useV1(['getExploreModel'], getExploreModel);

  return (
    <div className="flex h-full min-h-0">
      {model.data?.metrics.length === 0 ? (
        <div className="flex-1 p-da-xl">
          <EmptyState
            icon="database"
            title="Chưa có chỉ số nào để khám phá"
            description="Khám phá chỉ dùng chỉ số đã chứng nhận mà bạn có quyền. Khi người phụ trách chứng nhận một chỉ số, nó sẽ hiện ở đây."
          />
        </div>
      ) : (
        <AsyncRegion state={model} what="chỉ số và chiều" skeletonRows={6}>
          {(m) => <Explorer model={m} />}
        </AsyncRegion>
      )}
    </div>
  );
}

type View =
  | { kind: 'chart' }
  | { kind: 'rows'; rows: ExploreRows }
  | { kind: 'locked'; reason: string };

function Explorer({ model: base }: { model: ExploreModel }) {
  const { navigate } = useAppState();
  const toast = useToast();
  const [mode, setMode] = useState<Mode>('drag');
  const [question, setQuestion] = useState('');
  const [interpreting, setInterpreting] = useState(false);
  // Opened from an answer's "Mở trong Khám phá": its reading starts on the shelves.
  const [opened] = useState(() => {
    const handoff = pendingHandoff();
    return handoff && { handoff, result: shelvesOf(handoff, base) };
  });
  const [shelves, setShelves] = useState<ShelfState>(opened?.result?.shelves ?? EMPTY);
  // A3 lists no values of a dimension: the filter offers the values results have shown so far.
  const [seen, setSeen] = useState<Record<string, string[]>>({});
  const model = useMemo(
    () => ({
      ...base,
      dimensions: base.dimensions.map((d) => ({
        ...d,
        values: (seen[d.id] ?? []).map((value) => ({ value, label: value })),
      })),
    }),
    [base, seen],
  );
  const [kind, setKind] = useState<ChartKind>('bar');
  const [result, setResult] = useState<ExploreResult>();
  const [error, setError] = useState<Error>();
  const [running, setRunning] = useState(false);
  const [tick, setTick] = useState(0);
  const [view, setView] = useState<View>({ kind: 'chart' });
  const [saving, setSaving] = useState(false);
  const [fieldsOpen, setFieldsOpen] = useState(false);
  const [explainOpen, setExplainOpen] = useState(false);
  const askRef = useRef<HTMLInputElement>(null);
  const seq = useRef(0);

  // A metric and a cut: a dimension, or a grain along the metric's own time.
  const ready =
    shelves.metric_ids.length > 0 && (shelves.dimension_ids.length > 0 || !!shelves.grain);
  const years = useMetricYears(shelves.metric_ids[0], base);
  const queryKey = JSON.stringify(shelves);

  useEffect(() => {
    if (!ready) {
      setResult(undefined);
      setError(undefined);
      return;
    }
    const mine = ++seq.current;
    setRunning(true);
    setView({ kind: 'chart' });
    runExploreQuery(shelves, base)
      .then((r) => {
        if (mine !== seq.current) return;
        setResult(r);
        setError(undefined);
        const category = r.category_dimension_id;
        if (category)
          setSeen((s) => ({
            ...s,
            [category]: [...new Set([...(s[category] ?? []), ...r.rows.map((row) => row.key)])],
          }));
      })
      .catch((e: Error) => mine === seq.current && setError(e))
      .finally(() => mine === seq.current && setRunning(false));
    // shelves are captured through queryKey.
  }, [queryKey, base, ready, tick]);

  const told = useRef(false);
  useEffect(() => {
    clearHandoff();
    if (!opened || told.current) return;
    told.current = true;
    if (!opened.result)
      toast({
        tone: 'error',
        message:
          'Chỉ số của câu trả lời không có trong Khám phá (chưa chứng nhận hoặc bạn không có quyền).',
      });
    else if (opened.result.left.length)
      toast({
        tone: 'info',
        message: opened.result.left.every((code) => opened.handoff.time_cuts.includes(code))
          ? 'Khám phá chưa chia theo tháng hay quý, nên chiều thời gian của câu trả lời chưa được đưa sang.'
          : `Khám phá không có chiều ${opened.result.left.join(', ')} của câu trả lời, nên chưa đưa sang.`,
      });
  }, [opened, toast]);

  const explanation = useV1(
    ['getExploreExplanation', result?.id, running],
    result && !running ? () => getExploreExplanation(result, shelves, base) : null,
  );

  const selected = useMemo(
    () => new Set([...shelves.metric_ids, ...shelves.dimension_ids]),
    [shelves],
  );

  const add = (field: FieldRef) => {
    setShelves((s) =>
      field.kind === 'metric'
        ? s.metric_ids.includes(field.id)
          ? s
          : { ...s, metric_ids: [...s.metric_ids, field.id] }
        : s.dimension_ids.includes(field.id)
          ? s
          : { ...s, dimension_ids: [...s.dimension_ids, field.id] },
    );
    setFieldsOpen(false);
  };

  const drill = (categoryDimension: string, value: string, dimensionIds: string[]) =>
    setShelves((s) => ({
      ...s,
      dimension_ids: dimensionIds,
      filters: [
        ...s.filters.filter((f) => f.dimension_id !== categoryDimension),
        { dimension_id: categoryDimension, op: 'eq', values: [value] },
      ],
    }));

  const categoryId = (r: ExploreResult) => r.category_dimension_id ?? shelves.dimension_ids[0];

  const drillColumn = (row: ExploreRow) => {
    if (!result?.drill_dimension_id) return;
    const category = categoryId(result);
    drill(category, row.key, [
      result.drill_dimension_id,
      ...shelves.dimension_ids.filter((d) => d !== category),
    ]);
  };

  const openRows = async () => {
    if (!result) return;
    try {
      setView({ kind: 'rows', rows: await getExploreRows(result.id) });
    } catch (e) {
      if (e instanceof V1Error && (e.status === 403 || e.code === 'aggregate_only'))
        setView({ kind: 'locked', reason: e.message });
      else toast({ tone: 'error', message: `Không mở được dòng gốc: ${(e as Error).message}` });
    }
  };

  const whyThisNumber = () => navigate('data', 'METRIC', shelves.metric_ids[0]);

  const openAsk = () => {
    setMode('ask');
    window.setTimeout(() => askRef.current?.focus(), 0);
  };

  const onStep = (step: NextStep) => {
    setExplainOpen(false);
    if (step.kind === 'drill')
      drill(step.filter.dimension_id, step.filter.values[0], step.dimension_ids);
    else if (step.kind === 'rows') void openRows();
    else if (step.kind === 'lineage') whyThisNumber();
    else navigate('agents', 'BUILDER');
  };

  const downloadResult = (r: ExploreResult) =>
    downloadCsv(`${r.title}.csv`, [
      [r.category_label, ...r.series.map((s) => s.label), ...(r.has_delta ? ['Thay đổi'] : [])],
      ...r.rows.map((row) => [row.label, ...row.values, ...(r.has_delta ? [row.delta] : [])]),
    ]);

  const ask = async () => {
    const text = question.trim();
    if (!text) return;
    setInterpreting(true);
    try {
      const filled = await interpretQuestion(text, base);
      setShelves({
        metric_ids: filled.metric_ids,
        dimension_ids: filled.dimension_ids,
        filters: filled.filters,
        period: filled.period ?? null,
        grain: filled.grain ?? null,
      });
      setMode('drag');
      toast({ tone: 'success', message: 'Đã điền kệ từ câu hỏi — kiểm tra trước khi dùng số.' });
    } catch (e) {
      toast({ tone: 'error', message: (e as Error).message });
    } finally {
      setInterpreting(false);
    }
  };

  const requestDetail = async (reason: string) => {
    if (!result) return;
    const until = new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10);
    try {
      await requestAccess({
        data_space_id: result.data_space_id,
        capability: 'view_detail',
        reason: `Xem dòng kết quả của “${result.title}” trong Khám phá. ${reason}`,
        requested_until: until,
      });
      toast({ tone: 'success', message: 'Đã gửi yêu cầu quyền tới người phụ trách.' });
    } catch (e) {
      toast({ tone: 'error', message: `Không gửi được yêu cầu: ${(e as Error).message}` });
    }
  };

  const links = result && (
    <>
      <LinkButton onClick={() => void openRows()}>
        {result.row_count === null
          ? 'Xem dòng kết quả'
          : `Xem ${result.row_count.toLocaleString('vi-VN')} dòng kết quả`}
      </LinkButton>
      <LinkButton onClick={whyThisNumber}>Vì sao số này?</LinkButton>
      <LinkButton onClick={() => downloadResult(result)}>Tải CSV</LinkButton>
    </>
  );

  const queryError = error instanceof V1Error && error.status === 422;
  const sample = sampleQuestion(base, 'compare_quarter');
  const categoryLabel = (result?.category_label ?? 'chiều đã chọn').toLowerCase();

  return (
    <div className="relative flex min-h-0 w-full flex-1">
      <aside
        aria-label="Chỉ số và chiều"
        className={cn(
          'w-[280px] shrink-0 overflow-y-auto border-r border-border bg-card p-da-lg',
          sideColumn(fieldsOpen, 'left'),
        )}
      >
        <FieldList model={model} selected={selected} metricIds={shelves.metric_ids} onAdd={add} />
      </aside>

      <main className="flex min-w-0 flex-1 flex-col gap-da-lg overflow-y-auto px-da-xl py-da-lg">
        <div className="flex items-center gap-da-lg">
          <Button
            kind="secondary"
            size="sm"
            onClick={() => setFieldsOpen((o) => !o)}
            aria-expanded={fieldsOpen}
            className="shrink-0 min-[1280px]:hidden"
          >
            Chỉ số và chiều
            <Icon name="chevron-down" size={12} />
          </Button>
          <Segmented<Mode>
            label="Cách khám phá"
            value={mode}
            onChange={(m) => (m === 'ask' ? openAsk() : setMode(m))}
            items={[
              { value: 'drag', label: 'Kéo thả' },
              { value: 'ask', label: 'Hỏi bằng lời' },
            ]}
          />
          {mode === 'drag' ? (
            <Button
              wrap
              kind="secondary"
              onClick={openAsk}
              className="h-auto min-w-0 flex-1 justify-start gap-da-md px-da-md py-da-sm text-left text-muted-foreground da-body-small"
            >
              <Icon name="agent" className="text-foreground" />
              <span className="truncate">hoặc hỏi: “{sample}”</span>
            </Button>
          ) : (
            <form
              className="flex min-w-0 flex-1 items-center gap-da-md"
              onSubmit={(e) => {
                e.preventDefault();
                void ask();
              }}
            >
              <div className="min-w-0 flex-1">
                <Input
                  ref={askRef}
                  icon="agent"
                  aria-label="Hỏi bằng lời"
                  placeholder={sample}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                />
              </div>
              <Button type="submit" loading={interpreting} disabled={!question.trim()}>
                Điền kệ
              </Button>
            </form>
          )}
          <Button
            icon="bookmark"
            disabled={!result || running}
            onClick={() => setSaving(true)}
            className="shrink-0"
          >
            Lưu vào phiên
          </Button>
          <Button
            kind="secondary"
            onClick={() => setExplainOpen((o) => !o)}
            aria-expanded={explainOpen}
            className="shrink-0 text-primary min-[1280px]:hidden"
          >
            Agent giải thích
          </Button>
        </div>

        <Shelves model={model} state={shelves} onChange={setShelves} years={years} />

        {!ready ? (
          <p className="px-1 py-6 text-[14px] text-muted-foreground">
            Kéo một chỉ số và một chiều vào kệ, hoặc hỏi bằng lời.
          </p>
        ) : view.kind === 'locked' ? (
          <EmptyState
            icon="lock"
            title="Bạn chỉ xem được số tổng hợp"
            description={`${view.reason.replace(/\.$/, '')}. Biểu đồ theo ${categoryLabel} vẫn dùng được.`}
            action={
              <div className="flex gap-da-md">
                <Button kind="primary" onClick={() => void requestDetail(view.reason)}>
                  Yêu cầu quyền
                </Button>
                <Button onClick={() => setView({ kind: 'chart' })}>Xem theo {categoryLabel}</Button>
              </div>
            }
          />
        ) : view.kind === 'rows' ? (
          <DetailRows rows={view.rows} onBack={() => setView({ kind: 'chart' })} />
        ) : error && !running ? (
          <Notice
            tone="error"
            className="items-start bg-card px-da-xl py-da-lg"
            action={<Button onClick={() => setTick((t) => t + 1)}>Thử lại</Button>}
          >
            <span className="block text-error da-body-strong">
              {queryError ? 'Không chạy được truy vấn này' : 'Không tải được kết quả'}
            </span>
            {error.message}
          </Notice>
        ) : result ? (
          <>
            <ResultChart
              result={result}
              kind={kind}
              onKind={setKind}
              loading={running}
              onDrill={result.drill_dimension_id ? drillColumn : undefined}
              links={links}
            />
            {kind !== 'table' && !running && <ValueTable result={result} />}
          </>
        ) : (
          <SkeletonRows count={6} label="Đang chạy truy vấn…" />
        )}
      </main>

      <aside
        aria-label="Agent giải thích"
        className={cn(
          'w-[340px] shrink-0 overflow-y-auto border-l border-border bg-card px-da-xl py-da-lg',
          sideColumn(explainOpen, 'right'),
        )}
      >
        <ExplainPanel result={result} explanation={explanation} onStep={onStep} />
      </aside>

      {saving && result && (
        <SaveToSessionDialog
          onClose={() => setSaving(false)}
          onSave={(workspaceId) => saveExploreToSession(workspaceId, result, shelves)}
          onSaved={(workspaceId, title) => {
            setSaving(false);
            toast({
              tone: 'success',
              message: `Đã lưu vào ${title}`,
              action: {
                label: 'Mở phiên',
                onClick: () => navigate('analyst', 'SESSIONS', workspaceId),
              },
            });
          }}
        />
      )}
    </div>
  );
}

function LinkButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <Button
      kind="ghost"
      size="sm"
      onClick={onClick}
      className="h-auto px-0 py-0 text-primary da-body-strong underline-offset-2 hover:underline"
    >
      {children}
    </Button>
  );
}
