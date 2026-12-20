import { useState } from 'react';
import { Button, buttonClass } from '../../../design-system/Button';
import { Checkbox } from '../../../design-system/Checkbox';
import { FilterChips } from '../../../design-system/FilterChips';
import { Icon } from '../../../design-system/Icon';
import { Input } from '../../../design-system/Input';
import { Popover } from '../../../design-system/Popover';
import { Textarea } from '../../../design-system/Textarea';
import { useToast } from '../../../design-system/Toast';
import { cn } from '../../../lib/utils';
import { ERROR_KINDS, rateAnswer, type ErrorKind, type MyFeedback } from '../../../lib/v1/feedback';

const ICON_BUTTON = 'size-7 min-w-7 px-0';
const pressedLook = (pressed: boolean) =>
  pressed ? 'bg-accent text-foreground' : 'text-muted-foreground';

/*
 * 👍 / 👎 under an answer. A vote shows at once and is undone with a
 * toast if the server refuses it. 👎 records `down` as it opens its reasons, as ChatGPT does;
 * Gửi adds them, or sends the answer to the steward as `wrong`, which then needs a reason. While
 * the reader's report waits for its reviewer, a second one is not offered (the server refuses it).
 */
export function TurnFeedback({
  answerId,
  initial,
  reportPending = false,
  onReported,
}: {
  answerId: string;
  initial: MyFeedback | null;
  /** The reader reported this answer and no one has decided yet. */
  reportPending?: boolean;
  /** A `wrong` report landed: the answer is under review from now on. */
  onReported?: () => void;
}) {
  const toast = useToast();
  const [rating, setRating] = useState<string | null>(initial?.rating ?? null);
  const [kind, setKind] = useState<ErrorKind | ''>('');
  const [comment, setComment] = useState('');
  const [expected, setExpected] = useState('');
  const [toSteward, setToSteward] = useState(false);
  const [sending, setSending] = useState(false);
  // Gửi waits for the reasonless `down`: landing after it, that one would supersede the reasons.
  const [settling, setSettling] = useState(false);

  const vote = async (body: Parameters<typeof rateAnswer>[1]) => {
    const before = rating;
    setRating(body.rating);
    try {
      await rateAnswer(answerId, body);
      return true;
    } catch (error) {
      setRating(before);
      toast({ tone: 'error', message: `Chưa gửi được phản hồi: ${(error as Error).message}` });
      return false;
    }
  };

  const thumbsUp = async () => {
    if (await vote({ rating: 'up' })) toast({ tone: 'success', message: 'Cảm ơn phản hồi' });
  };

  const report = toSteward && !reportPending;
  const send = async (close: () => void) => {
    setSending(true);
    const sent = await vote({
      rating: report ? 'wrong' : 'down',
      ...(kind && { error_kind: kind }),
      ...(comment.trim() && { comment: comment.trim() }),
      ...(expected.trim() && { expected_value: expected.trim() }),
    });
    setSending(false);
    if (!sent) return;
    close();
    if (report) onReported?.();
    toast({
      tone: 'success',
      message: report ? 'Đã gửi người phụ trách dữ liệu xem' : 'Cảm ơn phản hồi',
    });
  };

  const isDown = rating === 'down' || rating === 'wrong';
  const canSend = report ? kind !== '' : Boolean(kind || comment.trim() || expected.trim());

  return (
    <>
      <Button
        kind="ghost"
        size="sm"
        icon="thumbs-up"
        aria-label="Tốt"
        title="Tốt"
        aria-pressed={rating === 'up'}
        onClick={() => void thumbsUp()}
        className={cn(ICON_BUTTON, pressedLook(rating === 'up'))}
      />
      <Popover
        trigger={<Icon name="thumbs-down" />}
        triggerLabel="Chưa tốt"
        triggerPressed={isDown}
        triggerClassName={buttonClass({
          kind: 'ghost',
          size: 'sm',
          className: cn(ICON_BUTTON, pressedLook(isDown)),
        })}
        label="Vì sao chưa tốt?"
        placement="bottom start"
        className="w-80"
        // Pressing 👎 again only reopens the reasons: the vote is already down.
        onOpenChange={(open) => {
          if (open && !isDown) {
            setSettling(true);
            void vote({ rating: 'down' }).finally(() => setSettling(false));
          }
        }}
      >
        {(close) => (
          <div className="flex flex-col gap-da-md">
            <p className="m-0 text-foreground da-body-strong">Vì sao chưa tốt?</p>
            <div className="flex flex-col gap-da-sm">
              <span className="text-foreground da-body-small">Sai ở đâu?</span>
              <FilterChips label="Sai ở đâu?" items={ERROR_KINDS} value={kind} onChange={setKind} />
            </div>
            <label className="flex flex-col gap-da-xs">
              <span className="text-foreground da-body-small">Ghi chú</span>
              <Textarea
                rows={2}
                value={comment}
                onChange={(event) => setComment(event.target.value)}
              />
            </label>
            <label className="flex flex-col gap-da-xs">
              <span className="text-foreground da-body-small">Con số hoặc cách hiểu đúng</span>
              <Input value={expected} onChange={(event) => setExpected(event.target.value)} />
            </label>
            {reportPending ? (
              <p className="m-0 text-muted-foreground da-caption">
                Bạn đã báo sai câu trả lời này; đang chờ người phụ trách xem.
              </p>
            ) : (
              <div className="flex flex-col gap-da-xs">
                <Checkbox checked={toSteward} onChange={setToSteward}>
                  Gửi người phụ trách dữ liệu xem; nếu đúng, thêm vào bộ câu hỏi chuẩn
                </Checkbox>
                <p className="m-0 pl-6 text-muted-foreground da-caption">
                  Người phụ trách dữ liệu thấy mọi phản hồi và ghi chú; đánh dấu để họ xem và sửa
                  ngay.
                </p>
              </div>
            )}
            <div className="flex justify-end">
              <Button
                kind="primary"
                size="sm"
                disabled={!canSend || settling}
                loading={sending}
                onClick={() => void send(close)}
              >
                Gửi
              </Button>
            </div>
          </div>
        )}
      </Popover>
    </>
  );
}
