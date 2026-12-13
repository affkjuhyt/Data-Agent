import { useState } from 'react';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Input } from '../../design-system/Input';
import { formatRelative } from '../../lib/formatVN';
import { listWorkspaces } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';

/*
 * Boards on the Dashboard (AN-11, after Elton's dashboards by prompt), on what already keeps a
 * result and refreshes it: a session's tiles.
 * - "Dựng bảng": the person says what the board should show; Hỏi đáp answers it with the agent's
 *   charts, and "Lưu vào phiên → Phiên mới" keeps them as a board. Nothing is written before
 *   that choice.
 * - "Bảng của bạn": the sessions, newest first, each opened as its notebook to read or refresh.
 */
const BOARDS_SHOWN = 6;

export function BuildBoard({ onAsk }: { onAsk: (question: string) => void }) {
  const [text, setText] = useState('');
  const asked = text.trim();
  return (
    <section aria-label="Dựng bảng" className="flex flex-col gap-da-sm">
      <form
        className="flex items-center gap-da-sm max-[639px]:flex-col max-[639px]:items-stretch"
        onSubmit={(event) => {
          event.preventDefault();
          if (asked) onAsk(asked);
        }}
      >
        <Input
          className="min-w-0 flex-1"
          aria-label="Bảng cần dựng"
          placeholder="Ví dụ: doanh thu, số đơn và giá trị đơn Internet theo tháng năm 2013"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <Button kind="primary" type="submit" disabled={!asked}>
          Dựng bảng
        </Button>
      </form>
      <p className="m-0 text-muted-foreground da-caption">
        Agent trả lời bằng biểu đồ. Bấm “Lưu vào phiên” rồi chọn “Phiên mới” để giữ thành một bảng
        làm mới được.
      </p>
    </section>
  );
}

export function YourBoards({ onOpen }: { onOpen: (workspaceId: string) => void }) {
  const boards = useV1(['listWorkspaces'], listWorkspaces);
  return (
    <AsyncRegion state={boards} what="bảng" skeletonRows={2}>
      {(page) => {
        const shown = [...page.items]
          .sort((a, b) => (b.updated_at ?? '').localeCompare(a.updated_at ?? ''))
          .slice(0, BOARDS_SHOWN);
        if (shown.length === 0) return null;
        return (
          <section aria-label="Bảng của bạn" className="flex flex-col gap-da-sm">
            <h2 className="m-0 text-foreground da-heading-3">Bảng của bạn</h2>
            <ul className="grid grid-cols-3 gap-da-md max-[1023px]:grid-cols-2 max-[767px]:grid-cols-1">
              {shown.map((board) => (
                <li key={board.id}>
                  <Button
                    kind="ghost"
                    onClick={() => onOpen(board.id)}
                    className="h-auto w-full flex-col items-start gap-da-xs rounded-lg border border-border bg-card p-da-lg text-left hover:border-border-strong"
                  >
                    <span className="text-foreground da-body-strong">{board.title}</span>
                    <span className="text-muted-foreground da-caption">
                      {board.tile_count} ô
                      {board.last_refreshed_at
                        ? ` · làm mới ${formatRelative(board.last_refreshed_at)}`
                        : ''}
                    </span>
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        );
      }}
    </AsyncRegion>
  );
}
