import { StatusChip } from '../../design-system/StatusChip';
import type { MyHome } from '../../lib/v1/home';

/** The newest digest, as the agents wrote it: shared by the desktop column and the phone read. */
export function BriefingCard({ home }: { home: MyHome | undefined }) {
  if (!home?.briefing) return null;
  return (
    <section className="flex flex-col gap-da-sm rounded-lg border border-border bg-card p-da-md">
      <h2 className="flex items-center gap-da-sm text-foreground da-heading-3">
        {home.briefing.title}
        <StatusChip tone="success">AI</StatusChip>
      </h2>
      <ul className="flex flex-col gap-da-xs text-foreground da-body-small">
        {home.briefing.lines.map((l) => (
          <li key={l}>· {l}</li>
        ))}
      </ul>
      {home.data_note && <p className="text-muted-foreground da-caption">{home.data_note}</p>}
    </section>
  );
}
