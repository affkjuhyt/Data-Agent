import { useState } from 'react';
import { Dialog } from '../../design-system/Dialog';
import { Field } from '../../design-system/Field';
import { Input } from '../../design-system/Input';
import { useToast } from '../../design-system/Toast';
import { saveAsTemplate } from '../../lib/v1/agentTemplates';
import { useV1Mutation } from '../../lib/v1/useV1';

type TemplateSource = { id: string; name: string };

/** "Lưu thành mẫu": the template takes the agent's current config; the name is the person's. */
export function SaveTemplateDialog({
  agent,
  onClose,
}: {
  agent: TemplateSource | null;
  onClose: () => void;
}) {
  return agent && <SaveForm key={agent.id} agent={agent} onClose={onClose} />;
}

function SaveForm({ agent, onClose }: { agent: TemplateSource; onClose: () => void }) {
  const toast = useToast();
  const [name, setName] = useState(agent.name);
  const save = useV1Mutation(() => saveAsTemplate(agent.id, { name: name.trim() }), {
    invalidates: [['listAgentTemplates']],
    onSuccess: (template) => {
      toast({ tone: 'success', message: `Đã lưu mẫu “${template.name}”` });
      onClose();
    },
  });
  return (
    <Dialog
      open
      title={`Lưu ${agent.name} thành mẫu`}
      description="Mẫu giữ cấu hình hiện tại của agent; cả tổ chức dùng được để tạo agent mới."
      onClose={onClose}
      onSubmit={() => save.run()}
      submitLabel="Lưu thành mẫu"
      submitting={save.pending}
      canSubmit={name.trim() !== ''}
      error={save.error?.message}
    >
      <Field label="Tên mẫu">
        <Input value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
    </Dialog>
  );
}
