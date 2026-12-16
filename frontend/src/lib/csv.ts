/*
 * One CSV field, quoted. Text that starts with = + - @ tab or CR is run as a formula when the
 * file is opened in Excel or Sheets (CSV injection), and exported cells come from the server or
 * the model, so such text gets a leading apostrophe. Numbers stay numbers: a negative value is
 * data, not a formula.
 */
const FORMULA_START = /^[=+\-@\t\r]/;

export function csvCell(value: unknown): string {
  if (value === null || value === undefined) return '""';
  if (typeof value === 'number' || typeof value === 'bigint') return `"${String(value)}"`;
  let text: string;
  if (typeof value === 'object') {
    try {
      text = JSON.stringify(value);
    } catch {
      text = String(value);
    }
  } else {
    text = String(value);
  }
  const safe = FORMULA_START.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

/** Downloads the rows as a CSV file; the BOM makes Excel read the Vietnamese text as UTF-8. */
export function downloadCsv(fileName: string, rows: unknown[][]): void {
  const text = rows.map((row) => row.map(csvCell).join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob([`﻿${text}`], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = fileName;
  link.click();
  URL.revokeObjectURL(url);
}
