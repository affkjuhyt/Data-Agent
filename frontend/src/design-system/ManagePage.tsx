import { PanelLeftClose, PanelLeftOpen, Plus } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { cn } from '../lib/utils';
import { Button } from './Button';
import { Checkbox } from './Checkbox';
import { Input } from './Input';
import { Menu, type MenuEntry } from './Menu';
import { SkeletonRows } from './SkeletonRow';
import {
  ALL_OPTION,
  SortableTh,
  tableEmptyRow,
  TablePager,
  toggled,
  type TableView,
} from './tableView';

const FACET_PREVIEW = 6;
const TEXT_BUTTON =
  'text-[13px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline';

interface ManageColumn<T> {
  /** A sort id from useTableView's `sorts`; without it the header does not sort. */
  id?: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  className?: string;
  /** On the header cell, for what must hide with its column (a responsive `hidden`). */
  headerClassName?: string;
}

/**
 * Pattern A of docs/design/ui.md §4.2, the manage page every list of records uses: facets with
 * counts on the left, "Tìm thấy X / Y", search, select-many, the table, a menu per row and the
 * pager. Create, edit and delete are the page's (its dialog and its api); this lays them out.
 */
export function ManagePage<T>({
  view,
  columns,
  rowKey,
  rowLabel,
  noun,
  searchPlaceholder = 'Tìm…',
  onCreate,
  createLabel,
  onOpen,
  rowActions,
  bulkActions,
  empty,
  loading = false,
  error,
  detail,
  openKey,
  toolbar,
  body,
  facetsTop,
}: {
  view: TableView<T>;
  columns: ManageColumn<T>[];
  rowKey: (row: T) => string;
  /** The row's name for screen readers: "Chọn Core banking". */
  rowLabel: (row: T) => string;
  /** What the rows are, in "Tìm thấy 3 / 12 nguồn". */
  noun: string;
  searchPlaceholder?: string;
  onCreate?: () => void;
  createLabel?: string;
  /** A click on a row opens it (a detail sheet or its page). */
  onOpen?: (row: T) => void;
  rowActions?: (row: T) => MenuEntry[];
  /** Actions on the selected rows, drawn above the table once something is selected. */
  bulkActions?: (rows: T[], clear: () => void) => ReactNode;
  /** Shown instead of the table when there is nothing at all, before any filter. */
  empty?: ReactNode;
  /** The rows have not arrived yet: skeleton rows, not the empty state. */
  loading?: boolean;
  /** What failed and what to do (a Notice with Thử lại), in place of the table. */
  error?: ReactNode;
  /** The open row's panel, beside the table (pattern A: a row opens here, not on a new page). */
  detail?: ReactNode;
  /** Which row the detail panel shows, so the table marks it. */
  openKey?: string | null;
  /** The page's own controls beside the search (a view switch). */
  toolbar?: ReactNode;
  /** Another drawing of the same rows in place of the table (a tree); search and facets still apply. */
  body?: ReactNode;
  /** Above the facets, in the same column: the page's own navigation (a collection list). */
  facetsTop?: ReactNode;
}) {
  const [facetsOpen, setFacetsOpen] = useState(
    () =>
      typeof window === 'undefined' || window.matchMedia?.('(min-width: 1024px)').matches !== false,
  );
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  // A selection belongs to the rows in view: a new page, search or filter starts it again.
  const viewKey = `${view.page}|${view.query}|${view.activeFilters}`;
  useEffect(() => setSelected(new Set()), [viewKey]);
  const hasFacets = view.filters.length > 0;
  const columnCount = columns.length + (bulkActions ? 1 : 0) + (rowActions ? 1 : 0);
  const pageKeys = view.rows.map(rowKey);
  const allOnPage = pageKeys.length > 0 && pageKeys.every((key) => selected.has(key));
  const someOnPage = pageKeys.some((key) => selected.has(key));
  const selectedRows = view.rows.filter((row) => selected.has(rowKey(row)));
  const toggleRow = (key: string) => setSelected((prev) => toggled(prev, key));
  const togglePage = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      for (const key of pageKeys) {
        if (allOnPage) next.delete(key);
        else next.add(key);
      }
      return next;
    });

  if (!loading && !error && view.sourceTotal === 0 && empty) return <>{empty}</>;

  return (
    <div className="flex min-h-0 flex-1 max-[767px]:flex-col">
      {hasFacets && facetsOpen && (
        <aside
          aria-label="Bộ lọc"
          className="flex w-[248px] shrink-0 flex-col gap-5 overflow-y-auto border-r border-border bg-card px-4 py-4 max-[767px]:w-full max-[767px]:border-b max-[767px]:border-r-0"
        >
          {facetsTop}
          <div className="flex items-center gap-2">
            <h2 className="flex-1 text-[14px] font-semibold">Bộ lọc</h2>
            {view.activeFilters > 0 && (
              <button type="button" onClick={view.clearFacets} className={TEXT_BUTTON}>
                Bỏ lọc ({view.activeFilters})
              </button>
            )}
            <button
              type="button"
              onClick={() => setFacetsOpen(false)}
              aria-label="Ẩn bộ lọc"
              className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
            >
              <PanelLeftClose className="size-4" strokeWidth={1.5} aria-hidden />
            </button>
          </div>
          {view.filters.map((spec) => (
            <Facet key={spec.id} view={view} spec={spec} />
          ))}
        </aside>
      )}

      <section className="flex min-w-0 flex-1 flex-col gap-3 px-6 py-4 max-[767px]:px-3">
        <div className="flex flex-wrap items-center gap-2">
          {hasFacets && !facetsOpen && (
            <Button
              kind="ghost"
              size="sm"
              onClick={() => setFacetsOpen(true)}
              aria-label="Hiện bộ lọc"
            >
              <PanelLeftOpen strokeWidth={1.5} aria-hidden />
            </Button>
          )}
          <p className="text-[13px] text-muted-foreground" aria-live="polite">
            Tìm thấy <span className="font-medium text-foreground tabular-nums">{view.total}</span>
            {' / '}
            <span className="tabular-nums">{view.sourceTotal}</span> {noun}
            {view.activeFilters > 0 && `, ${view.activeFilters} bộ lọc`}
          </p>
          <span className="flex-1" />
          {onCreate && (
            <Button kind="primary" onClick={onCreate}>
              <Plus strokeWidth={1.5} aria-hidden />
              {createLabel ?? 'Tạo mới'}
            </Button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Input
            className="w-[360px] max-[639px]:w-full"
            icon="search"
            placeholder={searchPlaceholder}
            aria-label={`Tìm ${noun}`}
            value={view.query}
            onChange={(event) => view.setQuery(event.target.value)}
          />
          {toolbar}
          {selectedRows.length > 0 && bulkActions && (
            <div className="flex items-center gap-2 rounded-md bg-muted px-2 py-1">
              <span className="text-[13px]">Đã chọn {selectedRows.length}</span>
              {bulkActions(selectedRows, () => setSelected(new Set()))}
            </div>
          )}
        </div>

        {error ? (
          error
        ) : body ? (
          body
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-card">
            <table className="w-full border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-border text-left text-[12px] text-muted-foreground">
                  {bulkActions && (
                    <th className="w-10 px-3 py-2.5">
                      <Checkbox
                        checked={allOnPage}
                        indeterminate={someOnPage && !allOnPage}
                        onChange={togglePage}
                      >
                        <span className="sr-only">Chọn cả trang</span>
                      </Checkbox>
                    </th>
                  )}
                  {columns.map((column, index) => (
                    <SortableTh
                      key={column.id ?? index}
                      view={view}
                      column={column.id}
                      className={cn('px-3 py-2.5 font-normal', column.headerClassName)}
                    >
                      {column.header}
                    </SortableTh>
                  ))}
                  {rowActions && <th className="w-10" aria-label="Thao tác" />}
                </tr>
              </thead>
              <tbody>
                {view.rows.map((row) => {
                  const key = rowKey(row);
                  return (
                    <tr
                      key={key}
                      onClick={onOpen ? () => onOpen(row) : undefined}
                      tabIndex={onOpen ? 0 : undefined}
                      aria-label={onOpen ? `Mở ${rowLabel(row)}` : undefined}
                      onKeyDown={
                        onOpen
                          ? (event) => {
                              if (event.target !== event.currentTarget) return;
                              if (event.key === 'Enter' || event.key === ' ') {
                                event.preventDefault();
                                onOpen(row);
                              }
                            }
                          : undefined
                      }
                      className={cn(
                        'h-10 border-b border-border align-middle last:border-b-0',
                        onOpen &&
                          'cursor-pointer hover:bg-muted focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring',
                        (selected.has(key) || openKey === key) && 'bg-muted',
                      )}
                    >
                      {bulkActions && (
                        <td className="px-3" onClick={(event) => event.stopPropagation()}>
                          <Checkbox checked={selected.has(key)} onChange={() => toggleRow(key)}>
                            <span className="sr-only">Chọn {rowLabel(row)}</span>
                          </Checkbox>
                        </td>
                      )}
                      {columns.map((column, index) => (
                        <td key={column.id ?? index} className={cn('px-3 py-2', column.className)}>
                          {column.cell(row)}
                        </td>
                      ))}
                      {rowActions && (
                        <td className="px-2" onClick={(event) => event.stopPropagation()}>
                          <Menu label={`Thao tác với ${rowLabel(row)}`} items={rowActions(row)} />
                        </td>
                      )}
                    </tr>
                  );
                })}
                {loading && view.sourceTotal === 0 && (
                  <tr>
                    <td colSpan={columnCount}>
                      <SkeletonRows count={5} />
                    </td>
                  </tr>
                )}
                {!loading &&
                  view.total === 0 &&
                  tableEmptyRow(columnCount, `Không có ${noun} nào khớp tìm kiếm và bộ lọc.`)}
              </tbody>
            </table>
          </div>
        )}
        {!error && !body && <TablePager view={view} />}
      </section>
      {detail}
    </div>
  );
}

function Facet<T>({ view, spec }: { view: TableView<T>; spec: TableView<T>['filters'][number] }) {
  const { id, label, text } = spec;
  const [expanded, setExpanded] = useState(false);
  const picked = view.facet[id];
  const values = (view.options[id] ?? [])
    .map((option) => option.value)
    .filter((value) => value !== ALL_OPTION);
  const shown = expanded ? values : values.slice(0, FACET_PREVIEW);
  return (
    <fieldset className="flex flex-col gap-1">
      <legend className="pb-1 text-[13px] font-medium">{label}</legend>
      {shown.map((value) => {
        const count = view.facetCounts[id]?.get(value) ?? 0;
        return (
          <div
            key={value}
            className={cn(
              'flex h-7 items-center gap-2',
              count === 0 && !picked?.has(value) && 'opacity-60',
            )}
          >
            <Checkbox
              checked={picked?.has(value) ?? false}
              onChange={() => view.toggleFacet(id, value)}
            >
              <span className="min-w-0 flex-1 truncate">{text ? text(value) : value}</span>
            </Checkbox>
            <span className="ml-auto shrink-0 text-[13px] tabular-nums text-muted-foreground">
              {count}
            </span>
          </div>
        );
      })}
      {values.length > FACET_PREVIEW && (
        <button
          type="button"
          onClick={() => setExpanded((open) => !open)}
          className={cn('self-start', TEXT_BUTTON)}
        >
          {expanded ? 'Thu gọn' : `Thêm ${values.length - FACET_PREVIEW}`}
        </button>
      )}
    </fieldset>
  );
}
