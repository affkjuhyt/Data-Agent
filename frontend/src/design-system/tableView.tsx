import {
  getCoreRowModel,
  getFacetedRowModel,
  getFacetedUniqueValues,
  getFilteredRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type ColumnFiltersState,
  type SortingState,
} from '@tanstack/react-table';
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { cn } from '../lib/utils';
import { Input } from './Input';
import { Pagination } from './Pagination';
import { Select } from './Select';
import { FILL_FRAME } from './Table';
import { folds } from '../lib/fold';

const TABLE_PAGE_SIZE = 20;
/** The option of a filter that keeps every row. */
export const ALL_OPTION = '_all';
const FILTER = 'filter:';
const SORT = 'sort:';

type ColumnWanted = { single?: string; picked: string[] };

type SortDir = 'asc' | 'desc';

/** A copy of `set` with `value` added, or removed if it was there. */
export function toggled<V>(set: ReadonlySet<V> | undefined, value: V): Set<V> {
  const next = new Set(set);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return next;
}

type TableFilter<T> = {
  id: string;
  /** Shown in the option, as "Chế độ: truy vấn tại chỗ". */
  label: string;
  /** Accessible name of the control. Defaults to "Lọc theo {label}". */
  control?: string;
  value: (row: T) => string;
  text?: (value: string) => string;
};

type TableSort<T> = {
  id: string;
  value: (row: T) => string | number | null | undefined;
};

export type TableView<T> = {
  rows: T[];
  /** Every row the search and filters keep, across pages (a tree draws them all). */
  matchedRows: T[];
  total: number;
  page: number;
  pageSize: number;
  setPage: (page: number) => void;
  /** Rows per page, chosen in the pager; back to page 1. */
  setPageSize: (size: number) => void;
  query: string;
  setQuery: (query: string) => void;
  filters: TableFilter<T>[];
  filter: Record<string, string>;
  setFilter: (id: string, value: string) => void;
  options: Record<string, { value: string; label: string }[]>;
  sort: { id: string; dir: SortDir } | null;
  toggleSort: (id: string) => void;
  /** Rows before search and filters: "Tìm thấy 23 / 96". */
  sourceTotal: number;
  /** Facets: several values of one filter at once, each with how many rows it would leave. */
  facet: Record<string, ReadonlySet<string>>;
  toggleFacet: (id: string, value: string) => void;
  clearFacets: () => void;
  facetCounts: Record<string, Map<string, number>>;
  activeFilters: number;
};

function compareValues(
  a: string | number | null | undefined,
  b: string | number | null | undefined,
): number {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  return String(a).localeCompare(String(b), 'vi', { numeric: true, sensitivity: 'base' });
}

/**
 * Client-side search, filter, sort and pagination for a record table.
 * Pages keep their own cells; this owns the four controls every list must have.
 */
export function useTableView<T>(
  source: readonly T[],
  config: {
    search: (row: T) => string;
    filters?: TableFilter<T>[];
    /** Extra predicate from a control the page draws itself (a status chip row). */
    predicate?: (row: T) => boolean;
    sorts: TableSort<T>[];
    pageSize?: number;
    /** Keep the search, page and facets in the address (one such table per page). */
    url?: boolean;
  },
): TableView<T> {
  const filters = config.filters ?? [];
  const defaultSize = config.pageSize ?? TABLE_PAGE_SIZE;
  const [initial] = useState(() => (config.url ? readUrlState() : undefined));
  const [pageSize, setPageSizeState] = useState(initial?.size ?? defaultSize);
  const [query, setQueryState] = useState(initial?.query ?? '');
  const [filter, setFilterState] = useState<Record<string, string>>({});
  const [sort, setSort] = useState<{ id: string; dir: SortDir } | null>(null);
  const [page, setPage] = useState(initial?.page ?? 1);
  const [facet, setFacet] = useState<Record<string, ReadonlySet<string>>>(initial?.facet ?? {});
  // Back and forward move through addresses another screen wrote: read them again.
  useEffect(() => {
    if (!config.url) return;
    const onPop = () => {
      const next = readUrlState();
      setQueryState(next.query);
      setPage(next.page);
      setFacet(next.facet);
      setPageSizeState(next.size ?? defaultSize);
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, [config.url, defaultSize]);

  const { predicate, search, sorts } = config;
  const data = useMemo(
    () => (predicate ? source.filter(predicate) : [...source]),
    [predicate, source],
  );
  // TanStack Table does the work (the shadcn data-table): one column per filter and per sort.
  const columns = useMemo<ColumnDef<T>[]>(
    () => [
      ...filters.map(
        (spec): ColumnDef<T> => ({
          id: FILTER + spec.id,
          accessorFn: spec.value,
          filterFn: (row, id, wanted: ColumnWanted) => {
            const value = row.getValue<string>(id);
            return (
              (!wanted.single || value === wanted.single) &&
              (wanted.picked.length === 0 || wanted.picked.includes(value))
            );
          },
        }),
      ),
      ...sorts.map(
        (spec): ColumnDef<T> => ({
          id: SORT + spec.id,
          // TanStack puts undefined last in both directions; null is made undefined to join it.
          accessorFn: (row) => spec.value(row) ?? undefined,
          sortingFn: (a, b, id) => compareValues(a.getValue(id), b.getValue(id)),
          sortUndefined: 'last',
        }),
      ),
    ],
    [filters, sorts],
  );
  const columnFilters = useMemo<ColumnFiltersState>(
    () =>
      filters.flatMap((spec) => {
        const single =
          filter[spec.id] && filter[spec.id] !== ALL_OPTION ? filter[spec.id] : undefined;
        const picked = [...(facet[spec.id] ?? [])];
        return single || picked.length
          ? [{ id: FILTER + spec.id, value: { single, picked } satisfies ColumnWanted }]
          : [];
      }),
    [facet, filter, filters],
  );
  const sorting = useMemo<SortingState>(
    () => (sort ? [{ id: SORT + sort.id, desc: sort.dir === 'desc' }] : []),
    [sort],
  );
  const table = useReactTable({
    data,
    columns,
    state: { globalFilter: query.trim(), columnFilters, sorting },
    // Marks and case do not count: "chi nhanh" finds "Chi nhánh" (lib/fold).
    globalFilterFn: (row, _column, wanted: string) => folds(search(row.original), wanted),
    getColumnCanGlobalFilter: () => true,
    // The page is ours (slice below). Left on, each recomputed row model queues a page reset that
    // re-renders, and the inline filters rebuild columnFilters: an endless loop that froze the tab.
    autoResetPageIndex: false,
    getCoreRowModel: getCoreRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFacetedRowModel: getFacetedRowModel(),
    getFacetedUniqueValues: getFacetedUniqueValues(),
  });
  const matched = table.getSortedRowModel().rows;

  const options = useMemo(() => {
    const out: Record<string, { value: string; label: string }[]> = {};
    for (const spec of filters) {
      const values = [...new Set(source.map((row) => spec.value(row)).filter(Boolean))].sort(
        (a, b) => a.localeCompare(b, 'vi'),
      );
      out[spec.id] = [
        { value: ALL_OPTION, label: `${spec.label}: tất cả` },
        ...values.map((value) => ({
          value,
          label: `${spec.label}: ${spec.text ? spec.text(value) : value}`,
        })),
      ];
    }
    return out;
  }, [filters, source]);

  // A facet counts over every condition but its own (TanStack's faceted row model).
  const facetCounts: Record<string, Map<string, number>> = {};
  for (const spec of filters) {
    facetCounts[spec.id] = table.getColumn(FILTER + spec.id)?.getFacetedUniqueValues() ?? new Map();
  }

  const pageCount = Math.max(1, Math.ceil(matched.length / pageSize));
  const current = Math.min(page, pageCount);
  useEffect(() => {
    if (config.url) writeUrlState(query, current, facet, pageSize === defaultSize ? 0 : pageSize);
  }, [config.url, current, facet, query, pageSize, defaultSize]);
  const start = (current - 1) * pageSize;

  const setQuery = (next: string) => {
    setQueryState(next);
    setPage(1);
  };
  const setFilter = (id: string, value: string) => {
    setFilterState((prev) => ({ ...prev, [id]: value }));
    setPage(1);
  };
  const setPageSize = (size: number) => {
    setPageSizeState(size);
    setPage(1);
  };
  const toggleSort = (id: string) => {
    setSort((prev) =>
      prev?.id !== id ? { id, dir: 'asc' } : prev.dir === 'asc' ? { id, dir: 'desc' } : null,
    );
    setPage(1);
  };
  const toggleFacet = (id: string, value: string) => {
    setFacet((prev) => ({ ...prev, [id]: toggled(prev[id], value) }));
    setPage(1);
  };
  const clearFacets = () => {
    setFacet({});
    setFilterState({});
    setPage(1);
  };
  const activeFilters =
    Object.values(facet).reduce((sum, values) => sum + values.size, 0) +
    Object.values(filter).filter((value) => value !== ALL_OPTION).length;

  return {
    rows: matched.slice(start, start + pageSize).map((row) => row.original),
    matchedRows: matched.map((row) => row.original),
    sourceTotal: source.length,
    facet,
    toggleFacet,
    clearFacets,
    facetCounts,
    activeFilters,
    total: matched.length,
    page: current,
    pageSize,
    setPage,
    setPageSize,
    query,
    setQuery,
    filters,
    filter,
    setFilter,
    options,
    sort,
    toggleSort,
  };
}

const FACET_PARAM = 'f.';

function readUrlState() {
  const params = new URLSearchParams(window.location.search);
  const facet: Record<string, ReadonlySet<string>> = {};
  for (const [key, value] of params) {
    if (key.startsWith(FACET_PARAM))
      facet[key.slice(FACET_PARAM.length)] = new Set(value.split(',').map(decodeURIComponent));
  }
  const size = Number(params.get('size'));
  return {
    query: params.get('q') ?? '',
    page: Number(params.get('page')) || 1,
    facet,
    size: size > 0 && size <= 500 ? size : undefined,
  };
}

/** replaceState, not a history entry per keystroke; other parameters of the page are kept. */
function writeUrlState(
  query: string,
  page: number,
  facet: Record<string, ReadonlySet<string>>,
  size: number,
) {
  const params = new URLSearchParams(window.location.search);
  for (const key of [...params.keys()]) if (key.startsWith(FACET_PARAM)) params.delete(key);
  if (query.trim()) params.set('q', query);
  else params.delete('q');
  if (page > 1) params.set('page', String(page));
  else params.delete('page');
  if (size) params.set('size', String(size));
  else params.delete('size');
  for (const [id, values] of Object.entries(facet)) {
    if (values.size) params.set(FACET_PARAM + id, [...values].map(encodeURIComponent).join(','));
  }
  const search = params.toString();
  const next = `${window.location.pathname}${search ? `?${search}` : ''}${window.location.hash}`;
  if (next !== `${window.location.pathname}${window.location.search}${window.location.hash}`) {
    window.history.replaceState(window.history.state, '', next);
  }
}

/*
 * A filter row flows on one line and wraps only when the line is full: the search grows from 240px
 * up to 360px, a select takes what its option needs, every control is 32px high.
 */
export const SEARCH_WIDTH =
  'min-w-[200px] max-w-[360px] flex-1 basis-[240px] max-[639px]:max-w-none';
export const FILTER_WIDTH =
  'w-auto min-w-[160px] max-w-[240px] max-[639px]:w-full max-[639px]:max-w-none';

export function TableToolbar<T>({
  view,
  placeholder = 'Tìm…',
  searchLabel = 'Tìm',
  children,
}: {
  view: TableView<T>;
  placeholder?: string;
  searchLabel?: string;
  /** A page-specific filter (status chips) drawn beside the search box. */
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-da-md">
      <Input
        className={SEARCH_WIDTH}
        icon="search"
        placeholder={placeholder}
        aria-label={searchLabel}
        value={view.query}
        onChange={(event) => view.setQuery(event.target.value)}
      />
      {view.filters.map((spec) => (
        <Select
          key={spec.id}
          className={FILTER_WIDTH}
          label={spec.control ?? `Lọc theo ${spec.label}`}
          value={view.filter[spec.id] ?? ALL_OPTION}
          onChange={(value) => view.setFilter(spec.id, value)}
          options={view.options[spec.id] ?? [{ value: ALL_OPTION, label: `${spec.label}: tất cả` }]}
        />
      ))}
      {children}
    </div>
  );
}

export function SortableTh<T>({
  view,
  column,
  className,
  children,
}: {
  view: TableView<T>;
  column?: string;
  className?: string;
  children?: ReactNode;
}) {
  const active = column != null && view.sort?.id === column;
  const dir = view.sort?.dir;
  // The sort is a button inside the header: a clickable <th> was out of reach of the keyboard.
  return (
    <th
      className={className}
      aria-sort={
        column ? (active ? (dir === 'asc' ? 'ascending' : 'descending') : 'none') : undefined
      }
    >
      {column ? (
        <button
          type="button"
          onClick={() => view.toggleSort(column)}
          className="inline-flex max-w-full cursor-pointer select-none items-center gap-da-xs rounded-sm text-left font-[inherit] text-[inherit] focus-visible:shadow-[var(--focus-ring)] focus-visible:outline-none"
        >
          <span className="min-w-0 truncate">{children}</span>
          <span aria-hidden className={cn('shrink-0', active ? 'opacity-100' : 'opacity-40')}>
            {active ? (view.sort!.dir === 'asc' ? '↑' : '↓') : '↕'}
          </span>
        </button>
      ) : (
        <span className="inline-flex max-w-full items-center gap-da-xs">{children}</span>
      )}
    </th>
  );
}

export function TablePager<T>({ view, className }: { view: TableView<T>; className?: string }) {
  return (
    <Pagination
      page={view.page}
      pageSize={view.pageSize}
      total={view.total}
      onPage={view.setPage}
      onPageSize={view.setPageSize}
      className={className}
    />
  );
}

/** A grid whose columns come from the data (a query result, a sample, a preview). */
export function MatrixTable({
  columns,
  rows,
  className,
  highlightRow,
  searchLabel = 'Tìm trong bảng',
  columnFilter = true,
  fill = false,
}: {
  columns: readonly string[];
  rows: readonly (readonly (string | number | null | undefined)[])[];
  className?: string;
  highlightRow?: number | null;
  searchLabel?: string;
  /** A select of the first column's values. Off for a result whose first column is an id. */
  columnFilter?: boolean;
  /** The search stays put and the grid scrolls under a sticky header. */
  fill?: boolean;
}) {
  const items = rows.map((cells, index) => ({ index, cells }));
  const view = useTableView(items, {
    search: (row) => row.cells.map((cell) => String(cell ?? '')).join(' '),
    filters:
      columnFilter && columns[0]
        ? [{ id: 'first', label: columns[0], value: (row) => String(row.cells[0] ?? '') }]
        : [],
    sorts: columns.map((name, index) => ({
      id: name || String(index),
      value: (row) => row.cells[index],
    })),
  });
  return (
    <div className={cn('flex flex-col gap-da-md', fill && 'h-full min-h-0')}>
      <div className={fill ? 'shrink-0' : undefined}>
        <TableToolbar view={view} placeholder="Tìm trong bảng…" searchLabel={searchLabel} />
      </div>
      <div className={cn('overflow-x-auto', fill && 'min-h-0 flex-1 overflow-auto')}>
        <table className={className}>
          <thead className={fill ? 'sticky top-0 z-10' : undefined}>
            <tr className="border-b border-border bg-subtle text-left text-muted-foreground da-caption">
              {columns.map((column, index) => (
                <SortableTh
                  key={column || index}
                  view={view}
                  column={column || String(index)}
                  className="px-da-lg py-da-md font-normal"
                >
                  {column}
                </SortableTh>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.rows.map((row) => (
              <tr
                key={row.index}
                className={cn(
                  'border-b border-border text-foreground last:border-b-0',
                  highlightRow === row.index && 'bg-accent',
                )}
              >
                {columns.map((_, index) => (
                  <td key={index} className="px-da-lg py-[10px]">
                    {row.cells[index] ?? '—'}
                  </td>
                ))}
              </tr>
            ))}
            {view.total === 0 && tableEmptyRow(Math.max(columns.length, 1))}
          </tbody>
        </table>
      </div>
      <div className={fill ? 'shrink-0' : undefined}>
        <TablePager view={view} />
      </div>
    </div>
  );
}

/** A list whose columns and cells come from the page. Search and sort stay on `view`. */
export function RecordTable<T>({
  view,
  columns,
  rowKey,
  className = 'w-full border-collapse',
  rowClassName = 'border-b border-border align-middle',
  fill = false,
}: {
  view: TableView<T>;
  columns: {
    id?: string;
    header: ReactNode;
    headerClassName?: string;
    className?: string;
    cell: (row: T) => ReactNode;
  }[];
  rowKey: (row: T) => string;
  className?: string;
  rowClassName?: string;
  /** Take the height left in the column; the body scrolls, the pager stays in view. */
  fill?: boolean;
}) {
  return (
    <div className={cn('flex flex-col gap-da-lg', fill && 'min-h-0 flex-1')}>
      <div className={cn('overflow-x-auto', fill && FILL_FRAME)}>
        <table className={className}>
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground da-caption">
              {columns.map((column, index) => (
                <SortableTh
                  key={column.id ?? index}
                  view={view}
                  column={column.id}
                  className={cn('px-da-lg py-da-md font-normal', column.headerClassName)}
                >
                  {column.header}
                </SortableTh>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.rows.map((row) => (
              <tr key={rowKey(row)} className={rowClassName}>
                {columns.map((column, index) => (
                  <td
                    key={column.id ?? index}
                    className={cn('px-da-lg py-da-md', column.className)}
                  >
                    {column.cell(row)}
                  </td>
                ))}
              </tr>
            ))}
            {view.total === 0 && tableEmptyRow(Math.max(columns.length, 1))}
          </tbody>
        </table>
      </div>
      <TablePager view={view} />
    </div>
  );
}

export function tableEmptyRow(colSpan: number, message = 'Không có dòng nào khớp.') {
  return (
    <tr>
      <td colSpan={colSpan} className="px-da-lg py-da-xl text-muted-foreground da-body-small">
        {message}
      </td>
    </tr>
  );
}
