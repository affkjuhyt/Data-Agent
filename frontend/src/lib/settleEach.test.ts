import { describe, expect, it } from 'vitest';
import { settleEach, settledToast } from './settleEach';

describe('settleEach', () => {
  it('splits the items by outcome and words the toast for each', async () => {
    const outcome = await settleEach(['a', 'b', 'c'], async (item) => {
      if (item === 'b') throw new Error('Bị khoá.');
    });
    expect(outcome).toEqual({ done: ['a', 'c'], failed: ['b'], reason: 'Bị khoá.' });
    expect(settledToast(outcome, 'xoá', 'tệp', (item) => item)).toEqual({
      tone: 'error',
      message: 'Đã xoá 2/3 tệp. Chưa được: b. Bị khoá.',
    });
    expect(
      settledToast(await settleEach(['a'], async () => {}), 'xoá', 'tệp', (item) => item),
    ).toEqual({ tone: 'success', message: 'Đã xoá 1 tệp.' });
  });
});
