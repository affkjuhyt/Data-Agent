import { useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { Select } from '../../design-system/Select';
import { listWorkspaces } from '../../lib/v1/api';
import { createBlankWorkspace } from '../../lib/v1/sessions';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

/*
 * "Lưu vào phiên": the design has no dashboards; a result or an answer is kept as a tile of a
 * session (P02, POST /v1/workspaces/{id}/tiles). The caller does the save for the chosen session.
 * With `newTitle` the list also offers a new session of that name, made only when Lưu is pressed
 * (AN-11: a board the agent's answer builds is written once the person accepts it, not before).
 */
const NEW = '__new__';

export function SaveToSessionDialog({
  onClose,
  onSave,
  onSaved,
  newTitle,
  onSaveNew,
}: {
  onClose: () => void;
  onSave: (workspaceId: string) => Promise<unknown>;
  onSaved: (workspaceId: string, title: string) => void;
  /** The name of a new session to offer; none, only existing sessions are listed. */
  newTitle?: string;
  /** How a new session is filled when it differs from adding to one (an answer as a board). */
  onSaveNew?: (workspaceId: string) => Promise<unknown>;
}) {
  const sessions = useV1(['listWorkspaces'], listWorkspaces);
  const [target, setTarget] = useState<string | null>(null);
  const save = useV1Mutation(
    async (chosen: string) => {
      if (chosen !== NEW || !newTitle) {
        await onSave(chosen);
        return { id: chosen, title: sessions.data?.items.find((w) => w.id === chosen)?.title };
      }
      const made = await createBlankWorkspace(newTitle);
      await (onSaveNew ?? onSave)(made.id);
      return { id: made.id, title: made.title };
    },
    { onSuccess: (saved) => onSaved(saved.id, saved.title ?? 'phiên') },
  );
  return (
    <Dialog
      open
      title="Lưu vào phiên"
      onClose={onClose}
      footer={
        <>
          <Button kind="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button
            kind="primary"
            disabled={!target}
            loading={save.pending}
            onClick={() => target && save.run(target)}
          >
            Lưu
          </Button>
        </>
      }
    >
      <AsyncRegion state={sessions} what="danh sách phiên" skeletonRows={2}>
        {(page) => (
          <Select
            label="Phiên đích"
            placeholder="Chọn phiên…"
            value={target}
            onChange={setTarget}
            options={[
              ...(newTitle ? [{ value: NEW, label: `Phiên mới: ${newTitle}` }] : []),
              ...page.items.map((w) => ({ value: w.id, label: w.title })),
            ]}
          />
        )}
      </AsyncRegion>
      {save.error && <p className="text-error da-caption">Không lưu được: {save.error.message}</p>}
    </Dialog>
  );
}
