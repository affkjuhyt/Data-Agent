/**
 * "Xuất kết quả" (P01 · Hỏi đáp · Xuất kết quả, UC-01-06, 2296:19061): pick a format, then Xuất.
 *
 * Only the formats the backend can produce today are offered: the full result as Excel with its
 * "Nguồn" sheet (GET /api/ask/results/{id}/export.xlsx) and the previewed rows as CSV. The frame's
 * "Ảnh biểu đồ (PNG)", "PDF câu trả lời" and the permission-gated detail export have no backend
 * yet, so they are not drawn.
 */
import { useEffect, useState } from 'react';
import { Dialog } from '../../../design-system/Dialog';
import { Radio } from '../../../design-system/Radio';
import { formatNumber } from '../../../lib/formatVN';
import { cn } from '../../../lib/utils';
import { routePath } from '../../../routePath';
import type { EvidenceRun } from '../types';

const PDF_REQUEST = routePath('admin', 'ACCESS_REQUESTS');

type Format = 'xlsx' | 'csv';

export function ExportDialog({
  open,
  run,
  onClose,
  onExportCsv,
  onExportXlsx,
  canExportPdf = false,
}: {
  open: boolean;
  run: EvidenceRun | null;
  onClose: () => void;
  onExportCsv?: () => void;
  onExportXlsx?: () => Promise<unknown>;
  /** A role without PDF export sees why, and where to ask for it (AC-01-06-06). */
  canExportPdf?: boolean;
}) {
  const options: Array<{ value: Format; title: string; detail: string }> = [];
  if (run && onExportXlsx) {
    // The file holds the answer's figures (exports.ts, include_detail_rows false): the query's
    // other rows are not in it, so the option says how many rows it has, not the query's count.
    const inFile = run.export?.total_rows ?? run.rows.length;
    const queried = run.row_count ?? inFile;
    options.push({
      value: 'xlsx',
      title: queried > inFile ? 'Excel · các dòng của câu trả lời' : 'Excel · toàn bộ kết quả',
      detail: `${formatNumber(inFile)} dòng${
        queried > inFile ? ` trong ${formatNumber(queried)} dòng của truy vấn` : ''
      }, kèm trang Nguồn ghi cách tính và thời điểm dữ liệu`,
    });
  }
  if (run && onExportCsv && run.rows.length) {
    options.push({
      value: 'csv',
      title: 'CSV · bảng xem trước',
      detail: `${formatNumber(run.rows.length)} dòng đang hiện, giá trị gốc chưa định dạng, mở được bằng Excel`,
    });
  }

  const [format, setFormat] = useState<Format | null>(options[0]?.value ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setFormat(options[0]?.value ?? null);
      setError(null);
    }
    // Reset only when the dialog opens; options are derived from the same run.
  }, [open]);

  const submit = async () => {
    if (!format || busy) return;
    if (format === 'csv') {
      onExportCsv?.();
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onExportXlsx?.();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? `Không xuất được: ${e.message}` : 'Không xuất được tệp Excel.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      title="Xuất kết quả"
      onClose={onClose}
      onSubmit={() => void submit()}
      submitLabel="Xuất"
      submitting={busy}
      canSubmit={format !== null}
      error={error ?? undefined}
    >
      {options.length ? (
        <fieldset className="m-0 flex flex-col overflow-hidden rounded-md border border-border p-0">
          <legend className="sr-only">Định dạng</legend>
          {options.map(option => (
            <div
              key={option.value}
              className={cn(
                'border-b border-border px-[14px] py-[10px] last:border-b-0',
                format === option.value && 'bg-subtle',
              )}
            >
              <Radio name="ask-export-format" value={option.value} checked={format === option.value} onChange={v => setFormat(v as Format)}>
                <span className="flex flex-col gap-[2px]">
                  <span className="text-foreground da-body-strong">{option.title}</span>
                  <span className="text-muted-foreground da-caption">{option.detail}</span>
                </span>
              </Radio>
            </div>
          ))}
        </fieldset>
      ) : (
        <p className="m-0 text-muted-foreground da-body-small">Câu trả lời này không có bảng dữ liệu để xuất.</p>
      )}
      {!canExportPdf && (
        <p className="m-0 mt-da-md text-muted-foreground da-caption">
          PDF câu trả lời — Vai trò này không có quyền xuất PDF.{' '}
          <a href={PDF_REQUEST} className="text-primary hover:underline">
            Yêu cầu quyền
          </a>
        </p>
      )}
    </Dialog>
  );
}
