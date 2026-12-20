import { useState } from 'react';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { useToast } from '../../design-system/Toast';
import { copyAgent } from '../../lib/v1/agentTemplates';
import { useV1Mutation } from '../../lib/v1/useV1';

const CODE_MAX = 100;
const NAME_MAX = 500;

type CopySource = { id: string; code: string; name: string };

/** "Sao chép": the copy keeps the config and needs its own code and name. */
export function CopyAgentDialog({
  agent,
  onClose,
}: {
  agent: CopySource | null;
  onClose: () => void;
}) {
  return agent && <CopyForm key={agent.id} agent={agent} onClose={onClose} />;
}

function CopyForm({ agent, onClose }: { agent: CopySource; onClose: () => void }) {
  const toast = useToast();
  const [code, setCode] = useState(`${agent.code}_COPY`.slice(0, CODE_MAX));
  const [name, setName] = useState(`${agent.name} (bản sao)`.slice(0, NAME_MAX));
  const copy = useV1Mutation(() => copyAgent(agent.id, { code: code.trim(), name: name.trim() }), {
    invalidates: [['listAgents']],
    onSuccess: (created) => {
      const skipped = created.skipped_skills ?? [];
      toast({
        tone: 'success',
        message: skipped.length
          ? `Đã sao chép thành “${created.name}”. Bỏ qua kỹ năng không dùng được trong Data Space này: ${skipped.join(', ')}.`
          : `Đã sao chép thành “${created.name}”`,
      });
      onClose();
    },
  });
  return (
    <Dialog
      open
      title={`Sao chép ${agent.name}`}
      description="Bản sao giữ cấu hình hiện tại và bắt đầu ở trạng thái nháp."
      onClose={onClose}
      onSubmit={() => copy.run()}
      submitLabel="Sao chép"
      submitting={copy.pending}
      canSubmit={code.trim() !== '' && name.trim() !== ''}
      error={copy.error?.message}
    >
      <div className="flex flex-col gap-da-lg">
        <Field label="Mã agent">
          <Input value={code} maxLength={CODE_MAX} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label="Tên agent">
          <Input value={name} maxLength={NAME_MAX} onChange={(e) => setName(e.target.value)} />
        </Field>
      </div>
    </Dialog>
  );
}
