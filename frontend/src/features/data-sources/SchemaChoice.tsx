import { Checkbox } from '../../design-system/Checkbox';
import { formatNumber } from '../../lib/formatVN';
import type { ConnectionRow } from '../../lib/v1/connections';

type Schema = { name: string; tables: number };

/** The names a table of the schema can be enabled under (the api's ActivateTable). */
const usable = (schema: Schema) => /^[A-Za-z_][A-Za-z0-9_]*$/.test(schema.name);

/** The earlier choice where it still stands, else the engine's default schema, else the first;
 *  null when the last test did not list schemas, and the engine's default is read. */
export function schemasToRead(
  connection: ConnectionRow | null,
  earlier: string[] | null,
): string[] | null {
  const names = connection?.last_test?.schemas?.filter(usable).map((s) => s.name);
  if (!names) return null;
  const kept = (earlier ?? []).filter((name) => names.includes(name));
  if (kept.length > 0) return kept;
  const usual = names.find((name) => name === 'public' || name === 'dbo');
  return usual ? [usual] : names.slice(0, 1);
}

/** Step 3, once the connection passed: which schemas the source reads. */
export function SchemaChoice({
  found,
  chosen,
  onChange,
}: {
  found: Schema[] | undefined;
  chosen: string[];
  onChange: (schemas: string[]) => void;
}) {
  return (
    <section className="flex flex-col gap-da-md px-da-3xl py-da-xl">
      <h2 className="text-foreground da-heading-3">Schema sẽ đọc</h2>
      {found ? (
        <>
          <p className="text-muted-foreground da-caption">
            Các schema tài khoản đọc được. Bước sau chỉ hiện bảng của schema đã chọn.
          </p>
          <fieldset
            aria-label="Schema sẽ đọc"
            className="flex max-h-[280px] flex-col gap-da-sm overflow-y-auto"
          >
            {found.map((schema) => (
              <Checkbox
                key={schema.name}
                checked={chosen.includes(schema.name)}
                disabled={!usable(schema)}
                onChange={(on) =>
                  onChange(
                    on ? [...chosen, schema.name] : chosen.filter((name) => name !== schema.name),
                  )
                }
              >
                <span className="da-mono">{schema.name}</span>
                <span className="text-muted-foreground da-caption">
                  {usable(schema)
                    ? `${formatNumber(schema.tables)} bảng`
                    : 'Chưa dùng được: tên có ký tự ngoài chữ không dấu, số và gạch dưới'}
                </span>
              </Checkbox>
            ))}
          </fieldset>
        </>
      ) : (
        <p className="text-muted-foreground da-body-small">
          Lần kiểm tra gần nhất chưa liệt kê schema, nên nguồn đọc schema mặc định (public hoặc
          dbo).
        </p>
      )}
    </section>
  );
}
