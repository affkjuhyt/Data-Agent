import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const sql = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), '../../../../backend/alembic/sql/dataagent.sql'),
  'utf8',
);

function table(name: string, next: string): string {
  const start = sql.indexOf(`CREATE TABLE ${name} (`);
  const end = sql.indexOf(`CREATE TABLE ${next} (`);
  return sql.slice(start, end);
}

describe('org grant checks', () => {
  it('AC-11-01-05 refuses an emergency user_role that has no valid_until or approved_by', () => {
    const userRole = table('org.user_role', 'org.data_space');
    expect(userRole).toContain(
      "CHECK (source <> 'emergency' OR (valid_until IS NOT NULL AND approved_by IS NOT NULL))",
    );
  });
});
