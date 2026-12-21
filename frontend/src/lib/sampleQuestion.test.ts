import { describe, expect, it } from 'vitest';

import {
  agentSuggestions,
  documentStarterQuestions,
  sampleQuestion,
  starterQuestions,
} from './sampleQuestion';
import type { AgentDetail } from './v1/agentBuilder';
import type { ExploreModel } from './v1/explore';

const model = {
  metrics: [
    {
      id: 'm1',
      label: 'Doanh thu Internet',
      code: 'DT',
      certified: true,
      allowed_dimension_ids: ['d1'],
    },
  ],
  dimensions: [{ id: 'd1', code: 'khu_vuc', label: 'Khu vực' }],
} as unknown as ExploreModel;

describe('sampleQuestion', () => {
  it("is built from the Data Space's own metric and the cut it allows", () => {
    // No period relative to today: the data may stop years before it.
    expect(sampleQuestion(model)).toBe('doanh thu Internet theo khu vực');
    expect(sampleQuestion(model, 'compare_quarter')).toBe('so sánh doanh thu Internet theo quý');
  });

  it('names no metric before the model is loaded', () => {
    expect(sampleQuestion(undefined)).toBe('một chỉ số theo tháng');
  });
});

describe('starterQuestions', () => {
  it('starts from the certified metrics only, in shapes the rule pass reads', () => {
    const two = {
      ...model,
      metrics: [
        { id: 'm0', label: 'Sự cố', code: 'SU_CO', certified: true, allowed_dimension_ids: [] },
        ...model.metrics,
        {
          id: 'm2',
          label: 'Số đơn',
          code: 'SO_DON',
          certified: true,
          allowed_dimension_ids: ['d1'],
        },
        { id: 'm3', label: 'Nháp', code: 'DRAFT', certified: false, allowed_dimension_ids: [] },
      ],
    } as unknown as ExploreModel;
    // The metrics cut by the most dimensions first, without "năm nay".
    expect(starterQuestions(two)).toEqual([
      'Doanh thu Internet theo khu vực',
      'Số đơn theo tháng',
      'Sự cố theo quý',
    ]);
    expect(starterQuestions(undefined)).toEqual([]);
  });
});

describe('documentStarterQuestions', () => {
  it('names the documents it asks about, each once', () => {
    expect(
      documentStarterQuestions([
        'Dealer Return and Warranty Policy',
        'Dealer Return and Warranty Policy',
        '',
      ]),
    ).toEqual(['Tóm tắt các điểm chính của tài liệu “Dealer Return and Warranty Policy”']);
    expect(documentStarterQuestions([])).toEqual([]);
  });
});

describe('starter cuts', () => {
  it('never cuts by time as if it were a list of members', () => {
    const timed = {
      metrics: [
        {
          id: 'm1',
          label: 'Doanh thu',
          code: 'DT',
          certified: true,
          allowed_dimension_ids: ['t', 'd1'],
        },
      ],
      dimensions: [
        { id: 't', code: 'nam_tai_chinh', label: 'Năm tài chính', is_time: false },
        { id: 'd1', code: 'vung', label: 'Vùng bán hàng', is_time: false },
      ],
    } as unknown as ExploreModel;
    expect(starterQuestions(timed)).toEqual(['Doanh thu theo vùng bán hàng']);
  });
});

const metric = (id: string, label: string) => ({
  id,
  code: id.toUpperCase(),
  label,
  certified: true,
  version: 1,
  unit: 'currency' as const,
  increase_is_bad: false,
  allowed_dimension_ids: [],
});
const suggestionModel = {
  metrics: [metric('rev', 'Doanh thu'), metric('cost', 'Chi phí'), metric('qty', 'Số lượng')],
  dimensions: [],
} as unknown as ExploreModel;

const agent = (suggested: string[], scopeMetrics?: string[], tools: string[] = []): AgentDetail =>
  ({
    suggested_questions: suggested,
    config: {
      data_scope: scopeMetrics ? { metrics: scopeMetrics } : {},
      tools: tools.map((tool) => ({ tool })),
    },
  }) as unknown as AgentDetail;

const titles = ['Chính sách đổi trả'];

describe('agentSuggestions', () => {
  it('owner questions win over the scope', () => {
    const out = agentSuggestions({
      agent: agent(['Nợ xấu theo vùng?'], ['REV']),
      model: suggestionModel,
      documentTitles: titles,
    });
    expect(out).toEqual({
      source: 'owner',
      label: 'Gợi ý cho agent này',
      questions: ['Nợ xấu theo vùng?'],
    });
  });

  it('scope metrics when the owner wrote none', () => {
    const out = agentSuggestions({
      agent: agent([], ['REV', 'cost']),
      model: suggestionModel,
      documentTitles: [],
    });
    expect(out.source).toBe('scope');
    expect(out.label).toBe('Gợi ý tự động từ phạm vi của agent');
    expect(out.questions.join(' ')).toContain('Doanh thu');
    expect(out.questions.join(' ')).toContain('Chi phí');
    expect(out.questions.join(' ')).not.toContain('Số lượng');
  });

  it('whole space metrics when the scope names none', () => {
    const out = agentSuggestions({ agent: agent([]), model: suggestionModel, documentTitles: [] });
    expect(out.questions.join(' ')).toContain('Số lượng');
  });

  it('documents only with doc.search', () => {
    const without = agentSuggestions({
      agent: agent([], undefined, ['sql.run']),
      model: suggestionModel,
      documentTitles: titles,
    });
    expect(without.questions.join(' ')).not.toContain('Chính sách đổi trả');
    const withSearch = agentSuggestions({
      agent: agent([], undefined, ['doc.search']),
      model: suggestionModel,
      documentTitles: titles,
    });
    expect(withSearch.questions.join(' ')).toContain('Chính sách đổi trả');
  });

  it('space starters without an agent', () => {
    const out = agentSuggestions({ agent: null, model: suggestionModel, documentTitles: titles });
    expect(out.source).toBe('space');
    expect(out.label).toBeNull();
    expect(out.questions).toHaveLength(4);
  });
});
