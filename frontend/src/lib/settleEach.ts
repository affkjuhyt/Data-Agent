import { formatNumber } from './formatVN';

interface Settled<T> {
  done: T[];
  failed: T[];
  /** The first refusal's message, empty when none failed. */
  reason: string;
}

/** One call per item, each on its own: one refusal does not hide which items went through. */
export async function settleEach<T>(
  items: T[],
  call: (item: T) => Promise<unknown>,
): Promise<Settled<T>> {
  const results = await Promise.allSettled(items.map(call));
  const refused = results.find((r): r is PromiseRejectedResult => r.status === 'rejected');
  return {
    done: items.filter((_, index) => results[index].status === 'fulfilled'),
    failed: items.filter((_, index) => results[index].status === 'rejected'),
    reason: refused ? (refused.reason as Error).message : '',
  };
}

/** The toast of a bulk action: "Đã xoá 3 tệp." or which items it could not do and why. */
export function settledToast<T>(
  { done, failed, reason }: Settled<T>,
  verb: string,
  noun: string,
  name: (item: T) => string,
) {
  if (failed.length === 0)
    return {
      tone: 'success',
      message: `Đã ${verb} ${formatNumber(done.length)} ${noun}.`,
    } as const;
  return {
    tone: 'error',
    message: `Đã ${verb} ${done.length}/${done.length + failed.length} ${noun}. Chưa được: ${failed
      .map(name)
      .join(', ')}. ${reason}`,
  } as const;
}
