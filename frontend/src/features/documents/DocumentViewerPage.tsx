import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Menu } from '../../design-system/Menu';
import { Textarea } from '../../design-system/Textarea';
import { Icon } from '../../design-system/Icon';
import { Notice } from '../../design-system/Notice';
import { Segmented } from '../../design-system/Segmented';
import { StatusChip } from '../../design-system/StatusChip';
import { Tabs } from '../../design-system/Tabs';
import { useToast } from '../../design-system/Toast';
import { formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  getDocumentPage,
  getDocumentOriginal,
  getDocumentView,
  listActivity,
  listChunks,
  resolveQualityIssue,
  updateDocument,
  type DocumentPage,
  type DocumentView,
  type ExtractedField,
  type FieldIssue,
  type PageBox,
} from '../../lib/v1/documents';
import { removeDocument } from '../../lib/v1/library';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { PageHeader } from '../../components/shell/PageHeader';
import { DocumentEditDialog } from './DocumentEditDialog';
import { CallViewer } from './CallViewer';
import { EmailViewer } from './EmailViewer';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { takeFocus } from './focusPage';
import { SubjectRequests } from '../inbox/SubjectRequests';
import { Table } from '../../design-system/Table';

/*
 * "v3.1 · Phi cấu trúc · Trình xem tài liệu" (2069:3041, UC-05-04, UC-05-05) at /data/document/<id>:
 * the page on the left with the extracted fields outlined on it (or its OCR text), and on the
 * right what the agent made of it in three tabs — Trường (2069:3169), Đoạn văn (2101:12453) and
 * Lịch sử (2101:12848). Figma's Liên kết tab (2101:12637) is not in SCR-10/SCR-34 and A2 has no
 * source for it, so it is not drawn. An email opens "Trình xem email" (2075:5236) and a
 * recording "Trình xem ghi âm" (2075:5061) at the same address.
 */
export default function DocumentViewerPage() {
  const { routeId } = useAppState();
  const doc = useV1(['getDocumentView', routeId], routeId ? () => getDocumentView(routeId) : null);
  // A doc in a Data Space the viewer may not read: the designed "Thiếu quyền" state.
  const forbidden = forbiddenOf(doc.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  if (!routeId)
    return (
      <EmptyState
        className="m-8"
        icon="file"
        title="Chưa chọn tài liệu"
        description="Mở một tài liệu từ thư viện tài liệu."
      />
    );
  return (
    <>
      <SubjectRequests subjectKind="document" subjectId={routeId} />
      <AsyncRegion state={doc} what="tài liệu" skeletonRows={6}>
        {(data) => {
          const view = normalize(data);
          if (view.kind === 'email' && view.email)
            return <EmailViewer doc={view} thread={view.email} />;
          if (view.kind === 'call' && view.call) return <CallViewer doc={view} call={view.call} />;
          return <FileViewer key={view.id} doc={view} />;
        }}
      </AsyncRegion>
    </>
  );
}

/*
 * GET /v1/documents/{id} may come from a server (or mock) that only knows the pre-processing
 * shape of the collection screen; the viewer fields then default to an empty reading.
 */
function normalize(doc: DocumentView): DocumentView {
  return {
    ...doc,
    kind: doc.kind ?? 'file',
    file_name: doc.file_name ?? doc.title,
    collection: doc.collection ?? null,
    page_count: doc.page_count ?? 1,
    focus_page: doc.focus_page ?? 1,
    summary_text: doc.summary_text ?? null,
    type_label: doc.type_label ?? doc.title,
    signals: doc.signals ?? [],
    fields: doc.fields ?? [],
    issue: doc.issue ?? null,
    index_text: doc.index_text ?? null,
  };
}

type Tab = 'fields' | 'chunks' | 'history';
type Mode = 'original' | 'text';

/*
 * Pattern G: the document's header with its actions, the pages on the left, the page in the
 * middle (its original, or its text, which is edited in place) and what the agent read of it on
 * the right.
 */
function FileViewer({ doc }: { doc: DocumentView }) {
  const { navigate } = useAppState();
  const toast = useToast();
  const hasPages = doc.page_count > 0;
  // A citation opens the page it cites (focusPage.ts), with the cited cell's box when it names
  // one (DI-12); otherwise the document's focus page.
  const [focus] = useState(() => takeFocus(doc.id));
  const [pageNo, setPageNo] = useState(() =>
    Math.min(Math.max(focus?.page ?? doc.focus_page, 1), Math.max(doc.page_count, 1)),
  );
  const cited = (p: DocumentPage): DocumentPage =>
    focus?.box && focus.page === p.number
      ? {
          ...p,
          highlights: [
            ...p.highlights,
            { field: 'cited-cell', label: 'Ô được trích', review: false, box: focus.box },
          ],
        }
      : p;
  const [mode, setMode] = useState<Mode>('original');
  const [tab, setTab] = useState<Tab>('fields');
  const [editingPage, setEditingPage] = useState(false);
  const [dialog, setDialog] = useState<'edit' | 'remove' | null>(null);
  // A new upload has no pages until the worker finishes; page 0 is never asked for (422).
  const page = useV1(
    ['getDocumentPage', doc.id, pageNo],
    hasPages ? () => getDocumentPage(doc.id, pageNo) : null,
  );
  // Only a PDF is embedded as itself: any other original (HTML above all) would run in the app's
  // origin from a blob: URL; it is shown as the text the worker extracted.
  const pdf = doc.media === 'pdf';
  const original = useV1(
    ['getDocumentOriginal', doc.id, pdf],
    pdf ? () => getDocumentOriginal(doc.id) : null,
  );
  const paged = pdf || doc.media === 'image';
  const showText = !paged || mode === 'text';
  const collection = doc.collection;
  const back = () =>
    collection ? navigate('data', 'COLLECTION', collection.id) : navigate('data', 'COLLECTIONS');
  const remove = useV1Mutation(() => removeDocument(doc.id), {
    invalidates: [['listLibraryDocuments']],
    onSuccess: () => {
      toast({ tone: 'success', message: `Đã xoá ${doc.title}.` });
      back();
    },
  });
  const download = useV1Mutation(() => getDocumentOriginal(doc.id), {
    onSuccess: (url) => {
      const link = document.createElement('a');
      link.href = url;
      link.download = doc.file_name;
      link.click();
    },
    onError: (e) => toast({ tone: 'error', message: `Không tải được bản gốc. ${e.message}` }),
  });
  const goTo = (n: number) => {
    setEditingPage(false);
    setPageNo(n);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        bordered
        kind="document"
        breadcrumb={['Dữ liệu', 'Tài liệu', ...(collection ? [collection.name] : [])]}
        title={doc.title}
        description={[doc.file_name, doc.validity?.text ?? 'chưa ghi hiệu lực'].join(', ')}
        actions={
          <>
            <Button kind="ghost" loading={download.pending} onClick={() => download.run()}>
              Tải bản gốc
            </Button>
            <Button kind="secondary" onClick={() => setDialog('edit')}>
              Sửa thông tin
            </Button>
            <Menu
              label={`Thao tác khác với ${doc.title}`}
              items={[{ label: 'Xoá tài liệu', danger: true, onSelect: () => setDialog('remove') }]}
            />
          </>
        }
      />
      <div className="flex min-h-0 flex-1">
        {doc.page_count > 1 && (
          <nav
            aria-label="Các trang"
            className="flex w-[72px] shrink-0 flex-col gap-1 overflow-y-auto border-r border-border bg-card p-2 max-[1023px]:hidden"
          >
            {Array.from({ length: doc.page_count }, (_, index) => index + 1).map((n) => (
              <button
                key={n}
                type="button"
                aria-current={n === pageNo ? 'page' : undefined}
                aria-label={`Trang ${n}`}
                onClick={() => goTo(n)}
                className={cn(
                  'flex h-16 items-end justify-center rounded-md border pb-1 text-[12px] tabular-nums',
                  n === pageNo
                    ? 'border-foreground text-foreground'
                    : 'border-border text-muted-foreground hover:border-border-strong',
                )}
              >
                {n}
              </button>
            ))}
          </nav>
        )}
        <section aria-label="Trang tài liệu" className="flex min-w-0 flex-1 flex-col bg-subtle">
          {doc.summary_text && <Notice tone="info">{doc.summary_text}</Notice>}
          <div className="flex flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2">
            <PageButton
              label="Trang trước"
              disabled={pageNo <= 1}
              onClick={() => goTo(pageNo - 1)}
              flip
            />
            <span
              className="whitespace-nowrap text-[13px] text-muted-foreground"
              aria-live="polite"
            >
              {hasPages ? `Trang ${pageNo} / ${doc.page_count}` : 'Đang chuẩn bị trang'}
            </span>
            <PageButton
              label="Trang sau"
              disabled={!hasPages || pageNo >= doc.page_count}
              onClick={() => goTo(pageNo + 1)}
            />
            <span className="flex-1" />
            {paged && (
              <Segmented<Mode>
                label="Cách xem trang"
                value={mode}
                onChange={(next) => {
                  setEditingPage(false);
                  setMode(next);
                }}
                items={[
                  { value: 'original', label: 'Bản gốc' },
                  { value: 'text', label: 'Văn bản' },
                ]}
              />
            )}
            {hasPages && showText && !editingPage && (
              <Button kind="secondary" size="sm" onClick={() => setEditingPage(true)}>
                Sửa văn bản trang
              </Button>
            )}
          </div>
          <div className="flex min-h-0 flex-1 justify-center overflow-auto p-6">
            {!hasPages ? (
              <EmptyState
                icon="file"
                title="Tài liệu đang được chuẩn bị"
                description="Agent đang nhận dạng và tạo các trang đọc. Quay lại sau ít phút."
              />
            ) : (
              <AsyncRegion state={page} what="trang" skeletonRows={8}>
                {(p) =>
                  editingPage ? (
                    <PageEditor
                      documentId={doc.id}
                      pageNo={pageNo}
                      text={p.text}
                      onClose={() => setEditingPage(false)}
                    />
                  ) : showText ? (
                    <PageText page={p} />
                  ) : original.data && cited(p) === p ? (
                    <OriginalPdf url={original.data} fileName={doc.file_name} />
                  ) : hasGeometry(cited(p)) ? (
                    // A cited cell is outlined on the page image: an embedded PDF cannot be drawn on.
                    <PageImage page={cited(p)} />
                  ) : (
                    <PageText page={p} />
                  )
                }
              </AsyncRegion>
            )}
          </div>
        </section>
        <aside
          aria-label="Agent đã đọc"
          className="flex w-[400px] shrink-0 flex-col gap-4 overflow-y-auto border-l border-border bg-card p-4 max-[1023px]:hidden"
        >
          <div className="flex flex-col gap-2">
            <h2 className="text-[14px] font-semibold">{doc.type_label}</h2>
            {doc.signals.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {doc.signals.map((s) => (
                  <StatusChip key={s.text} tone={s.tone}>
                    {s.text}
                  </StatusChip>
                ))}
              </div>
            )}
          </div>
          <Tabs<Tab>
            label="Nội dung agent đọc"
            value={tab}
            onChange={setTab}
            items={[
              // No fields read is not "0 fields": the count shows only when there are some.
              {
                value: 'fields',
                label: doc.fields.length ? `Trường (${formatNumber(doc.fields.length)})` : 'Trường',
              },
              { value: 'chunks', label: 'Đoạn văn' },
              { value: 'history', label: 'Lịch sử' },
            ]}
          />
          <div role="tabpanel" className="flex flex-col gap-4">
            {tab === 'fields' && <FieldsTab doc={doc} onJump={goTo} />}
            {tab === 'chunks' && <ChunksTab doc={doc} onJump={goTo} />}
            {tab === 'history' && <HistoryTab id={doc.id} />}
          </div>
        </aside>
      </div>
      {dialog === 'edit' && (
        <DocumentEditDialog
          document={{
            id: doc.id,
            title: doc.title,
            doc_no: doc.doc_no ?? null,
            issued_on: doc.issued_on ?? null,
            effective_from: doc.effective_from ?? null,
            effective_to: doc.effective_to ?? null,
          }}
          onClose={() => setDialog(null)}
        />
      )}
      <ConfirmDialog
        open={dialog === 'remove'}
        title={`Xoá ${doc.title}?`}
        confirmLabel="Xoá"
        loading={remove.pending}
        error={remove.error?.message}
        onConfirm={() => remove.run()}
        onCancel={() => setDialog(null)}
      >
        Tài liệu rời thư viện và không còn được tìm hay trích dẫn. Tệp gốc vẫn được giữ theo thời
        hạn lưu của bộ sưu tập.
      </ConfirmDialog>
    </div>
  );
}

function OriginalPdf({ url, fileName }: { url: string; fileName: string }) {
  return (
    <iframe
      title={`Bản gốc ${fileName}`}
      src={url}
      className="h-[842px] w-[595px] max-w-full border border-border bg-card"
    />
  );
}

function PageButton({
  label,
  disabled,
  onClick,
  flip = false,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
  flip?: boolean;
}) {
  return (
    <Button
      kind="ghost"
      size="sm"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="size-7 min-w-7 px-0 text-muted-foreground"
    >
      <Icon name="chevron-right" className={flip ? 'rotate-180' : undefined} />
    </Button>
  );
}

/* The page at 560px wide: its image when the server keeps one, else its layout boxes. */
function PageImage({ page }: { page: DocumentPage }) {
  const at = (box: PageBox) => ({
    left: `${(box.x / page.width) * 100}%`,
    top: `${(box.y / page.height) * 100}%`,
    width: `${(box.w / page.width) * 100}%`,
    height: `${(box.h / page.height) * 100}%`,
  });
  return (
    <div
      role="img"
      aria-label={`Trang ${page.number}${page.highlights.length ? `, đánh dấu: ${page.highlights.map((h) => h.label).join(', ')}` : ''}`}
      className="relative w-[560px] max-w-full shrink-0 overflow-hidden border border-border bg-card"
      style={{ aspectRatio: `${page.width} / ${page.height}` }}
    >
      {page.image_url ? (
        <img src={page.image_url} alt="" className="absolute inset-0 size-full object-contain" />
      ) : (
        page.blocks.map((b, i) =>
          b.kind === 'title' ? (
            <span
              key={i}
              className="absolute whitespace-nowrap text-center text-foreground da-heading-3"
              style={at(b.box)}
            >
              {b.text}
            </span>
          ) : (
            <span
              key={i}
              className={cn(
                'absolute rounded-[2px]',
                b.kind === 'heading' ? 'bg-border-strong' : 'bg-subtle',
              )}
              style={at(b.box)}
            />
          ),
        )
      )}
      {page.highlights.map((h) => (
        <span key={h.field}>
          <span
            className={cn(
              'absolute rounded-[3px] border-2',
              h.review ? 'border-warning' : 'border-primary',
            )}
            style={at(h.box)}
          />
          <span
            className={cn(
              'absolute whitespace-nowrap rounded-sm px-da-sm py-da-xs text-primary-foreground da-label',
              h.review ? 'bg-warning' : 'bg-primary',
            )}
            style={{
              right: `${((page.width - h.box.x - h.box.w) / page.width) * 100}%`,
              top: `${((h.box.y - 26) / page.height) * 100}%`,
            }}
          >
            {h.label}
          </span>
        </span>
      ))}
    </div>
  );
}

/* A page that can be drawn as a page: an image, or blocks placed on it. Text-based media
   (html, docx, email) have neither and are read as reflowed text. */
function hasGeometry(page: DocumentPage): boolean {
  return (
    !!page.image_url ||
    page.highlights.length > 0 ||
    page.blocks.some((b) => b.box.w > 0 && b.box.h > 0)
  );
}

/* A table as the worker writes it into a block: one row per line, cells joined by " | ". */
function tableRows(text: string): string[][] | null {
  const lines = text.split('\n');
  if (lines.length < 2 || !lines.every((line) => line.includes(' | '))) return null;
  return lines.map((line) => line.split(' | '));
}

/** The page's stored text, edited where it is read; saving splits its chunks again. */
function PageEditor({
  documentId,
  pageNo,
  text,
  onClose,
}: {
  documentId: string;
  pageNo: number;
  text: string;
  onClose: () => void;
}) {
  const toast = useToast();
  const [draft, setDraft] = useState(text);
  const empty = !draft.trim();
  const save = useV1Mutation(
    () => updateDocument(documentId, { page_no: pageNo, page_text: draft }),
    {
      invalidates: [['getDocumentPage'], ['listChunks'], ['listActivity']],
      onSuccess: () => {
        toast({ tone: 'success', message: `Đã lưu trang ${pageNo}. Các đoạn sẽ được chia lại.` });
        onClose();
      },
    },
  );
  return (
    <form
      aria-label={`Sửa văn bản trang ${pageNo}`}
      className="flex w-[720px] max-w-full flex-col gap-3 self-start rounded-lg border border-border bg-card p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!empty) save.run();
      }}
    >
      <Textarea
        aria-label={`Văn bản trang ${pageNo}`}
        rows={20}
        value={draft}
        error={empty ? 'Trang không được để trống.' : save.error?.message}
        onChange={(event) => setDraft(event.target.value)}
      />
      <div className="flex justify-end gap-2">
        <Button kind="secondary" onClick={onClose}>
          Huỷ
        </Button>
        <Button
          type="submit"
          kind="primary"
          loading={save.pending}
          disabled={empty || draft === text}
        >
          Lưu trang
        </Button>
      </div>
    </form>
  );
}

function PageText({ page }: { page: DocumentPage }) {
  if (page.blocks.length > 0) {
    const structuredText = page.blocks.map((block) => block.text).join('\n');
    return (
      <div className="flex w-[560px] max-w-full shrink-0 flex-col gap-da-md border border-border bg-card p-da-3xl text-foreground">
        {page.blocks.map((block, index) =>
          block.kind === 'picture' && block.image_url ? (
            <figure key={index} className="flex flex-col gap-da-xs">
              <img
                src={block.image_url}
                alt="Hình trong tài liệu"
                className="max-h-[520px] max-w-full object-contain"
              />
              {block.text && (
                <figcaption className="text-muted-foreground da-caption">{block.text}</figcaption>
              )}
            </figure>
          ) : block.kind === 'heading' || block.kind === 'title' ? (
            <h3
              key={index}
              className={cn(
                'text-foreground',
                block.level === 1
                  ? 'da-heading-2'
                  : block.level === 2
                    ? 'da-heading-3'
                    : 'da-body-strong',
              )}
            >
              {block.text}
            </h3>
          ) : tableRows(block.text) ? (
            <Table key={index} className="w-full border-collapse da-body-small">
              <tbody>
                {tableRows(block.text)!.map((row, r) => (
                  <tr key={r} className="border-b border-border">
                    {row.map((cell, c) => (
                      <td key={c} className="px-da-sm py-da-xs align-top">
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </Table>
          ) : (
            <p key={index} className="whitespace-pre-line da-body">
              {block.text}
            </p>
          ),
        )}
        {page.text && !structuredText.includes(page.text) && (
          <p className="whitespace-pre-line da-body">{page.text}</p>
        )}
      </div>
    );
  }
  return (
    <div className="w-[560px] max-w-full shrink-0 whitespace-pre-line border border-border bg-card p-da-3xl text-foreground da-body">
      {page.text}
    </div>
  );
}

function FieldsTab({ doc, onJump }: { doc: DocumentView; onJump: (page: number) => void }) {
  // The api serves no read of a document's extracted values: an empty list says nothing about
  // whether the collection extracts, so only its schema (or its absence) is stated.
  if (doc.fields.length === 0)
    return (
      <p className="text-muted-foreground da-body-small">
        {doc.collection?.has_extraction_schema === false
          ? 'Bộ sưu tập của tài liệu này chưa có lược đồ trích xuất; agent chỉ chia đoạn để tìm kiếm.'
          : doc.collection?.has_extraction_schema
            ? 'Bộ sưu tập có lược đồ trích xuất, nhưng giá trị trích của tài liệu chưa xem được ở đây.'
            : 'Chưa xem được các trường trích của tài liệu này ở đây.'}
      </p>
    );
  return (
    <>
      <ul className="flex flex-col gap-da-xs">
        {doc.fields.map((field) => (
          <FieldRow key={field.name} field={field} onJump={onJump} />
        ))}
      </ul>
      {doc.issue && <IssueBox issue={doc.issue} />}
    </>
  );
}

function FieldRow({ field, onJump }: { field: ExtractedField; onJump: (page: number) => void }) {
  return (
    <li>
      <Button
        wrap
        kind="ghost"
        onClick={() => onJump(field.page)}
        aria-label={`${field.name}: ${field.value}, trang ${field.page}, độ tin ${field.confidence.toFixed(2).replace('.', ',')}`}
        className={cn(
          'h-auto w-full flex-row items-center gap-da-md rounded-md px-da-md py-da-sm text-left hover:bg-subtle',
          field.review ? 'border border-border' : 'border-b border-border',
        )}
      >
        <span className="w-[110px] shrink-0 truncate font-mono text-[12px] text-muted-foreground">
          {field.name}
        </span>
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium" title={field.value}>
          {field.value}
        </span>
        <span className="shrink-0 text-[12px] text-muted-foreground">trang {field.page}</span>
        {/* Only an uncertain value is marked; the others' confidence is plain. */}
        {field.review ? (
          <StatusChip tone="warning">{field.confidence.toFixed(2).replace('.', ',')}</StatusChip>
        ) : (
          <span className="w-9 shrink-0 text-right text-[12px] text-muted-foreground tabular-nums">
            {field.confidence.toFixed(2).replace('.', ',')}
          </span>
        )}
      </Button>
    </li>
  );
}

function IssueBox({ issue }: { issue: FieldIssue }) {
  const toast = useToast();
  const resolve = useV1Mutation(
    () =>
      resolveQualityIssue(issue.quality_issue_id, {
        action: 'correct',
        value: issue.suggested_value,
      }),
    {
      invalidates: [['getDocumentView']],
      onSuccess: () =>
        toast({
          tone: 'success',
          message: `Đã sửa ${issue.field} thành ${issue.suggested_value}.`,
        }),
      onError: (e) => toast({ tone: 'error', message: `Không lưu được. ${e.message}` }),
    },
  );
  const busy = resolve.pending;
  return (
    <div className="flex flex-col gap-da-sm rounded-md border border-warning px-da-lg py-da-md">
      <p className="text-foreground da-body-strong">{issue.title}</p>
      <p className="text-muted-foreground da-caption">{issue.detail}</p>
      <div className="flex flex-wrap gap-x-da-sm gap-y-da-md">
        <Button loading={busy} onClick={() => resolve.run(undefined)}>
          Sửa thành {issue.suggested_value}
        </Button>
      </div>
    </div>
  );
}

function ChunksTab({ doc, onJump }: { doc: DocumentView; onJump: (page: number) => void }) {
  const chunks = useV1(['listChunks', doc, doc.id, doc.page_count], () => listChunks(doc));
  return (
    <AsyncRegion
      state={chunks}
      what="đoạn văn"
      skeletonRows={3}
      isEmpty={(p) => p.items.length === 0}
      empty={<p className="text-muted-foreground da-body-small">Tài liệu chưa được chia đoạn.</p>}
    >
      {(p) => (
        <div className="flex flex-col gap-da-lg">
          <ul className="flex flex-col gap-da-lg">
            {p.items.map((c) => (
              <li key={c.id}>
                <Button
                  wrap
                  kind="ghost"
                  onClick={() => onJump(c.page)}
                  className="h-auto w-full flex-col gap-da-xs rounded-md border border-border px-da-md py-da-sm text-left hover:bg-subtle"
                >
                  <span className="text-[12px] text-muted-foreground">
                    Trang {c.page}, đoạn {c.ordinal}
                  </span>
                  <span className="text-foreground da-body-small">{c.text}</span>
                </Button>
              </li>
            ))}
          </ul>
          {doc.index_text && <p className="text-muted-foreground da-caption">{doc.index_text}</p>}
        </div>
      )}
    </AsyncRegion>
  );
}

function HistoryTab({ id }: { id: string }) {
  const activity = useV1(['listActivity', id], () => listActivity(id));
  return (
    <AsyncRegion
      state={activity}
      what="lịch sử"
      skeletonRows={4}
      isEmpty={(p) => p.items.length === 0}
      empty={<p className="text-muted-foreground da-body-small">Chưa có hoạt động nào.</p>}
    >
      {(p) => (
        <ul className="flex flex-col gap-da-lg">
          {p.items.map((a) => (
            <li key={a.id} className="flex flex-col text-[13px]">
              <span className="text-[12px] text-muted-foreground">{a.when_text}</span>
              {a.text}
            </li>
          ))}
        </ul>
      )}
    </AsyncRegion>
  );
}
