import { Select } from '../../../design-system/Select';

const SYSTEM = 'system';

/** Who answers: "Hệ thống chọn" (the system picks the agent) or one of the agents asked of by name. */
export function AgentPicker({
  agents,
  value,
  onChange,
}: {
  agents: { id: string; name: string }[];
  value: string | null;
  onChange: (id: string | null) => void;
}) {
  return (
    <Select
      label="Agent trả lời"
      size="sm"
      look="ghost"
      className="w-[170px] shrink-0"
      options={[
        { value: SYSTEM, label: 'Hệ thống chọn' },
        ...agents.map((a) => ({ value: a.id, label: a.name })),
      ]}
      value={value && agents.some((a) => a.id === value) ? value : SYSTEM}
      onChange={(next) => onChange(next === SYSTEM ? null : next)}
    />
  );
}
