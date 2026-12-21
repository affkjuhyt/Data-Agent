import { Button } from '../../../../design-system/Button';
import { useOpenTurnPanel } from '../../hooks/useTurnPanel';

/** "SQL đã chạy" of an older answer: its query in the turn panel's Dữ liệu tab. */
export function SqlBlock({ queryRunId }: { queryRunId: string }) {
  const openPanel = useOpenTurnPanel();
  if (!openPanel) return null;
  return (
    <Button
      kind="ghost"
      size="sm"
      icon="database"
      onClick={() => openPanel('data', queryRunId)}
      className="h-auto w-fit px-0 text-muted-foreground"
    >
      SQL đã chạy
    </Button>
  );
}
