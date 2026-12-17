import { X } from 'lucide-react';
import { useState } from 'react';
import { Controller } from 'react-hook-form';
import { z } from 'zod';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { FormRow, useSchemaForm } from '../../design-system/Form';
import { Input } from '../../design-system/Input';
import { RadioGroup, RadioOption } from '../../design-system/Radio';
import { Segmented } from '../../design-system/Segmented';
import { Select } from '../../design-system/Select';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import {
  createKnowledgePage,
  createKnowledgeVersion,
  getKnowledgeDraftBase,
  listKnowledgePages,
  submitKnowledgeVersion,
  type KnowledgeDraftBase,
  type KnowledgeKind,
  type KnowledgeSource,
} from '../../lib/v1/knowledge';
import { listLibraryDocuments } from '../../lib/v1/library';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { MarkdownContent } from '../ask/components/MarkdownContent';
import { KIND_LABEL } from './knowledgeLabels';

const INVALIDATES = [
  ['listKnowledgePages'],
  ['getKnowledgePage'],
  ['listKnowledgePageVersions'],
  ['getKnowledgeDraftBase'],
];
const KINDS = (Object.keys(KIND_LABEL) as KnowledgeKind[]).map((value) => ({
  value,
  label: KIND_LABEL[value],
}));

/* KnowledgePageCreate (title, kind, index line) for a new page, KnowledgeVersionCreate for both. */
const fields = z.object({
  title: z.string().trim().max(300, 'Tối đa 300 ký tự.'),
  kind: z.enum(['metric', 'entity', 'source', 'topic']),
  index_summary: z.string().trim().max(300, 'Tối đa 300 ký tự.'),
  body: z.string().trim().min(1, 'Viết nội dung trang.').max(20_000, 'Tối đa 20.000 ký tự.'),
  summary: z.string().trim().max(2_000, 'Tối đa 2.000 ký tự.'),
  change_note: z.string().trim().max(2_000, 'Tối đa 2.000 ký tự.'),
  change_size: z.enum(['minor', 'major']),
});
type Fields = z.output<typeof fields>;

interface EditorProps {
  /** Absent: a new page with its first version. */
  page?: { id: string; title: string };
  onClose: () => void;
  onCreated?: (pageId: string) => void;
}

/**
 * A new version starts from the page's newest one: text, sources and the claims, figures and links
 * that cite them. Saving writes a draft; "Lưu và gửi duyệt" also sends it to the owner in Cần bạn.
 */
export function KnowledgeEditorDialog({ page, onClose, onCreated }: EditorProps) {
  const base = useV1(
    ['getKnowledgeDraftBase', page?.id],
    page ? () => getKnowledgeDraftBase(page.id) : null,
  );
  if (!page)
    return (
      <EditorForm
        base={{ body: '', summary: '', sources: [], rest: { claims: [] } }}
        onClose={onClose}
        onCreated={onCreated}
      />
    );
  if (!base.data)
    return (
      <Dialog
        open
        size="lg"
        title={`Sửa ${page.title}`}
        onClose={onClose}
        error={base.error ? `Không đọc được trang. ${base.error.message}` : undefined}
      >
        {!base.error && <p className="text-[13px] text-muted-foreground">Đang đọc…</p>}
      </Dialog>
    );
  return <EditorForm page={page} base={base.data} onClose={onClose} />;
}

function EditorForm({
  page,
  base,
  onClose,
  onCreated,
}: EditorProps & { base: KnowledgeDraftBase }) {
  const toast = useToast();
  const form = useSchemaForm(fields, {
    title: '',
    kind: 'topic',
    index_summary: '',
    body: base.body,
    summary: base.summary,
    change_note: '',
    change_size: 'minor',
  });
  const [sources, setSources] = useState<KnowledgeSource[]>(base.sources);
  const [preview, setPreview] = useState<'write' | 'preview'>('write');
  const documents = useV1(['listLibraryDocuments'], listLibraryDocuments);
  const pages = useV1(['listKnowledgePages'], listKnowledgePages);

  const save = useV1Mutation(
    async ({ values, submit }: { values: Fields; submit: boolean }) => {
      const input = { ...values, sources, rest: base.rest };
      const version = page
        ? await createKnowledgeVersion(page.id, input)
        : await createKnowledgePage(values, { ...input, change_note: '' });
      if (submit) await submitKnowledgeVersion(version.id);
      return version.page_id;
    },
    {
      invalidates: INVALIDATES,
      onSuccess: (pageId, { submit }) => {
        toast({
          tone: 'success',
          message: submit
            ? 'Đã lưu và gửi duyệt. Người sở hữu trang duyệt ở Cần bạn.'
            : 'Đã lưu bản nháp.',
        });
        if (!page) onCreated?.(pageId);
        onClose();
      },
    },
  );

  const errors = form.formState.errors;
  const added = new Set(sources.map((s) => s.source_ref));
  const candidates = [
    ...(documents.data?.items ?? []).map((d) => ({
      value: `document_version:${d.id}`,
      label: `Tài liệu: ${d.title}`,
    })),
    ...(pages.data?.items ?? [])
      .filter((p) => p.id !== page?.id && p.status !== 'retired')
      .map((p) => ({ value: `knowledge_page:${p.id}`, label: `Trang: ${p.title}` })),
  ].filter((option) => !added.has(option.value.split(':')[1]));
  const addSource = (value: string) => {
    const option = candidates.find((c) => c.value === value);
    if (!option) return;
    const [kind, ref] = value.split(':') as [KnowledgeSource['source_kind'], string];
    setSources((list) => [
      ...list,
      {
        source_key: ref,
        source_kind: kind,
        source_ref: ref,
        source_label: option.label.replace(/^(Tài liệu|Trang): /, ''),
        external: false,
        classification: 'internal',
        cited: false,
      },
    ]);
  };
  const noSource = form.formState.isSubmitted && sources.length === 0;
  const run = (submit: boolean) =>
    form.handleSubmit((values) => {
      if (sources.length === 0) return;
      if (!page && !values.title) {
        form.setError('title', { message: 'Đặt tên trang.' });
        return;
      }
      save.run({ values, submit });
    });

  return (
    <Dialog
      open
      size="lg"
      title={page ? `Sửa ${page.title}` : 'Tạo trang tri thức'}
      description={
        page
          ? 'Lưu thành phiên bản mới; trang vẫn phục vụ phiên bản đã chứng nhận cho đến khi bản mới được chứng nhận.'
          : 'Trang mới ở trạng thái nháp; người đọc chỉ thấy khi một phiên bản được chứng nhận.'
      }
      onClose={onClose}
      onSubmit={() => void run(true)()}
      error={save.error?.message}
      footer={
        <>
          <Button kind="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button
            kind="secondary"
            loading={save.pending && save.variables?.submit === false}
            disabled={save.pending}
            onClick={() => void run(false)()}
          >
            Lưu nháp
          </Button>
          <Button
            kind="primary"
            type="submit"
            loading={save.pending && save.variables?.submit === true}
            disabled={save.pending}
          >
            Lưu và gửi duyệt
          </Button>
        </>
      }
    >
      {!page && (
        <>
          <FormRow label="Tên trang" error={errors.title?.message}>
            {(field) => <Input {...field} autoComplete="off" {...form.register('title')} />}
          </FormRow>
          <FormRow label="Loại trang">
            {() => (
              <Controller
                control={form.control}
                name="kind"
                render={({ field }) => (
                  <Select
                    label="Loại trang"
                    value={field.value}
                    onChange={field.onChange}
                    options={KINDS}
                  />
                )}
              />
            )}
          </FormRow>
          <FormRow
            label="Dòng mục lục"
            error={errors.index_summary?.message}
            hint="Một câu agent đọc để biết trang nói về gì."
          >
            {(field) => <Input {...field} {...form.register('index_summary')} />}
          </FormRow>
        </>
      )}
      <FormRow
        label="Nội dung"
        error={errors.body?.message}
        hint="Markdown: ## tiêu đề, - danh sách, **đậm**."
      >
        {(field) => (
          <div className="flex flex-col gap-2">
            <Segmented<'write' | 'preview'>
              label="Chế độ soạn"
              value={preview}
              onChange={setPreview}
              items={[
                { value: 'write', label: 'Soạn' },
                { value: 'preview', label: 'Xem trước' },
              ]}
            />
            {preview === 'write' ? (
              <Textarea {...field} rows={12} className="font-mono" {...form.register('body')} />
            ) : (
              <div
                aria-label="Xem trước nội dung"
                className="min-h-[240px] rounded-md border border-border px-3 py-2"
              >
                <MarkdownContent text={form.watch('body') || '_Chưa có nội dung._'} />
              </div>
            )}
          </div>
        )}
      </FormRow>
      <FormRow
        label="Tóm tắt"
        error={errors.summary?.message}
        hint="Đoạn đầu trang người đọc thấy; để trống thì dùng dòng mục lục."
      >
        {(field) => <Textarea {...field} rows={2} {...form.register('summary')} />}
      </FormRow>
      <FormRow
        label="Nguồn"
        error={noSource ? 'Thêm ít nhất một nguồn.' : undefined}
        hint="Nguồn có khẳng định dẫn tới thì giữ nguyên."
      >
        {(field) => (
          <div className="flex flex-col gap-2" id={field.id}>
            {sources.length > 0 && (
              <ul
                aria-label="Nguồn của trang"
                className="flex flex-col rounded-md border border-border"
              >
                {sources.map((s) => (
                  <li
                    key={s.source_key}
                    className="flex h-9 items-center gap-2 border-b border-border px-3 text-[13px] last:border-b-0"
                  >
                    <span className="min-w-0 flex-1 truncate">{s.source_label}</span>
                    {s.cited ? (
                      <span className="text-[12px] text-muted-foreground">có khẳng định dẫn</span>
                    ) : (
                      <button
                        type="button"
                        aria-label={`Bỏ nguồn ${s.source_label}`}
                        onClick={() =>
                          setSources((list) => list.filter((x) => x.source_key !== s.source_key))
                        }
                        className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
                      >
                        <X className="size-4" strokeWidth={1.5} aria-hidden />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <Select<string>
              label="Thêm nguồn"
              placeholder="Thêm tài liệu hoặc trang làm nguồn…"
              value={null}
              onChange={addSource}
              options={candidates}
            />
          </div>
        )}
      </FormRow>
      {page && (
        <>
          <FormRow
            label="Ghi chú thay đổi"
            error={errors.change_note?.message}
            hint="Người duyệt đọc dòng này trước tiên."
          >
            {(field) => <Input {...field} {...form.register('change_note')} />}
          </FormRow>
          <FormRow label="Mức thay đổi">
            {() => (
              <Controller
                control={form.control}
                name="change_size"
                render={({ field }) => (
                  <RadioGroup
                    label="Mức thay đổi"
                    orientation="horizontal"
                    value={field.value}
                    onChange={field.onChange}
                  >
                    <RadioOption value="minor">Nhỏ: sửa câu chữ, thêm nguồn</RadioOption>
                    <RadioOption value="major">Lớn: đổi nghĩa, đổi khẳng định</RadioOption>
                  </RadioGroup>
                )}
              />
            )}
          </FormRow>
        </>
      )}
    </Dialog>
  );
}
