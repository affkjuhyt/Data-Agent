import { useEffect, useState } from 'react';
import { Checkbox } from '../../design-system/Checkbox';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';
import { listDatasets } from '../../lib/v1/api';
import { createMart, listMeasureColumns } from '../../lib/v1/dataProducts';
import type { Dataset } from '../../lib/v1/types';

/*
 * Bootstrap a mart from a fact table already in the catalog: POST /v1/marts with empty
 * dimensions so the api fills them from active context.relationship rows (no seed).
 */
export function CreateMartDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const [facts, setFacts] = useState<Dataset[]>([]);
  const [factId, setFactId] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [grain, setGrain] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    setError(undefined);
    setSending(false);
    setName('');
    setGrain('');
    setLoading(true);
    void listDatasets()
      .then((page) => {
        const rows = page.items.filter(
          (d) =>
            d.table_name.toLowerCase().startsWith('fact_') ||
            d.display_name.toLowerCase().includes('fact'),
        );
        setFacts(rows.length ? rows : page.items);
        setFactId((rows[0] ?? page.items[0])?.id ?? null);
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, [open]);

  const fact = facts.find((d) => d.id === factId);

  // Defaults fill only an empty field, so a name typed before the catalog answers is kept.
  useEffect(() => {
    if (!fact) return;
    setName((current) => current || `Mart ${fact.display_name || fact.table_name}`);
    setGrain((current) => current || `một dòng của ${fact.table_name}`);
  }, [fact]);

  // Every chosen measure is one of the fact's own number columns, never a name the screen assumes.
  const [measures, setMeasures] = useState<string[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  useEffect(() => {
    if (!open || !factId) return;
    let live = true;
    setMeasures(null);
    setPicked([]);
    void listMeasureColumns(factId)
      .then((names) => {
        if (!live) return;
        setMeasures(names);
        setPicked(names[0] ? [names[0]] : []);
      })
      .catch((e) => live && setError((e as Error).message));
    return () => {
      live = false;
    };
  }, [open, factId]);

  const toggle = (measure: string, on: boolean) =>
    setPicked((current) =>
      on ? [...current, measure] : current.filter((item) => item !== measure),
    );

  const submit = async () => {
    if (!fact) {
      setError('Chọn bảng sự kiện.');
      return;
    }
    const chosen = (measures ?? []).filter((measure) => picked.includes(measure));
    if (!name.trim() || !grain.trim()) {
      setError('Nhập tên và hạt của mart.');
      return;
    }
    if (chosen.length === 0) {
      setError('Bảng sự kiện này không có cột số nào để làm độ đo.');
      return;
    }
    setSending(true);
    setError(undefined);
    try {
      const created = await createMart({
        name: name.trim(),
        fact_dataset_id: fact.id,
        grain: grain.trim(),
        measures: chosen.map((measure) => ({ name: measure, agg: 'sum' })),
      });
      onCreated(created.id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  };

  return (
    <Dialog
      open={open}
      title="Tạo data mart từ bảng sự kiện"
      description="Chiều và quan hệ lấy từ các liên kết đã duyệt của bảng trong catalog — không dùng seed."
      submitLabel="Tạo mart"
      submitting={sending}
      canSubmit={Boolean(name.trim() && grain.trim() && picked.length > 0)}
      error={error}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Tên">
        <Input value={name} onChange={(event) => setName(event.target.value)} />
      </Field>
      <Field label="Hạt">
        <Input value={grain} onChange={(event) => setGrain(event.target.value)} />
      </Field>
      <Select
        label="Bảng sự kiện"
        value={factId}
        disabled={loading || facts.length === 0}
        onChange={setFactId}
        options={facts.map((d) => ({
          value: d.id,
          label: d.display_name || `${d.schema_name}.${d.table_name}`,
        }))}
        placeholder={loading ? 'Đang tải…' : 'Chọn bảng'}
      />
      <div className="flex flex-col gap-da-sm">
        <p className="text-foreground da-label">Độ đo (cộng tổng)</p>
        {measures === null ? (
          <p className="text-muted-foreground da-caption">Đang tải…</p>
        ) : measures.length === 0 ? (
          <p className="text-muted-foreground da-caption">Không có cột số</p>
        ) : (
          measures.map((measure) => (
            <Checkbox
              key={measure}
              checked={picked.includes(measure)}
              onChange={(on) => toggle(measure, on)}
            >
              {measure}
            </Checkbox>
          ))
        )}
      </div>
    </Dialog>
  );
}
