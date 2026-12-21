/**
 * "Bối cảnh nghiệp vụ" beside the chat (AN-07): what the agent knows about the business when it
 * reads a number — a target, a season, an internal rule — so "46%" comes back as "short of the 50%
 * target" instead of a bare figure. A note for the whole Data Space waits for its steward; one for
 * oneself applies at once. The steward approves or sets a note aside here, where the questions are.
 */
import { useState } from 'react';
import { Badge } from '../../../design-system/Badge';
import { Button } from '../../../design-system/Button';
import { Drawer } from '../../../design-system/Drawer';
import { Segmented } from '../../../design-system/Segmented';
import { Select } from '../../../design-system/Select';
import { Textarea } from '../../../design-system/Textarea';
import {
  type BusinessNote,
  NOTE_KIND_TEXT,
  REMEMBERED_KIND_TEXT,
  type NoteKind,
  type NoteScope,
  addBusinessNote,
  deleteBusinessNote,
  forgetMyMemory,
  listMyMemories,
  setNoteStatus,
} from '../../../lib/v1/businessNotes';
import { useV1, useV1Mutation } from '../../../lib/v1/useV1';

const KEY = ['listBusinessNotes'];

const EXAMPLES = [
  'Mục tiêu doanh thu quý 4/2026 là 12 tỷ đồng',
  'Mùa cao điểm là tháng 11 và 12; tháng 2 thấp vì nghỉ Tết',
  'Doanh thu thuần = doanh thu trừ hàng trả lại và khuyến mãi',
];

export function BusinessNotesDrawer({
  open,
  notes,
  onClose,
}: {
  open: boolean;
  notes: BusinessNote[];
  onClose: () => void;
}) {
  const [content, setContent] = useState('');
  const [kind, setKind] = useState<NoteKind>('decision');
  const [scope, setScope] = useState<NoteScope>('data_space');
  const add = useV1Mutation(addBusinessNote, {
    invalidates: [KEY],
    onSuccess: () => setContent(''),
  });
  const decide = useV1Mutation(
    ({ id, status }: { id: string; status: BusinessNote['status'] }) => setNoteStatus(id, status),
    { invalidates: [KEY] },
  );
  const remove = useV1Mutation(deleteBusinessNote, { invalidates: [KEY] });
  // What the agent kept of the person by itself (agentic/memory.py), read only while open.
  const remembered = useV1(['listMyMemories'], open ? listMyMemories : null);
  const forget = useV1Mutation(forgetMyMemory, { invalidates: [['listMyMemories']] });
  const facts = Array.isArray(remembered.data) ? remembered.data : [];
  // What one person taught the agent becomes the space's once the steward accepts it: a target or
  // a definition said in a question is everyone's knowledge, not one asker's.
  const share = useV1Mutation(addBusinessNote, { invalidates: [KEY] });
  const shared = new Set(
    notes.filter((n) => n.scope === 'data_space').map((n) => n.content.trim()),
  );

  const space = notes.filter((n) => n.scope === 'data_space' && n.status === 'active');
  const waiting = notes.filter((n) => n.scope === 'data_space' && n.status === 'pending_review');
  const mine = notes.filter((n) => n.scope === 'user');
  const set_aside = notes.filter(
    (n) => n.scope === 'data_space' && (n.status === 'disabled' || n.status === 'conflict'),
  );
  const error = add.error ?? decide.error ?? remove.error ?? forget.error ?? share.error;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width="md"
      title="Bối cảnh nghiệp vụ"
      description="Agent đọc các ghi chú này ở mỗi câu hỏi để đánh giá con số: đạt mục tiêu chưa, có đúng mùa vụ không. Ghi chú không thay chỉ số chuẩn."
    >
      <form
        className="flex flex-col gap-da-md rounded-lg border border-border p-da-lg"
        onSubmit={(e) => {
          e.preventDefault();
          if (content.trim()) add.run({ content: content.trim(), kind, scope });
        }}
      >
        <Textarea
          aria-label="Nội dung ghi chú"
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder={EXAMPLES[0]}
          rows={3}
          maxLength={2000}
        />
        <div className="flex flex-wrap items-center gap-da-md">
          <Select<NoteKind>
            label="Loại ghi chú"
            size="sm"
            value={kind}
            onChange={(v) => setKind(v)}
            options={(Object.keys(NOTE_KIND_TEXT) as NoteKind[]).map((k) => ({
              value: k,
              label: NOTE_KIND_TEXT[k],
            }))}
          />
          <Segmented<NoteScope>
            label="Áp dụng cho"
            value={scope}
            onChange={(v) => setScope(v)}
            items={[
              { value: 'data_space', label: 'Cả Data Space' },
              { value: 'user', label: 'Chỉ mình tôi' },
            ]}
          />
        </div>
        <div className="flex items-center justify-between gap-da-md">
          <p className="m-0 text-muted-foreground da-caption">
            {scope === 'data_space'
              ? 'Ghi chú chung chờ người phụ trách Data Space duyệt.'
              : 'Chỉ áp dụng cho câu hỏi của bạn, có hiệu lực ngay.'}
          </p>
          <Button
            type="submit"
            kind="primary"
            size="sm"
            loading={add.pending}
            disabled={!content.trim()}
          >
            Thêm ghi chú
          </Button>
        </div>
      </form>
      {error && (
        <p role="alert" className="mt-da-md text-error da-caption">
          {error.message}
        </p>
      )}

      {notes.length === 0 && (
        <div className="mt-da-xl flex flex-col gap-da-sm">
          <p className="m-0 text-muted-foreground da-body">
            Chưa có ghi chú nào. Ví dụ những điều giúp agent nhận xét đúng:
          </p>
          <ul className="m-0 flex flex-col gap-da-xs pl-da-lg text-foreground da-body">
            {EXAMPLES.map((e) => (
              <li key={e}>
                <Button
                  wrap
                  kind="ghost"
                  size="sm"
                  className="h-auto px-0 py-0 text-left underline-offset-2 hover:underline"
                  onClick={() => setContent(e)}
                >
                  {e}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <Group title="Chờ duyệt" notes={waiting}>
        {(n) => (
          <>
            <Button
              size="sm"
              kind="primary"
              onClick={() => decide.run({ id: n.id, status: 'active' })}
            >
              Duyệt
            </Button>
            <Button
              size="sm"
              kind="ghost"
              onClick={() => decide.run({ id: n.id, status: 'disabled' })}
            >
              Bỏ qua
            </Button>
          </>
        )}
      </Group>
      <Group title="Của Data Space" notes={space}>
        {(n) => (
          <Button
            size="sm"
            kind="ghost"
            onClick={() => decide.run({ id: n.id, status: 'disabled' })}
          >
            Tắt
          </Button>
        )}
      </Group>
      <Group title="Của riêng tôi" notes={mine}>
        {(n) => (
          <Button size="sm" kind="ghost" onClick={() => remove.run(n.id)}>
            Xoá
          </Button>
        )}
      </Group>
      <Group title="Đã tắt" notes={set_aside}>
        {(n) => (
          <Button size="sm" kind="ghost" onClick={() => decide.run({ id: n.id, status: 'active' })}>
            Bật lại
          </Button>
        )}
      </Group>
      {facts.length > 0 && (
        <section aria-label="Agent ghi nhớ về bạn" className="mt-da-xl flex flex-col gap-da-sm">
          <h3 className="m-0 text-muted-foreground da-label">
            Agent ghi nhớ về bạn · {facts.length}
          </h3>
          <p className="m-0 text-muted-foreground da-caption">
            Agent tự ghi lại điều bạn nói nên nhớ lâu và dùng ở các câu hỏi sau. Chỉ bạn thấy; bấm
            Quên để bỏ, hoặc Chia sẻ để cả Data Space dùng sau khi người phụ trách duyệt.
          </p>
          <ul className="m-0 flex list-none flex-col gap-da-sm p-0">
            {facts.map((f) => (
              <li
                key={f.id}
                className="flex items-start gap-da-sm rounded-lg border border-border p-da-md"
              >
                <p className="m-0 min-w-0 flex-1 text-foreground da-body">{f.content}</p>
                <Badge>{REMEMBERED_KIND_TEXT[f.kind] ?? f.kind}</Badge>
                {f.kind !== 'preference' &&
                  (shared.has(f.content.trim()) ? (
                    <Badge tone="success">Đã chia sẻ</Badge>
                  ) : (
                    <Button
                      size="sm"
                      kind="ghost"
                      loading={share.pending && share.variables?.content === f.content}
                      onClick={() =>
                        share.run({
                          content: f.content,
                          kind: f.kind === 'feedback' ? 'data_insight' : 'domain_context',
                          scope: 'data_space',
                        })
                      }
                    >
                      Chia sẻ
                    </Button>
                  ))}
                <Button size="sm" kind="ghost" onClick={() => forget.run(f.id)}>
                  Quên
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Drawer>
  );
}

function Group({
  title,
  notes,
  children,
}: {
  title: string;
  notes: BusinessNote[];
  children: (note: BusinessNote) => React.ReactNode;
}) {
  if (notes.length === 0) return null;
  return (
    <section aria-label={title} className="mt-da-xl flex flex-col gap-da-sm">
      <h3 className="m-0 text-muted-foreground da-label">
        {title} · {notes.length}
      </h3>
      <ul className="m-0 flex list-none flex-col gap-da-sm p-0">
        {notes.map((n) => (
          <li
            key={n.id}
            className="flex flex-col gap-da-sm rounded-lg border border-border p-da-md"
          >
            <div className="flex items-start gap-da-sm">
              <p className="m-0 min-w-0 flex-1 whitespace-pre-wrap text-foreground da-body">
                {n.content}
              </p>
              <Badge>{NOTE_KIND_TEXT[n.kind] ?? n.kind}</Badge>
            </div>
            <div className="flex justify-end gap-da-sm">{children(n)}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}
