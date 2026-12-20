/*
 * How an interpretation chip is edited (PATCH /v1/questions/{id}/plan): the api takes plain
 * values (qa/routes.py _CHIP_CHOICES, _ISO_PERIOD), the person sees them as the chip reads.
 */
type ChipEditor =
  | { type: 'choice'; options: { value: string; label: string }[] }
  | { type: 'text'; label: string; hint: string };

const CHOICES: Record<string, { value: string; label: string }[]> = {
  compare: [
    { value: 'previous_period', label: 'So với kỳ trước' },
    { value: 'same_period_last_year', label: 'So với cùng kỳ năm trước' },
  ],
  analysis: [
    { value: 'share_of_total', label: 'Tỷ trọng trên tổng' },
    { value: 'running_total', label: 'Luỹ kế' },
  ],
};

const MONTH_RANGE = /^(\d{4})-(\d{2})-01\/(\d{4})-(\d{2})-01$/;

/** A period as a person writes it: 09/2026, Q3/2026, 2026 or 30/09/2026; null when it has no such form. */
export function periodText(iso: string): string | null {
  const range = MONTH_RANGE.exec(iso);
  if (range) {
    const [, year, month, endYear, endMonth] = range;
    const next = Number(month) === 12 ? [Number(year) + 1, 1] : [Number(year), Number(month) + 1];
    return Number(endYear) === next[0] && Number(endMonth) === next[1] ? `${month}/${year}` : null;
  }
  let match = /^(\d{4})-(\d{2})$/.exec(iso);
  if (match) return `${match[2]}/${match[1]}`;
  match = /^(\d{4})-[Qq]([1-4])$/.exec(iso);
  if (match) return `Q${match[2]}/${match[1]}`;
  if (/^\d{4}$/.test(iso)) return iso;
  match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : null;
}

/** The api's period for what the person wrote; throws the sentence to show when it cannot be read. */
export function periodFromText(text: string): string {
  const value = text.trim();
  let match = /^(\d{1,2})\/(\d{4})$/.exec(value);
  if (match && Number(match[1]) >= 1 && Number(match[1]) <= 12)
    return `${match[2]}-${match[1].padStart(2, '0')}`;
  match = /^[Qq]([1-4])\/(\d{4})$/.exec(value);
  if (match) return `${match[2]}-Q${match[1]}`;
  if (/^\d{4}$/.test(value)) return value;
  match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(value);
  if (match) {
    const [day, month, year] = [Number(match[1]), Number(match[2]), Number(match[3])];
    const date = new Date(Date.UTC(year, month - 1, day));
    if (date.getUTCMonth() === month - 1 && date.getUTCDate() === day)
      return `${match[3]}-${match[2].padStart(2, '0')}-${match[1].padStart(2, '0')}`;
  }
  throw new Error('Kỳ viết 09/2026, Q3/2026, 2026 hoặc 30/09/2026.');
}

/** What can edit this chip, or null when the person cannot (a metric, a dimension, a range). */
export function chipEditor(chip: Record<string, unknown> | undefined): ChipEditor | null {
  const kind = String(chip?.kind);
  const value = chip?.value;
  if (typeof value !== 'string' || !value) return null;
  if (CHOICES[kind]) return { type: 'choice', options: CHOICES[kind] };
  if (kind === 'period' && periodText(value))
    return { type: 'text', label: 'Kỳ', hint: '09/2026, Q3/2026, 2026 hoặc 30/09/2026' };
  if (kind === 'filter' && value.includes('=') && value.split('=')[1])
    return { type: 'text', label: 'Giá trị', hint: 'Mã giá trị của chiều' };
  return null;
}

/** The text the editor starts with. */
export function chipDraft(chip: Record<string, unknown>): string {
  const value = String(chip.value);
  if (chip.kind === 'period') return periodText(value) ?? value;
  if (chip.kind === 'filter') return value.split('=').slice(1).join('=');
  return value;
}

/** The chip value the api takes for what the person chose or wrote. */
export function chipValue(chip: Record<string, unknown>, draft: string): string {
  if (chip.kind === 'period') return periodFromText(draft);
  if (chip.kind === 'filter') return `${String(chip.value).split('=')[0]}=${draft.trim()}`;
  return draft;
}
