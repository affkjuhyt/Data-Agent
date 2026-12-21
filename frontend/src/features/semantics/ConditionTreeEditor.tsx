import { Button } from '../../design-system/Button';
import { Input } from '../../design-system/Input';
import { Select } from '../../design-system/Select';

/*
 * DF-28: bộ dựng cây hạn định nghiệp vụ. Cây định kiểu khớp backend
 * ({op: and|or|not|leaf, leaf?: {dimension, op, values}, children?: [...]}); không nhập SQL thô.
 * Server là nơi xác thực; đây chỉ dựng JSON và kiểm nhẹ (chọn chiều, op, giá trị theo op).
 */

export interface Leaf {
  dimension: string;
  op: string;
  values: string[];
}

export interface TreeNode {
  op: 'and' | 'or' | 'not' | 'leaf';
  leaf?: Leaf;
  children?: TreeNode[];
}

const LEAF_OPS = [
  { value: 'in', label: 'thuộc' },
  { value: 'not_in', label: 'không thuộc' },
  { value: '=', label: '=' },
  { value: '!=', label: '≠' },
  { value: '<', label: '<' },
  { value: '>', label: '>' },
  { value: '<=', label: '≤' },
  { value: '>=', label: '≥' },
  { value: 'between', label: 'trong khoảng' },
  { value: 'is_null', label: 'trống' },
  { value: 'is_not_null', label: 'không trống' },
];

export function valueMode(op: string): 'list' | 'one' | 'two' | 'none' {
  if (op === 'in' || op === 'not_in') return 'list';
  if (op === 'between') return 'two';
  if (op === 'is_null' || op === 'is_not_null') return 'none';
  return 'one';
}

/** Chuẩn hoá giá trị lá theo op: list tách theo dấu phẩy, two giữ hai ô, none rỗng. */
export function leafValues(op: string, raw: string[]): string[] {
  const mode = valueMode(op);
  if (mode === 'none') return [];
  if (mode === 'list')
    return (raw[0] ?? '')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
  if (mode === 'two') return [raw[0] ?? '', raw[1] ?? ''];
  return [raw[0] ?? ''];
}

export const emptyLeaf = (): TreeNode => ({
  op: 'leaf',
  leaf: { dimension: '', op: '=', values: [] },
});
export const emptyGroup = (): TreeNode => ({ op: 'and', children: [emptyLeaf()] });
const emptyNot = (): TreeNode => ({ op: 'not', children: [emptyGroup()] });

/** Normalise a tree before submit: drop the blank list values typing leaves behind. */
export function cleanTree(node: TreeNode): TreeNode {
  if (node.op === 'leaf') {
    const leaf = node.leaf ?? { dimension: '', op: '=', values: [] };
    const values =
      valueMode(leaf.op) === 'list'
        ? leaf.values.map((v) => v.trim()).filter(Boolean)
        : leaf.values;
    return { op: 'leaf', leaf: { ...leaf, values } };
  }
  return { ...node, children: (node.children ?? []).map(cleanTree) };
}

interface Props {
  value: TreeNode;
  onChange: (value: TreeNode) => void;
  depth?: number;
  onRemove?: () => void;
}

export function ConditionTreeEditor({ value, onChange, depth = 0, onRemove }: Props) {
  if (value.op === 'leaf') {
    const leaf = value.leaf ?? { dimension: '', op: '=', values: [] };
    const set = (next: Partial<Leaf>) => onChange({ op: 'leaf', leaf: { ...leaf, ...next } });
    const mode = valueMode(leaf.op);
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Input
          aria-label="Chiều"
          placeholder="mã chiều"
          value={leaf.dimension}
          onChange={(e) => set({ dimension: e.target.value })}
        />
        <Select
          label="Toán tử"
          size="sm"
          value={leaf.op}
          options={LEAF_OPS}
          onChange={(op) => set({ op, values: leafValues(op, leaf.values) })}
        />
        {mode === 'one' && (
          <Input
            aria-label="Giá trị"
            value={leaf.values[0] ?? ''}
            onChange={(e) => set({ values: [e.target.value] })}
          />
        )}
        {mode === 'list' && (
          <Input
            aria-label="Giá trị (phân tách bằng dấu phẩy)"
            // Split without dropping empties so a trailing separator survives each keystroke;
            // cleanTree trims and drops the blanks at submit.
            value={leaf.values.join(',')}
            onChange={(e) => set({ values: e.target.value.split(',') })}
          />
        )}
        {mode === 'two' && (
          <>
            <Input
              aria-label="Từ"
              value={leaf.values[0] ?? ''}
              onChange={(e) => set({ values: [e.target.value, leaf.values[1] ?? ''] })}
            />
            <Input
              aria-label="Đến"
              value={leaf.values[1] ?? ''}
              onChange={(e) => set({ values: [leaf.values[0] ?? '', e.target.value] })}
            />
          </>
        )}
        {onRemove && (
          <Button kind="ghost" size="sm" onClick={onRemove} aria-label="Xoá điều kiện">
            ✕
          </Button>
        )}
      </div>
    );
  }

  const children = value.children ?? [];
  const setChild = (i: number, next: TreeNode) =>
    onChange({ ...value, children: children.map((c, j) => (j === i ? next : c)) });
  const removeChild = (i: number) =>
    onChange({ ...value, children: children.filter((_, j) => j !== i) });

  if (value.op === 'not') {
    const child = children[0] ?? emptyLeaf();
    return (
      <div className="rounded-md border border-border p-2">
        <div className="mb-1 flex items-center gap-2">
          <span className="text-sm font-medium">KHÔNG</span>
          {onRemove && (
            <Button kind="ghost" size="sm" onClick={onRemove} aria-label="Xoá nhóm">
              ✕
            </Button>
          )}
        </div>
        <ConditionTreeEditor
          value={child}
          onChange={(next) => onChange({ op: 'not', children: [next] })}
          depth={depth + 1}
        />
      </div>
    );
  }

  // and / or group
  return (
    <div className="rounded-md border border-border p-2">
      <div className="mb-2 flex items-center gap-2">
        <Select
          label="Cách nối"
          size="sm"
          value={value.op}
          options={[
            { value: 'and', label: 'TẤT CẢ (AND)' },
            { value: 'or', label: 'BẤT KỲ (OR)' },
          ]}
          onChange={(op) => onChange({ ...value, op: op as 'and' | 'or' })}
        />
        {onRemove && (
          <Button kind="ghost" size="sm" onClick={onRemove} aria-label="Xoá nhóm">
            ✕
          </Button>
        )}
      </div>
      <div className="flex flex-col gap-2 pl-3">
        {children.map((child, i) => (
          <ConditionTreeEditor
            key={i}
            value={child}
            onChange={(next) => setChild(i, next)}
            depth={depth + 1}
            onRemove={children.length > 1 ? () => removeChild(i) : undefined}
          />
        ))}
      </div>
      <div className="mt-2 flex gap-2">
        <Button
          kind="ghost"
          size="sm"
          onClick={() => onChange({ ...value, children: [...children, emptyLeaf()] })}
        >
          + Thêm điều kiện
        </Button>
        <Button
          kind="ghost"
          size="sm"
          onClick={() => onChange({ ...value, children: [...children, emptyGroup()] })}
        >
          + Thêm nhóm
        </Button>
        <Button
          kind="ghost"
          size="sm"
          onClick={() => onChange({ ...value, children: [...children, emptyNot()] })}
        >
          + Thêm phủ định
        </Button>
      </div>
    </div>
  );
}
