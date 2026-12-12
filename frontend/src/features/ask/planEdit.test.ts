import { describe, expect, it } from 'vitest';
import { planConflict } from './planEdit';

describe('planConflict', () => {
  it('AC-01-03-04 a stale plan edit reloads the version the server names', () => {
    const next = planConflict({
      status: 409,
      code: 'conflict',
      detail: 'Người khác vừa sửa cách hiểu (phiên bản 4). Hãy tải plan mới nhất.',
      errors: [{ field: 'version', message: '4' }],
    });
    expect(next).toEqual({
      reload: true,
      version: 4,
      detail: 'Người khác vừa sửa cách hiểu (phiên bản 4). Hãy tải plan mới nhất.',
    });
  });

  it('leaves any other answer to be applied', () => {
    expect(planConflict({ status: 202, code: 'accepted' })).toBeNull();
    expect(planConflict({ status: 409, code: 'invalid_state' })).toBeNull();
  });
});
