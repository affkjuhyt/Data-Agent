import { useState } from 'react';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Notice } from '../../design-system/Notice';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import {
  retireEntity,
  submitEntity,
  type EntityDetail,
  type EntityReview,
} from '../../lib/v1/semanticLayer';
import { useV1Mutation } from '../../lib/v1/useV1';
import { SubjectRequests } from '../inbox/SubjectRequests';
import { EntityDialog } from './EntityDialog';

const MAX_REASON = 500;

/*
 * The selected entity's changes, for a steward: what waits for review and the request it waits
 * in, why the last change's key check failed (a draft is sent again once the data is fixed),
 * "Sửa" and "Ngừng dùng". One change waits at a time, so both are off while one does; retiring
 * an entity something uses is refused, so it is off then too. A draft is retired at once.
 */
export function EntityChanges({ entity }: { entity: EntityDetail & EntityReview }) {
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [retiring, setRetiring] = useState(false);
  const [reason, setReason] = useState('');
  const invalidates = [['getEntityModel'], ['getEntity']];
  const submit = useV1Mutation(() => submitEntity(entity.key), {
    invalidates,
    onSuccess: () => toast({ tone: 'success', message: 'Đã gửi duyệt lại; khoá được kiểm lại.' }),
  });
  const draft = entity.status === 'draft';
  const retire = useV1Mutation(() => retireEntity(entity.key, reason.trim()), {
    invalidates,
    onSuccess: () => {
      toast({
        tone: 'success',
        message: draft
          ? `Đã ngừng dùng bản nháp ${entity.name}.`
          : `Đã gửi đề xuất ngừng dùng ${entity.name}.`,
      });
      setRetiring(false);
    },
  });
  const waiting = entity.pending !== null;
  const resubmittable = draft && !waiting;
  const retirable = (draft || entity.status === 'active') && !waiting;

  return (
    <>
      {waiting && (
        <p className="text-muted-foreground da-body-small">Đang chờ duyệt: {entity.pending}</p>
      )}
      <SubjectRequests subjectKind="entity" subjectId={entity.id} className="px-0" />
      {!waiting && entity.check_failed && (
        <Notice tone="error">
          {draft ? 'Không gửi duyệt được' : 'Thay đổi gần nhất không được gửi duyệt'}:{' '}
          {entity.check_failed}
        </Notice>
      )}
      {retirable && entity.in_use && (
        <p className="text-muted-foreground da-caption">Không ngừng dùng được: {entity.in_use}</p>
      )}
      {submit.error && <Notice tone="error">{submit.error.message}</Notice>}
      <div className="flex flex-wrap gap-da-sm">
        <Button size="sm" disabled={waiting} onClick={() => setEditing(true)}>
          Sửa
        </Button>
        {(draft || entity.status === 'active') && (
          <Button
            size="sm"
            kind="ghost"
            disabled={!retirable || entity.in_use !== null}
            onClick={() => {
              setReason('');
              retire.reset();
              setRetiring(true);
            }}
          >
            Ngừng dùng
          </Button>
        )}
        {resubmittable && (
          <Button size="sm" loading={submit.pending} onClick={() => submit.run()}>
            Gửi duyệt lại
          </Button>
        )}
      </div>
      {editing && <EntityDialog mode="edit" entity={entity} onClose={() => setEditing(false)} />}
      {retiring && (
        <Dialog
          open
          size="sm"
          title={`Ngừng dùng ${entity.name}`}
          description={
            draft
              ? 'Bản nháp chưa từng được agent dùng nên được ngừng dùng ngay; bảng của nó được giải phóng.'
              : 'Thực thể vẫn được dùng cho tới khi người khác chấp nhận đề xuất.'
          }
          submitLabel={draft ? 'Ngừng dùng' : 'Gửi đề xuất'}
          submitting={retire.pending}
          canSubmit={reason.trim().length > 0}
          error={retire.error?.message}
          onSubmit={() => retire.run()}
          onClose={() => setRetiring(false)}
        >
          <Field label="Lý do">
            <Textarea
              value={reason}
              rows={3}
              maxLength={MAX_REASON}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
        </Dialog>
      )}
    </>
  );
}
