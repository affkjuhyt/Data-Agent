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

/**
 * Saves a file the page built. The link is put in the document and its URL freed after the click
 * has been handled: freed at once, on a detached link, Firefox and Safari may cancel the download.
 * false where Blob URLs do not exist (tests).
 */
export function downloadBlob(fileName: string, blob: Blob): boolean {
  if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') return false;
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
  return true;
}

/** CSV text as a file: the BOM makes Excel read the Vietnamese text as UTF-8. */
export const csvBlob = (text: string) =>
  new Blob(['\ufeff', text], { type: 'text/csv;charset=utf-8' });

/** Rows as CSV text: every field quoted, CRLF line ends. */
export const csvText = (rows: unknown[][]) =>
  rows.map((row) => row.map(csvCell).join(',')).join('\r\n');

/** Downloads the rows as a CSV file. */
export function downloadCsv(fileName: string, rows: unknown[][]): boolean {
  return downloadBlob(fileName, csvBlob(csvText(rows)));
}
