import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  ConditionTreeEditor,
  emptyLeaf,
  emptyGroup,
  leafValues,
  type TreeNode,
  valueMode,
} from './ConditionTreeEditor';

describe('condition tree helpers (DF-28)', () => {
  it('maps each op to how many value inputs it needs', () => {
    expect(valueMode('in')).toBe('list');
    expect(valueMode('not_in')).toBe('list');
    expect(valueMode('between')).toBe('two');
    expect(valueMode('is_null')).toBe('none');
    expect(valueMode('is_not_null')).toBe('none');
    expect(valueMode('=')).toBe('one');
    expect(valueMode('>')).toBe('one');
  });

  it('parses leaf values by op', () => {
    expect(leafValues('in', ['a, b , c'])).toEqual(['a', 'b', 'c']);
    expect(leafValues('=', ['x'])).toEqual(['x']);
    expect(leafValues('between', ['1', '10'])).toEqual(['1', '10']);
    expect(leafValues('is_null', ['ignored'])).toEqual([]);
  });

  it('builds an empty leaf and an and-group with one leaf', () => {
    expect(emptyLeaf()).toEqual({ op: 'leaf', leaf: { dimension: '', op: '=', values: [] } });
    const g = emptyGroup();
    expect(g.op).toBe('and');
    expect(g.children).toHaveLength(1);
    expect(g.children?.[0].op).toBe('leaf');
  });
});

const DIMS = [
  { code: 'kich_ban', name: 'Kịch bản' },
  { code: 'vung', name: 'Vùng' },
];

describe('ConditionTreeEditor', () => {
  it('renders a leaf with a dimension and an op control', () => {
    render(
      <ConditionTreeEditor
        value={{ op: 'leaf', leaf: { dimension: 'kich_ban', op: '=', values: ['Actual'] } }}
        onChange={() => {}}
        dimensions={DIMS}
      />,
    );
    expect(screen.getByLabelText('Chiều')).toBeInTheDocument();
    expect(screen.getByLabelText('Toán tử')).toBeInTheDocument();
  });

  it('adding a condition to an AND group emits a tree with two children', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const tree: TreeNode = { op: 'and', children: [emptyLeaf()] };
    render(<ConditionTreeEditor value={tree} onChange={onChange} dimensions={DIMS} />);
    await user.click(screen.getByRole('button', { name: /Thêm điều kiện/ }));
    expect(onChange).toHaveBeenCalled();
    const next = onChange.mock.calls.at(-1)![0] as TreeNode;
    expect(next.op).toBe('and');
    expect(next.children).toHaveLength(2);
  });
});
