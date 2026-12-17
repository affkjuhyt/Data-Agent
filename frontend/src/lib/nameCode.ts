/** "Hợp đồng tín dụng" → "hop_dong_tin_dung": the code the api keys a new row by, said from its name. */
export function nameCode(
  name: string,
  fallback: string,
  { separator = '_', upper = false }: { separator?: '_' | '-'; upper?: boolean } = {},
): string {
  const folded = name.normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[đĐ]/g, 'd');
  const cased = upper ? folded.toUpperCase() : folded.toLowerCase();
  return (
    cased
      .replace(upper ? /[^A-Z0-9]+/g : /[^a-z0-9]+/g, separator)
      .replace(new RegExp(`^${separator}+|${separator}+$`, 'g'), '')
      .slice(0, 60) || fallback
  );
}
