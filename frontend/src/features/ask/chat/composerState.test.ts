import { describe, expect, it } from 'vitest';
import {
  askedLabels,
  askOptions,
  composerChips,
  composerReducer,
  composeText,
  EMPTY_COMPOSER,
  LAYOUT_OPTIONS,
  pinOptions,
  type ComposerAction,
  type ComposerState,
} from './composerState';

const run = (...actions: ComposerAction[]): ComposerState =>
  actions.reduce(composerReducer, EMPTY_COMPOSER);

const AT = '2026-12-01T10:00:00.000Z';
const metric = { kind: 'metric', label: 'Doanh thu Internet' } as const;

describe('composerState', () => {
  it('each action gives its state', () => {
    expect(run({ type: 'depth', depth: 'careful' }).depth).toBe('careful');
    expect(run({ type: 'layout', layout: 'chart' }).layout).toBe('chart');
    expect(run({ type: 'pin', pin: metric }, { type: 'pin', pin: metric }).pins).toEqual([metric]);
    expect(run({ type: 'pin', pin: metric }, { type: 'unpin', label: metric.label }).pins).toEqual(
      [],
    );
    expect(askOptions(run({ type: 'agent', agentId: 'agent-1' }), 'x').agent_id).toBe('agent-1');
    expect(askOptions(run({ type: 'agent', agentId: null }), 'x')).not.toHaveProperty('agent_id');
    expect(run({ type: 'reading', reading: { mode: 'at', at: AT } }).reading).toEqual({
      mode: 'at',
      at: AT,
    });
  });

  it('reads the state into the request: depth, the reading and its moment', () => {
    expect(askOptions(EMPTY_COMPOSER, 'Doanh thu')).toEqual({
      answer_depth: 'fast',
      knowledge_mode: 'latest',
    });
    const state = run(
      { type: 'depth', depth: 'careful' },
      { type: 'reading', reading: { mode: 'at', at: AT } },
    );
    expect(askOptions(state, 'Doanh thu')).toEqual({
      answer_depth: 'careful',
      knowledge_mode: 'at',
      knowledge_at: AT,
    });
    expect(
      askOptions(run({ type: 'reading', reading: { mode: 'period_close' } }), 'x'),
    ).toMatchObject({ knowledge_mode: 'period_close' });
  });

  it('a report is always careful', () => {
    expect(askOptions(EMPTY_COMPOSER, '/report doanh thu quý').answer_depth).toBe('careful');
    const state = run({ type: 'layout', layout: 'report' });
    expect(askOptions(state, composeText(state, 'doanh thu')).answer_depth).toBe('careful');
  });

  it('puts the answer form, then the pinned names, then the typed words in the text', () => {
    const state = run({ type: 'layout', layout: 'chart' }, { type: 'pin', pin: metric });
    expect(composeText(state, ' năm 2013 ')).toBe('/chart Doanh thu Internet năm 2013');
    // A question that already names the pin (an agent-written follow-up) does not repeat it.
    expect(composeText(state, 'Doanh thu Internet năm 2013 theo quý')).toBe(
      '/chart Doanh thu Internet năm 2013 theo quý',
    );
    expect(composeText(run({ type: 'pin', pin: metric }), '/sql năm 2013')).toBe(
      '/sql Doanh thu Internet năm 2013',
    );
  });

  it('the answer form is for one question, the other chips stay', () => {
    const state = run(
      { type: 'depth', depth: 'careful' },
      { type: 'layout', layout: 'report' },
      { type: 'pin', pin: metric },
      { type: 'reading', reading: { mode: 'period_close' } },
    );
    expect(composerChips(state).map((c) => c.label)).toEqual([
      'Kỹ',
      'Báo cáo',
      'Doanh thu Internet',
      'Số đã chốt',
    ]);
    const after = composerReducer(state, { type: 'sent' });
    expect(composerChips(after).map((c) => c.label)).toEqual([
      'Kỹ',
      'Doanh thu Internet',
      'Số đã chốt',
    ]);
  });

  it('removing the "Như tại" chip makes the next question latest', () => {
    const state = run({ type: 'reading', reading: { mode: 'at', at: AT } });
    const chip = composerChips(state).find((c) => c.id === 'reading')!;
    expect(chip.label).toBe('Như tại 01/12/2026 17:00');
    expect(chip.hint).toBe('chỉ đọc dữ liệu đã ghi nhận trước mốc này');
    const after = composerReducer(state, chip.remove);
    expect(askOptions(after, 'x')).toEqual({ answer_depth: 'fast', knowledge_mode: 'latest' });
    expect(composerChips(after)).toEqual([]);
  });

  it('names a question as it was asked; the default has no label', () => {
    expect(askedLabels({ answer_depth: 'fast', knowledge_mode: 'latest' })).toEqual([]);
    expect(
      askedLabels({ answer_depth: 'careful', knowledge_mode: 'at', knowledge_at: AT }),
    ).toEqual(['Kỹ', 'Như tại 01/12/2026 17:00']);
    expect(askedLabels(undefined)).toEqual([]);
  });

  it('offers the five answer forms and the unpinned metrics and dimensions', () => {
    expect(LAYOUT_OPTIONS.map((o) => o.label)).toEqual([
      'Biểu đồ',
      'SQL',
      'Dữ liệu',
      'Báo cáo',
      'Dự báo',
    ]);
    const model = {
      metrics: [{ label: 'Doanh thu Internet' }, { label: 'Số đơn' }],
      dimensions: [{ label: 'Năm' }],
    } as never;
    expect(pinOptions(model, 'DOANH', []).map((o) => o.label)).toEqual(['Doanh thu Internet']);
    expect(pinOptions(model, '', [metric]).map((o) => o.id)).toEqual([
      'metric:Số đơn',
      'dimension:Năm',
    ]);
  });
});
