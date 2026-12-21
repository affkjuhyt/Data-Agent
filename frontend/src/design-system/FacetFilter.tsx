import { ListFilter } from 'lucide-react';
import { useState } from 'react';
import { cn } from '../lib/utils';
import { Checkbox } from './Checkbox';
import { Input } from './Input';
import { Popover } from './Popover';
import { ALL_OPTION, type TableView } from './tableView';

// Past this many values the panel gets its own search box.
const SEARCH_FROM = 8;
// Picked values named on the button; more read "n đã chọn".
const NAMED_ON_BUTTON = 2;

/**
 * One facet of a manage page as a toolbar button beside the search (shadcn's data-table faceted
 * filter): the button names the facet and what is picked, its panel lists every value with the
 * rows it would leave.
 */
export function FacetFilter<T>({
  view,
  spec,
}: {
  view: TableView<T>;
  spec: TableView<T>['filters'][number];
}) {
  const { id, label, text } = spec;
  const [query, setQuery] = useState('');
  const picked = view.facet[id];
  const name = (value: string) => (text ? text(value) : value);
  const values = (view.options[id] ?? [])
    .map((option) => option.value)
    .filter((value) => value !== ALL_OPTION);
  const needle = query.trim().toLocaleLowerCase('vi');
  const shown = needle
    ? values.filter((value) => name(value).toLocaleLowerCase('vi').includes(needle))
    : values;
  const pickedValues = values.filter((value) => picked?.has(value));
  return (
    <Popover
      label={`Lọc theo ${label}`}
      triggerLabel={
        pickedValues.length
          ? `Lọc theo ${label}: ${pickedValues.map(name).join(', ')}`
          : `Lọc theo ${label}`
      }
      placement="bottom start"
      className="w-64 p-0"
      triggerClassName={cn(
        'inline-flex h-8 max-w-[280px] shrink-0 items-center gap-1.5 rounded-md border border-dashed border-border-strong bg-card px-2.5 text-[13px] text-foreground hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring',
        pickedValues.length > 0 && 'border-solid',
      )}
      trigger={
        <>
          <ListFilter className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
          <span className="shrink-0">{label}</span>
          {pickedValues.length > 0 && (
            <>
              <span className="mx-0.5 h-4 w-px shrink-0 bg-border" aria-hidden />
              {pickedValues.length > NAMED_ON_BUTTON ? (
                <span className="shrink-0 rounded-sm bg-muted px-1.5 text-[12px] tabular-nums">
                  {pickedValues.length} đã chọn
                </span>
              ) : (
                pickedValues.map((value) => (
                  <span
                    key={value}
                    className="min-w-0 truncate rounded-sm bg-muted px-1.5 text-[12px]"
                  >
                    {name(value)}
                  </span>
                ))
              )}
            </>
          )}
        </>
      }
    >
      {values.length > SEARCH_FROM && (
        <div className="border-b border-border p-2">
          <Input
            icon="search"
            placeholder={`Tìm ${label.toLocaleLowerCase('vi')}`}
            aria-label={`Tìm trong ${label}`}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
      )}
      <fieldset className="flex max-h-72 flex-col overflow-y-auto p-1">
        <legend className="sr-only">{label}</legend>
        {shown.length === 0 && (
          <p className="px-2 py-3 text-[13px] text-muted-foreground">Không có giá trị nào khớp.</p>
        )}
        {shown.map((value) => {
          const count = view.facetCounts[id]?.get(value) ?? 0;
          return (
            <div
              key={value}
              className={cn(
                'flex h-8 items-center gap-2 rounded-sm px-2 hover:bg-accent',
                count === 0 && !picked?.has(value) && 'opacity-60',
              )}
            >
              <Checkbox
                checked={picked?.has(value) ?? false}
                onChange={() => view.toggleFacet(id, value)}
              >
                <span className="min-w-0 truncate" title={name(value)}>
                  {name(value)}
                </span>
              </Checkbox>
              <span className="ml-auto shrink-0 text-[12px] tabular-nums text-muted-foreground">
                {count}
              </span>
            </div>
          );
        })}
      </fieldset>
      {pickedValues.length > 0 && (
        <div className="border-t border-border p-1">
          <button
            type="button"
            onClick={() => {
              for (const value of pickedValues) view.toggleFacet(id, value);
            }}
            className="h-8 w-full rounded-sm text-[13px] text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            Bỏ chọn
          </button>
        </div>
      )}
    </Popover>
  );
}
