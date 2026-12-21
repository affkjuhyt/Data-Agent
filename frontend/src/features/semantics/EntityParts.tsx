import { useState } from 'react';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { Checkbox } from '../../design-system/Checkbox';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { useToast } from '../../design-system/Toast';
import type { components } from '../../lib/v1/schema';
import {
  updateEntityParts,
  type EntityDetail,
  type EntityReview,
  type PartOps,
} from '../../lib/v1/semanticLayer';
import { useV1Mutation } from '../../lib/v1/useV1';

type Kind = keyof PartOps;
type Part = components['schemas']['EntityDimension'] | components['schemas']['EntityMeasure'];
type Op = PartOps[Kind][number];
type Values = {
  name: string;
  expression: string;
  is_time: boolean;
  aggregation: NonNullable<components['schemas']['MeasureOp']['aggregation']>;
  additivity: NonNullable<components['schemas']['MeasureOp']['additivity']>;
  unit: string;
};
type Key = keyof Values;

const NOUN: Record<Kind, string> = { dimensions: 'chiều', measures: 'measure' };
const FIELDS: Record<Kind, Key[]> = {
  dimensions: ['name', 'expression', 'is_time'],
  measures: ['name', 'expression', 'aggregation', 'additivity', 'unit'],
};
// What a certified or reviewed metric's part may still change (the api's lock).
const OPEN_WHEN_LOCKED: Record<Kind, Key[]> = {
  dimensions: ['name'],
  measures: ['name', 'unit'],
};
const FIELD_NAMES: Record<Key, string> = {
  name: 'tên',
  expression: 'biểu thức',
  is_time: 'thời gian',
  aggregation: 'phép gộp',
  additivity: 'tính cộng',
  unit: 'đơn vị',
};
const AGGREGATIONS: Values['aggregation'][] = [
  'sum',
  'count',
  'count_distinct',
  'avg',
  'min',
  'max',
  'last',
];
const ADDITIVITY: { value: Values['additivity']; label: string }[] = [
  { value: 'full', label: 'Cộng được mọi chiều' },
  { value: 'semi', label: 'Không cộng theo thời gian' },
  { value: 'none', label: 'Không cộng được' },
];
const CODE = /^[a-z][a-z0-9_]{1,63}$/;
const METRIC_STATUS: Record<string, string> = {
  certified: 'đã chứng nhận',
  pending_review: 'đang duyệt',
  draft: 'nháp',
};

/** The api's reasons ("metric LOAN_BALANCE v2 (certified)", "synonym 'x'") in words. */
function reasonText(reason: string): string {
  const metric = /^metric (\S+) (v\d+) \((\w+)\)$/.exec(reason);
  if (metric) return `chỉ số ${metric[1]} ${metric[2]} (${METRIC_STATUS[metric[3]] ?? metric[3]})`;
  return reason
    .replace(/^synonym /, 'từ đồng nghĩa ')
    .replace(/^business condition /, 'điều kiện nghiệp vụ ')
    .replace(/^child dimension /, 'chiều con ');
}

function lockText(kind: Kind, usedBy: string[]): string {
  const codes = usedBy.flatMap(
    (r) => /^metric (\S+) v\d+ \((?:certified|pending_review)\)$/.exec(r)?.[1] ?? [],
  );
  const noun = NOUN[kind];
  return `Chỉ số ${[...new Set(codes)].join(', ')} dùng ${noun} này — tạo ${noun} mới rồi phiên bản chỉ số mới`;
}

function opText(kind: Kind, op: Op): string {
  if (op.op === 'add') return `Thêm ${NOUN[kind]} ${op.code}: ${op.name} = ${op.expression}`;
  if (op.op === 'remove') return `Bỏ ${NOUN[kind]} ${op.code}`;
  const changed = (Object.keys(op) as Key[]).filter((k) => k in FIELD_NAMES);
  return `Sửa ${NOUN[kind]} ${op.code}: ${changed.map((k) => FIELD_NAMES[k]).join(', ')}`;
}

const valuesOf = (part?: Part): Values => ({
  name: part?.name ?? '',
  expression: part?.expression ?? '',
  is_time: part && 'is_time' in part ? part.is_time : false,
  aggregation: part && 'aggregation' in part ? (part.aggregation as Values['aggregation']) : 'sum',
  additivity: part && 'additivity' in part ? (part.additivity as Values['additivity']) : 'full',
  unit: part && 'unit' in part ? (part.unit ?? '') : '',
});

/** A form value as the api takes it: trimmed, a cleared unit as null. */
const wire = (key: Key, value: Values[Key]) =>
  typeof value !== 'string' ? value : key === 'unit' ? value.trim() || null : value.trim();

/*
 * An entity's dimensions and measures. A steward adds, edits and removes them; the ops gather in
 * "Thay đổi chưa gửi" and go as one change: a draft's are written at once ("Lưu"), an active
 * entity's wait for review ("Gửi duyệt"). A part a certified or reviewed metric uses keeps its
 * expression; a part anything uses cannot be removed. While a change of the entity waits, nothing
 * here is editable, and a waiting change of the parts lists its ops.
 */
export function EntityParts({
  entity,
  editable,
}: {
  entity: EntityDetail & EntityReview;
  editable: boolean;
}) {
  const toast = useToast();
  const [ops, setOps] = useState<PartOps>({ dimensions: [], measures: [] });
  const [form, setForm] = useState<{ kind: Kind; part?: Part }>();
  const draft = entity.status === 'draft';
  const shown = editable && (draft || entity.status === 'active');
  const open = shown && entity.pending === null;
  const queued = (code: string) =>
    [...ops.dimensions, ...ops.measures].some((op) => op.code === code);
  const queue = (kind: Kind, op: Op) =>
    setOps((all) => ({ ...all, [kind]: [...all[kind].filter((o) => o.code !== op.code), op] }));
  const unqueue = (kind: Kind, code: string) =>
    setOps((all) => ({ ...all, [kind]: all[kind].filter((o) => o.code !== code) }));
  const send = useV1Mutation(() => updateEntityParts(entity.key, ops), {
    invalidates: [['getEntityModel'], ['getEntity']],
    onSuccess: () => {
      setOps({ dimensions: [], measures: [] });
      toast({
        tone: 'success',
        message: draft
          ? 'Đã lưu chiều và measure của bản nháp.'
          : 'Đã gửi thay đổi chiều, measure; đang chờ duyệt.',
      });
    },
  });
  const tray = (Object.keys(ops) as Kind[]).flatMap((kind) =>
    ops[kind].map((op) => ({ kind, op })),
  );
  const waiting = entity.pending_parts
    ? (Object.keys(entity.pending_parts) as Kind[]).flatMap((kind) =>
        (entity.pending_parts?.[kind] ?? []).map((op) => opText(kind, op)),
      )
    : [];

  return (
    <>
      {(['dimensions', 'measures'] as const).map((kind) => (
        <PartList
          key={kind}
          kind={kind}
          title={kind === 'dimensions' ? 'Chiều' : 'Measure'}
          parts={entity[kind]}
          shown={shown}
          open={open}
          queued={queued}
          onAdd={() => setForm({ kind })}
          onEdit={(part) => setForm({ kind, part })}
          onRemove={(part) => queue(kind, { op: 'remove', code: part.code })}
        />
      ))}
      {waiting.length > 0 && (
        <section aria-label="Thay đổi đang chờ duyệt" className="flex flex-col gap-da-xs">
          <h3 className="text-muted-foreground da-overline">Đang chờ duyệt</h3>
          <ul className="flex flex-col gap-da-xs da-body-small">
            {waiting.map((text) => (
              <li key={text} className="text-foreground">
                {text}
              </li>
            ))}
          </ul>
        </section>
      )}
      {tray.length > 0 && (
        <section
          aria-label="Thay đổi chưa gửi"
          className="flex flex-col gap-da-sm rounded-md border border-border bg-subtle p-da-sm"
        >
          <h3 className="text-muted-foreground da-overline">Thay đổi chưa gửi · {tray.length}</h3>
          <ul className="flex flex-col gap-da-xs da-body-small">
            {tray.map(({ kind, op }) => (
              <li key={op.code} className="flex items-baseline gap-da-sm">
                <span className="min-w-0 flex-1 break-words text-foreground">
                  {opText(kind, op)}
                </span>
                <Button
                  size="sm"
                  kind="ghost"
                  aria-label={`Hoàn tác ${op.code}`}
                  onClick={() => unqueue(kind, op.code)}
                >
                  Hoàn tác
                </Button>
              </li>
            ))}
          </ul>
          {send.error && <Notice tone="error">{send.error.message}</Notice>}
          <Button
            size="sm"
            kind="primary"
            className="self-start"
            loading={send.pending}
            disabled={!open}
            onClick={() => send.run()}
          >
            {draft ? 'Lưu' : 'Gửi duyệt'}
          </Button>
        </section>
      )}
      {form && (
        <PartDialog
          kind={form.kind}
          part={form.part}
          taken={(code) =>
            queued(code) || [...entity.dimensions, ...entity.measures].some((p) => p.code === code)
          }
          onQueue={(op) => {
            queue(form.kind, op);
            setForm(undefined);
          }}
          onClose={() => setForm(undefined)}
        />
      )}
    </>
  );
}

function PartList({
  kind,
  title,
  parts,
  shown,
  open,
  queued,
  onAdd,
  onEdit,
  onRemove,
}: {
  kind: Kind;
  title: string;
  parts: Part[];
  /** A steward sees the actions; they are off while a change waits. */
  shown: boolean;
  open: boolean;
  queued: (code: string) => boolean;
  onAdd: () => void;
  onEdit: (part: Part) => void;
  onRemove: (part: Part) => void;
}) {
  if (parts.length === 0 && !shown) return null;
  return (
    <section className="flex flex-col gap-da-xs">
      <div className="flex items-center gap-da-sm">
        <h3 className="min-w-0 flex-1 text-muted-foreground da-overline">
          {title} · {parts.length}
        </h3>
        {shown && (
          <Button size="sm" kind="ghost" icon="plus" disabled={!open} onClick={onAdd}>
            {`Thêm ${NOUN[kind]}`}
          </Button>
        )}
      </div>
      <ul aria-label={title} className="flex flex-col gap-da-xs da-body-small">
        {parts.map((part) => {
          const detail =
            'is_time' in part
              ? [part.code, part.is_time && 'thời gian']
              : [part.code, part.aggregation, part.additivity, part.unit];
          const busy = queued(part.code);
          return (
            <li key={part.id} className="flex flex-col gap-[2px]">
              <span className="flex items-baseline gap-da-sm">
                <span className="text-foreground">{part.name}</span>
                <span className="min-w-0 flex-1 text-muted-foreground da-mono">
                  {detail.filter(Boolean).join(' · ')}
                </span>
                {part.in_use && <Badge tone="neutral">đang dùng</Badge>}
                {shown && (
                  <>
                    <Button
                      size="sm"
                      kind="ghost"
                      aria-label={`Sửa ${NOUN[kind]} ${part.name}`}
                      disabled={!open || busy}
                      onClick={() => onEdit(part)}
                    >
                      Sửa
                    </Button>
                    <Button
                      size="sm"
                      kind="ghost"
                      aria-label={`Bỏ ${NOUN[kind]} ${part.name}`}
                      disabled={!open || busy || !part.removable}
                      onClick={() => onRemove(part)}
                    >
                      Bỏ
                    </Button>
                  </>
                )}
              </span>
              {open && !part.removable && (
                <span className="text-muted-foreground da-caption">
                  Không bỏ được: {(part.used_by ?? []).map(reasonText).join('; ')}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Adds a part, or edits one: only the fields that differ go, each with the value it was read as. */
function PartDialog({
  kind,
  part,
  taken,
  onQueue,
  onClose,
}: {
  kind: Kind;
  part?: Part;
  taken: (code: string) => boolean;
  onQueue: (op: Op) => void;
  onClose: () => void;
}) {
  const read = valuesOf(part);
  const [code, setCode] = useState('');
  const [values, setValues] = useState(read);
  const [invalid, setInvalid] = useState<string>();
  const locked = part?.in_use ?? false;
  const editable = (key: Key) => !locked || OPEN_WHEN_LOCKED[kind].includes(key);
  const set = <K extends Key>(key: K, value: Values[K]) =>
    setValues((all) => ({ ...all, [key]: value }));
  const noun = NOUN[kind];

  const submit = () => {
    const fields = FIELDS[kind];
    if (!part) {
      const problem = !CODE.test(code.trim())
        ? 'Mã bắt đầu bằng chữ thường, 2–64 ký tự chữ thường, số hoặc gạch dưới.'
        : taken(code.trim())
          ? 'Mã này đã có trong Data Space.'
          : !values.name.trim()
            ? `Nhập tên ${noun}.`
            : !values.expression.trim()
              ? 'Nhập biểu thức.'
              : undefined;
      setInvalid(problem);
      if (problem) return;
      onQueue({
        op: 'add',
        code: code.trim(),
        ...Object.fromEntries(fields.map((k) => [k, wire(k, values[k])])),
      } as Op);
      return;
    }
    const changed = fields.filter((k) => wire(k, values[k]) !== wire(k, read[k]));
    // The api takes a new aggregation only with the expression it applies to.
    if (changed.includes('aggregation') && !changed.includes('expression'))
      changed.push('expression');
    if (changed.length === 0) {
      setInvalid('Chưa có gì thay đổi.');
      return;
    }
    if (!values.name.trim() || !values.expression.trim()) {
      setInvalid('Tên và biểu thức không được để trống.');
      return;
    }
    onQueue({
      op: 'update',
      code: part.code,
      ...Object.fromEntries(changed.map((k) => [k, wire(k, values[k])])),
      before: Object.fromEntries(changed.map((k) => [k, wire(k, read[k])])),
    } as Op);
  };

  return (
    <Dialog
      open
      title={part ? `Sửa ${noun} ${part.name}` : `Thêm ${noun}`}
      description="Thay đổi vào khay “Thay đổi chưa gửi”; mọi thay đổi trong khay đi cùng một lần."
      submitLabel="Thêm vào khay"
      error={invalid}
      onSubmit={submit}
      onClose={onClose}
    >
      {!part && (
        <Field label="Mã" hint="Không đổi được sau khi tạo; duy nhất trong Data Space.">
          <Input mono value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
      )}
      {locked && <Notice tone="info">{lockText(kind, part?.used_by ?? [])}</Notice>}
      <Field label="Tên">
        <Input value={values.name} maxLength={200} onChange={(e) => set('name', e.target.value)} />
      </Field>
      <Field
        label="Biểu thức"
        hint={
          kind === 'measures'
            ? 'Cột của bảng chính; không có hàm gộp thì phép gộp được thêm vào.'
            : 'Cột của bảng chính.'
        }
      >
        <Input
          mono
          value={values.expression}
          maxLength={4000}
          disabled={!editable('expression')}
          onChange={(e) => set('expression', e.target.value)}
        />
      </Field>
      {kind === 'dimensions' ? (
        <Checkbox
          checked={values.is_time}
          disabled={!editable('is_time')}
          onChange={(on) => set('is_time', on)}
        >
          Chiều thời gian
        </Checkbox>
      ) : (
        <>
          <Field label="Phép gộp">
            <Select
              label="Phép gộp"
              options={AGGREGATIONS.map((a) => ({ value: a, label: a }))}
              value={values.aggregation}
              disabled={!editable('aggregation')}
              onChange={(a) => set('aggregation', a)}
            />
          </Field>
          <Field label="Tính cộng">
            <Select
              label="Tính cộng"
              options={ADDITIVITY}
              value={values.additivity}
              disabled={!editable('additivity')}
              onChange={(a) => set('additivity', a)}
            />
          </Field>
          <Field label="Đơn vị">
            <Input
              value={values.unit}
              maxLength={40}
              onChange={(e) => set('unit', e.target.value)}
            />
          </Field>
        </>
      )}
    </Dialog>
  );
}
