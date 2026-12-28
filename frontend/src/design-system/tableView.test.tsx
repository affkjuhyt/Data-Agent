import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useTableView, RecordTable, SortableTh, TablePager, TableToolbar } from './tableView';

type Row = { name: string; kind: string; rows: number };

const ROWS: Row[] = [
  { name: 'forex', kind: 'table', rows: 30 },
  { name: 'countries', kind: 'table', rows: 2 },
  { name: 'rates', kind: 'view', rows: 1 },
];

function Harness({ pageSize = 2 }: { pageSize?: number }) {
  const view = useTableView(ROWS, {
    search: (row) => `${row.name} ${row.kind}`,
    filters: [{ id: 'kind', label: 'Loại', value: (row) => row.kind }],
    sorts: [
      { id: 'name', value: (row) => row.name },
      { id: 'rows', value: (row) => row.rows },
    ],
    pageSize,
  });
  return (
    <div>
      <TableToolbar view={view} placeholder="Tìm bảng" searchLabel="Tìm bảng" />
      <table>
        <thead>
          <tr>
            <SortableTh view={view} column="name">
              Bảng
            </SortableTh>
            <SortableTh view={view} column="rows">
              Dòng
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((row) => (
            <tr key={row.name}>
              <td>{row.name}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <TablePager view={view} />
    </div>
  );
}

describe('table view', () => {
  it('searches, filters, sorts and pages the same rows', () => {
    render(<Harness />);
    expect(screen.getByText('1–2 / 3')).toBeInTheDocument();
    expect(screen.getByText('forex')).toBeInTheDocument();
    expect(screen.queryByText('rates')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Trang sau' }));
    expect(screen.getByText('rates')).toBeInTheDocument();
    expect(screen.queryByText('forex')).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Tìm bảng'), { target: { value: 'count' } });
    expect(screen.getByText('countries')).toBeInTheDocument();
    expect(screen.queryByText('forex')).not.toBeInTheDocument();
    expect(screen.getByText('1–1 / 1')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Tìm bảng'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lọc theo Loại' }));
    fireEvent.click(screen.getByRole('option', { name: 'Loại: view' }));
    expect(screen.getByText('rates')).toBeInTheDocument();
    expect(screen.queryByText('forex')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Lọc theo Loại' }));
    fireEvent.click(screen.getByRole('option', { name: 'Loại: tất cả' }));
    // The header's sort is a button: reached by Tab, pressed with Enter or Space.
    fireEvent.click(screen.getByRole('button', { name: /Dòng/ }));
    expect(screen.getByRole('columnheader', { name: /Dòng/ })).toHaveAttribute(
      'aria-sort',
      'ascending',
    );
    const names = screen
      .getAllByRole('row')
      .slice(1)
      .map((row) => row.textContent);
    expect(names).toEqual(['rates', 'countries']);
  });

  it('changes the rows per page from the pager and goes back to the first page', async () => {
    const many: Row[] = Array.from({ length: 60 }, (_, i) => ({
      name: `t${String(i).padStart(2, '0')}`,
      kind: 'table',
      rows: i,
    }));
    function Page() {
      const view = useTableView(many, {
        search: (row) => row.name,
        sorts: [{ id: 'name', value: (row) => row.name }],
      });
      return <TablePager view={view} />;
    }
    render(<Page />);
    expect(screen.getByText('1–20 / 60')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Trang sau' }));
    expect(screen.getByText('21–40 / 60')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Số dòng mỗi trang/ }));
    fireEvent.click(await screen.findByRole('option', { name: '50 / trang' }));
    expect(screen.getByText('1–50 / 60')).toBeInTheDocument();
  });

  it('settles when rows arrive after the first render, with filters written inline', async () => {
    let renders = 0;
    function Page({ rows }: { rows: Row[] }) {
      if (++renders > 30) throw new Error('render loop');
      const view = useTableView(rows, {
        search: (row) => row.name,
        filters: [{ id: 'kind', label: 'Loại', value: (row) => row.kind }],
        sorts: [{ id: 'name', value: (row) => row.name }],
      });
      return <p>{view.total}</p>;
    }
    const { rerender } = render(<Page rows={[]} />);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    rerender(<Page rows={ROWS} />);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(screen.getByText('3')).toBeInTheDocument();
    expect(renders).toBeLessThan(10);
  });

  it('draws a record table from columns and cells', () => {
    function Page() {
      const view = useTableView(ROWS, {
        search: (row) => row.name,
        sorts: [{ id: 'name', value: (row) => row.name }],
        pageSize: 10,
      });
      return (
        <RecordTable
          view={view}
          rowKey={(row) => row.name}
          columns={[
            { id: 'name', header: 'Bảng', cell: (row) => row.name },
            { id: 'rows', header: 'Dòng', cell: (row) => row.rows, className: 'text-right' },
          ]}
        />
      );
    }
    render(<Page />);
    expect(screen.getByRole('columnheader', { name: /Bảng/ })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'forex' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: '30' })).toHaveClass('text-right');
    fireEvent.click(screen.getByRole('button', { name: /Bảng/ }));
    expect(screen.getByRole('columnheader', { name: /Bảng/ })).toHaveAttribute(
      'aria-sort',
      'ascending',
    );
  });
});
