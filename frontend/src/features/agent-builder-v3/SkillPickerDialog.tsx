import { useMemo, useState } from 'react';
import { Checkbox } from '../../design-system/Checkbox';
import { Dialog } from '../../design-system/Dialog';
import { Input } from '../../design-system/Input';
import { StatusChip } from '../../design-system/StatusChip';
import { folds } from '../../lib/fold';
import type { Skill } from '../../lib/v1/skills';
import { SKILL_TONE } from '../skills/labels';

/*
 * "Chọn kỹ năng" for an agent config (plan pha 2, skill mode Selected): the skills the viewer may
 * see (listSkills is already scoped by A2), each a checkbox. The chosen ids go back on save; the
 * server (create_config) is the gate that a skill is in the agent's Data Space (invariant 13).
 */
export function SkillPickerDialog({
  open,
  value,
  skills,
  onClose,
  onSave,
}: {
  open: boolean;
  value: string[];
  skills: Skill[];
  onClose: () => void;
  onSave: (ids: string[]) => void;
}) {
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set(value));
  const [query, setQuery] = useState('');
  // Re-seed the selection whenever the dialog is (re)opened with a different saved value.
  const [seed, setSeed] = useState(value);
  if (open && seed !== value) {
    setSeed(value);
    setPicked(new Set(value));
  }
  const shown = useMemo(() => {
    const q = query.trim();
    return q ? skills.filter((s) => folds(`${s.name} ${s.scope_label}`, q)) : skills;
  }, [skills, query]);
  const toggle = (id: string) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <Dialog
      open={open}
      size="md"
      title="Chọn kỹ năng"
      description="Agent chỉ dùng được kỹ năng trong Data Space của nó; chủ sở hữu dữ liệu vẫn duyệt khi kích hoạt."
      onClose={onClose}
      onSubmit={() => onSave([...picked])}
      submitLabel={`Chọn ${picked.size}`}
    >
      <Input
        icon="search"
        placeholder="Tìm kỹ năng…"
        aria-label="Tìm kỹ năng"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <ul className="flex max-h-[380px] flex-col divide-y divide-border overflow-y-auto">
        {shown.map((s) => (
          <li key={s.id} className="flex items-start gap-da-sm py-da-sm">
            <Checkbox checked={picked.has(s.id)} onChange={() => toggle(s.id)}>
              <span className="flex min-w-0 flex-col gap-da-xs">
                <span className="flex items-center gap-da-sm">
                  <span className="text-foreground da-body-strong">{s.name}</span>
                  <StatusChip tone={SKILL_TONE[s.status]}>{s.status_text}</StatusChip>
                </span>
                <span className="text-muted-foreground da-caption">
                  {s.scope_label}
                  {s.not_runnable_reason ? ` · ${s.not_runnable_reason}` : ''}
                </span>
              </span>
            </Checkbox>
          </li>
        ))}
        {shown.length === 0 && (
          <li className="py-da-md text-muted-foreground da-body-small">Không có kỹ năng nào.</li>
        )}
      </ul>
    </Dialog>
  );
}
