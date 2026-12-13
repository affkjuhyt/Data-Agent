import { useState } from 'react';
import { Button } from '../../../../design-system/Button';
import { Icon } from '../../../../design-system/Icon';
import { RunSql } from '../RunSql';

/** "SQL đã chạy", folded until asked for; the text is read through its query run (RunSql). */
export function SqlBlock({ queryRunId }: { queryRunId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex flex-col gap-da-xs">
      <Button
        kind="ghost"
        size="sm"
        icon="database"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="h-auto w-fit px-0 text-muted-foreground"
      >
        SQL đã chạy
        <Icon name={open ? 'chevron-down' : 'chevron-right'} size={14} />
      </Button>
      {open && <RunSql queryRunId={queryRunId} />}
    </div>
  );
}
