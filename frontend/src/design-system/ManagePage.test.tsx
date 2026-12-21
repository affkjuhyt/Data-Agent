import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ManagePage } from './ManagePage';
import { useTableView } from './tableView';
import { closeFacet, openFacet } from '../test-utils/facets';

type Source = { id: string; name: string; engine: string; status: string };

const SOURCES: Source[] = [
  { id: '1', name: 'Core banking', engine: 'oracle', status: 'ok' },
  { id: '2', name: 'Sổ cái GL', engine: 'oracle', status: 'ok' },
  { id: '3', name: 'Kho dữ liệu', engine: 'postgres', status: 'ok' },
  { id: '4', name: 'DWH bán lẻ', engine: 'sqlserver', status: 'broken' },
];

function Sources({
  onCreate = vi.fn(),
  onOpen = vi.fn(),
  onDelete = vi.fn(),
  onBulk = vi.fn(),
}: {
  onCreate?: () => void;
  onOpen?: (row: Source) => void;
  onDelete?: (row: Source) => void;
  onBulk?: (rows: Source[]) => void;
}) {
  const view = useTableView(SOURCES, {
    search: (row) => row.name,
    filters: [
      { id: 'engine', label: 'Loại', value: (row) => row.engine },
      { id: 'status', label: 'Trạng thái', value: (row) => row.status },
    ],
    sorts: [{ id: 'name', value: (row) => row.name }],
  });
  return (
    <ManagePage
      view={view}
      noun="nguồn"
      rowKey={(row) => row.id}
      rowLabel={(row) => row.name}
      columns={[{ id: 'name', header: 'Tên', cell: (row) => row.name }]}
      onCreate={onCreate}
      createLabel="Thêm nguồn"
      onOpen={onOpen}
      rowActions={(row) => [{ label: 'Xoá', danger: true, onSelect: () => onDelete(row) }]}
      bulkActions={(rows) => (
        <button type="button" onClick={() => onBulk(rows)}>
          Xoá đã chọn
        </button>
      )}
    />
  );
}

const found = () => screen.getByText(/Tìm thấy/).textContent;

describe('ManagePage', () => {
  it('counts what each facet value would leave and narrows the rows', () => {
    render(<Sources />);
    expect(found()).toBe('Tìm thấy 4 / 4 nguồn');
    const engine = openFacet('Loại');
    const oracle = within(engine).getByText('oracle').closest('div') as HTMLElement;
    expect(oracle).toHaveTextContent('2');
    fireEvent.click(within(engine).getByRole('checkbox', { name: 'oracle' }));
    expect(found()).toBe('Tìm thấy 2 / 4 nguồn, 1 bộ lọc');
    closeFacet();
    // The button names what is picked, and the other facet counts over the oracle rows only.
    expect(screen.getByRole('button', { name: 'Lọc theo Loại: oracle' })).toBeInTheDocument();
    const status = openFacet('Trạng thái');
    expect(within(status).getByText('broken').closest('div')).toHaveTextContent('0');
    closeFacet();
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ lọc (1)' }));
    expect(found()).toBe('Tìm thấy 4 / 4 nguồn');
  });

  it('searches without marks and says when nothing matches', () => {
    render(<Sources />);
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm nguồn' }), {
      target: { value: 'so cai' },
    });
    expect(found()).toBe('Tìm thấy 1 / 4 nguồn');
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm nguồn' }), {
      target: { value: 'không có' },
    });
    expect(screen.getByText('Không có nguồn nào khớp tìm kiếm và bộ lọc.')).toBeInTheDocument();
  });

  it('creates, opens a row, and acts on the selected rows', () => {
    const onCreate = vi.fn();
    const onOpen = vi.fn();
    const onBulk = vi.fn();
    render(<Sources onCreate={onCreate} onOpen={onOpen} onBulk={onBulk} />);
    fireEvent.click(screen.getByRole('button', { name: 'Thêm nguồn' }));
    expect(onCreate).toHaveBeenCalled();
    fireEvent.click(screen.getByText('Core banking'));
    expect(onOpen).toHaveBeenCalledWith(SOURCES[0]);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn Sổ cái GL' }));
    expect(onOpen).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Xoá đã chọn' }));
    expect(onBulk).toHaveBeenCalledWith([SOURCES[1]]);
  });

  it('opens a row from the keyboard and clears the selection on a new search', () => {
    const onOpen = vi.fn();
    render(<Sources onOpen={onOpen} />);
    fireEvent.keyDown(screen.getByRole('row', { name: 'Mở Kho dữ liệu' }), { key: 'Enter' });
    expect(onOpen).toHaveBeenCalledWith(SOURCES[2]);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Chọn Core banking' }));
    expect(screen.getByText('Đã chọn 1')).toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm nguồn' }), {
      target: { value: 'core' },
    });
    expect(screen.queryByText(/Đã chọn/)).toBeNull();
  });
});
