import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  cleanTree,
  ConditionTreeEditor,
  emptyLeaf,
  emptyGroup,
  leafValues,
  type TreeNode,
  valueMode,
} from './ConditionTreeEditor';

/** A controlled host so typing re-renders the editor exactly as the dialogs do. */
function Host({ initial, onTree }: { initial: TreeNode; onTree: (t: TreeNode) => void }) {
  const [tree, setTree] = useState(initial);
  return (
    <ConditionTreeEditor
      value={tree}
      onChange={(t) => {
        setTree(t);
        onTree(t);
      }}
    />
  );
}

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

describe('ConditionTreeEditor', () => {
  it('renders a leaf with a dimension and an op control', () => {
    render(
      <ConditionTreeEditor
        value={{ op: 'leaf', leaf: { dimension: 'kich_ban', op: '=', values: ['Actual'] } }}
        onChange={() => {}}
      />,
    );
    expect(screen.getByLabelText('Chiều')).toBeInTheDocument();
    expect(screen.getByLabelText('Toán tử')).toBeInTheDocument();
  });

  it('adding a condition to an AND group emits a tree with two children', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const tree: TreeNode = { op: 'and', children: [emptyLeaf()] };
    render(<ConditionTreeEditor value={tree} onChange={onChange} />);
    await user.click(screen.getByRole('button', { name: /Thêm điều kiện/ }));
    expect(onChange).toHaveBeenCalled();
    const next = onChange.mock.calls.at(-1)![0] as TreeNode;
    expect(next.op).toBe('and');
    expect(next.children).toHaveLength(2);
  });

  it('lets a comma-separated list be typed without eating the separator', async () => {
    const user = userEvent.setup();
    let latest: TreeNode = emptyLeaf();
    render(
      <Host
        initial={{ op: 'leaf', leaf: { dimension: 'kich_ban', op: 'in', values: [] } }}
        onTree={(t) => (latest = t)}
      />,
    );
    await user.type(screen.getByLabelText(/Giá trị/), 'Actual,Budget');
    expect(latest.leaf?.values).toEqual(['Actual', 'Budget']);
  });

  it('can author a NOT node from an AND group', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <ConditionTreeEditor value={{ op: 'and', children: [emptyLeaf()] }} onChange={onChange} />,
    );
    await user.click(screen.getByRole('button', { name: /Thêm phủ định/ }));
    const next = onChange.mock.calls.at(-1)![0] as TreeNode;
    expect(next.children?.at(-1)?.op).toBe('not');
    expect(next.children?.at(-1)?.children).toHaveLength(1);
  });
});

describe('cleanTree (DF-28)', () => {
  it('drops empty list values and blank between/one values on serialize', () => {
    const tree: TreeNode = {
      op: 'and',
      children: [
        { op: 'leaf', leaf: { dimension: 'kich_ban', op: 'in', values: ['Actual', '', 'Budget'] } },
        { op: 'not', children: [{ op: 'leaf', leaf: { dimension: 'x', op: '=', values: ['a'] } }] },
      ],
    };
    const cleaned = cleanTree(tree);
    expect(cleaned.children?.[0].leaf?.values).toEqual(['Actual', 'Budget']);
  });
});
