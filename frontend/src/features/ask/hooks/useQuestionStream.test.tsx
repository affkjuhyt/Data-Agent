import { act, renderHook, waitFor } from '@testing-library/react';
import fc from 'fast-check';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { setDataSpace } from '../../../lib/v1/client';
import { editQuestionPlan, getQuestion, questionEvents } from '../../../lib/v1/questions';
import { createQuestionHandlers } from '../../../mocks/questions';
import { readVerification } from '../answerMessage';
import { useQuestionStream } from './useQuestionStream';

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createQuestionHandlers()));
afterEach(() => {
  server.resetHandlers();
  setDataSpace(null);
});
afterAll(() => server.close());

describe('useQuestionStream', () => {
  it('AC-01-01-01 records the question, follows its stream and keeps the server answer id', async () => {
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(result.current.messages[1].status).toBe('done'));
    const answer = result.current.messages[1];
    expect(answer.questionId).toBeTruthy();
    expect(answer.answerId).toBeTruthy();
    expect(answer.content).toContain('1,84%');
    expect(answer.progress).toBeUndefined();
    // the figures are drawn: a bar per region, the table, the label, and the SQL behind them
    expect(answer.chartSpecs?.[0]).toMatchObject({
      chart_type: 'bar',
      x_key: 'Vùng',
      y_keys: ['Tỷ lệ nợ xấu'],
    });
    expect(answer.chartSpecs?.[0].data).toHaveLength(3);
    expect(answer.evidence?.runs[0].columns).toEqual(['Vùng', 'Tỷ lệ nợ xấu']);
    expect(answer.trust?.label).toBe('Có quản trị');
    // The steps it went through, as the stream sent them, and the answer's blocks.
    expect(answer.steps?.map((step) => [step.action, step.status])).toEqual([
      ['understand', 'done'],
      ['query', 'done'],
    ]);
    expect(answer.steps?.[1].detail).toMatchObject({ row_count: 3 });
    expect(answer.durationMs).toBeGreaterThanOrEqual(0);
    expect(answer.questionText).toBe('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
  });

  it('AC-01-04-01 a follow-up shows the chips it inherited, and a why-question its proposal', async () => {
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(result.current.messages[1].reading).toBeDefined());
    const first = result.current.messages[1];
    expect(first.reading?.some((c) => c.inherited)).toBe(false);
    expect(first.newQuestion).toBe(false);
    expect(first.drill).toEqual({ axis: 'Vùng', cuts: [{ code: 'chi_nhanh', name: 'chi nhánh' }] });
    expect(first.proposal).toBeUndefined();

    await act(async () => {
      await result.current.send('Vì sao còn theo vùng thì tăng?');
    });
    await waitFor(() => expect(result.current.messages[3].reading).toBeDefined());
    const next = result.current.messages[3];
    expect(next.reading?.filter((c) => c.inherited).map((c) => c.label)).toEqual(['Chỉ số', 'Kỳ']);
    expect(next.newQuestion).toBe(false);
    expect(next.proposal?.params).toEqual({
      metric: 'NPL_RATIO',
      dimension: 'vung',
      period: '2026-09',
      base_period: '2026-08',
    });
  });

  it('edit an interpretation chip and re-run', async () => {
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(result.current.messages[1].plan).toBeDefined());
    const turn = result.current.messages[1];
    const period = turn.reading?.find((chip) => chip.label === 'Kỳ');
    expect(turn.plan?.version).toBe(1);

    // The api refuses a period it cannot read, and the turn stays as it was.
    await expect(result.current.editReading(turn.id, period!, 'quý ba')).rejects.toThrow(
      'Chip period không đọc được',
    );
    expect(result.current.messages[1].status).toBe('done');

    await act(async () => {
      await result.current.editReading(turn.id, period!, '2026-Q3');
    });
    // The stream also holds the first run's answer and done: they must not end this run.
    await waitFor(
      () => {
        const edited = result.current.messages[1];
        expect(edited.status).toBe('done');
        expect(edited.answerId).toBeTruthy();
        expect(edited.answerId).not.toBe(turn.answerId);
        expect(edited.reading?.find((chip) => chip.label === 'Kỳ')?.value).toBe('2026-Q3');
      },
      { timeout: 4000 },
    );
    expect(result.current.messages[1].plan?.version).toBe(2);
  });

  it('re-run of a reopened turn shows only the new answer, whatever earlier runs ended in, over a stream longer than one read', async () => {
    setDataSpace('ds-rr');
    const first = renderHook(() => useQuestionStream());
    await act(async () => {
      await first.result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(first.result.current.messages[1].plan).toBeDefined());
    const { questionId, plan, conversationId } = {
      ...first.result.current.messages[1],
      conversationId: first.result.current.conversationId!,
    };
    const withPeriod = (value: string) =>
      plan!.chips.map((chip) => (chip.kind === 'period' ? { ...chip, value } : chip));
    // Edits made elsewhere: a run that failed and one that was cancelled, neither with an answer,
    // then one that answered. The stream still holds all of them, and the first run's.
    await editQuestionPlan(questionId!, withPeriod('2020'), 1);
    await editQuestionPlan(questionId!, withPeriod('2019'), 2);
    await editQuestionPlan(questionId!, withPeriod('2026-Q3'), 3);
    // Past the 100 entries one read of the stream returns.
    for (let version = 4; version < 20; version++)
      await editQuestionPlan(questionId!, withPeriod(`2026-0${(version % 9) + 1}`), version);
    await questionEvents(questionId!);
    await questionEvents(questionId!);

    const reopened = renderHook(() => useQuestionStream());
    await act(async () => {
      await reopened.result.current.hydrate(conversationId);
    });
    await waitFor(() => expect(reopened.result.current.messages).toHaveLength(2));
    const turn = reopened.result.current.messages[1];
    expect(turn.plan?.version).toBe(20);
    const period = turn.reading?.find((chip) => chip.label === 'Kỳ');
    await act(async () => {
      await reopened.result.current.editReading(turn.id, period!, '2026-Q2');
    });
    await waitFor(
      () => {
        const edited = reopened.result.current.messages[1];
        expect(edited.status).toBe('done');
        expect(edited.answerId).toBeTruthy();
        expect(edited.answerId).not.toBe(turn.answerId);
        expect(edited.reading?.find((chip) => chip.label === 'Kỳ')?.value).toBe('2026-Q2');
      },
      { timeout: 4000 },
    );
    expect(reopened.result.current.messages[1].plan?.version).toBe(21);
    // The answer shown is the one the question now has, not one of its earlier runs.
    expect(reopened.result.current.messages[1].answerId).toBe(
      (await getQuestion(questionId!)).answer_id,
    );
  });

  it('sends each question as it is asked, keeps that on the question, and a retry asks it alike', async () => {
    setDataSpace('ds-rr');
    type Sent = { answer_depth: string; knowledge_mode: string; knowledge_at?: string };
    const sent: Sent[] = [];
    server.use(
      http.post('*/v1/questions', async ({ request }) => {
        sent.push((await request.clone().json()) as Sent);
      }),
    );
    const asOf = {
      answer_depth: 'careful',
      knowledge_mode: 'at',
      knowledge_at: '2026-12-01T10:00:00Z',
    } as const;
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Doanh thu tháng này');
      await result.current.send('Vì sao doanh thu giảm?', 'auto', undefined, asOf);
    });
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[0]).toMatchObject({ answer_depth: 'fast', knowledge_mode: 'latest' });
    expect(sent[0]).not.toHaveProperty('knowledge_at');
    expect(sent[1]).toMatchObject(asOf);
    expect(sent.some((body) => 'purpose' in body)).toBe(false);
    expect(result.current.messages[2].asked).toEqual(asOf);
    await act(async () => {
      await result.current.retry(result.current.messages[3].id);
    });
    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent[2]).toMatchObject(asOf);
  });

  describe('asking an agent', () => {
    const LATEST = { answer_depth: 'fast', knowledge_mode: 'latest' } as const;
    const posted = () => {
      const sent: { agent_id?: string }[] = [];
      server.use(
        http.post('*/v1/questions', async ({ request }) => {
          sent.push((await request.clone().json()) as { agent_id?: string });
        }),
      );
      return sent;
    };

    it('posts agent_id of the chosen agent', async () => {
      setDataSpace('ds-rr');
      const sent = posted();
      const { result } = renderHook(() => useQuestionStream());
      await act(async () => {
        await result.current.send('Doanh thu', 'auto', undefined, {
          ...LATEST,
          agent_id: 'agent-reconcile',
        });
      });
      expect(sent[0].agent_id).toBe('agent-reconcile');
    });

    it('posts no agent_id for Hệ thống chọn', async () => {
      setDataSpace('ds-rr');
      const sent = posted();
      const { result } = renderHook(() => useQuestionStream());
      await act(async () => {
        await result.current.send('Doanh thu', 'auto', undefined, { ...LATEST, agent_id: null });
      });
      expect(sent[0]).not.toHaveProperty('agent_id');
    });

    it('a 409 for the chosen agent calls onAgentRefused', async () => {
      setDataSpace('ds-rr');
      server.use(
        http.post('*/v1/questions', () =>
          HttpResponse.json(
            { type: 'x', title: 'invalid_state', status: 409, code: 'invalid_state', detail: 'x' },
            { status: 409, headers: { 'Content-Type': 'application/problem+json' } },
          ),
        ),
      );
      const onAgentRefused = vi.fn();
      const { result } = renderHook(() => useQuestionStream({ onAgentRefused }));
      await act(async () => {
        await result.current.send('Doanh thu', 'auto', undefined, {
          ...LATEST,
          agent_id: 'agent-reconcile',
        });
      });
      expect(onAgentRefused).toHaveBeenCalledWith('agent-reconcile');
    });

    it('a 404 for the chosen agent (another Data Space) calls onAgentRefused with it', async () => {
      setDataSpace('ds-rr');
      const onAgentRefused = vi.fn();
      const { result } = renderHook(() => useQuestionStream({ onAgentRefused }));
      await act(async () => {
        await result.current.send('Doanh thu', 'auto', undefined, {
          ...LATEST,
          agent_id: 'agent-of-another-space',
        });
      });
      expect(onAgentRefused).toHaveBeenCalledWith('agent-of-another-space');
    });

    it('Hỏi lại of a reopened turn asks the same agent', async () => {
      setDataSpace('ds-rr');
      const asked = { ...LATEST, agent_id: 'agent-reconcile' };
      const first = renderHook(() => useQuestionStream());
      await act(async () => {
        await first.result.current.send('Doanh thu', 'auto', undefined, asked);
      });
      await waitFor(() => expect(first.result.current.messages[1].status).toBe('done'));
      const sent = posted();
      const reopened = renderHook(() => useQuestionStream());
      await act(async () => {
        await reopened.result.current.hydrate(first.result.current.conversationId!);
      });
      await waitFor(() => expect(reopened.result.current.messages).toHaveLength(2));
      await act(async () => {
        await reopened.result.current.retry(reopened.result.current.messages[1].id);
      });
      await waitFor(() => expect(sent).toHaveLength(1));
      expect(sent[0].agent_id).toBe('agent-reconcile');
    });

    it("answeredBy comes from the question's agent", async () => {
      setDataSpace('ds-rr');
      const { result } = renderHook(() => useQuestionStream());
      await act(async () => {
        await result.current.send('Doanh thu', 'auto', undefined, {
          ...LATEST,
          agent_id: 'agent-reconcile',
        });
      });
      await waitFor(() =>
        expect(result.current.messages[1].answeredBy).toEqual({
          id: 'agent-reconcile',
          name: 'Agent Đối soát',
          configVersion: 5,
        }),
      );
    });
  });

  it('queues a follow-up while the current answer is streaming', async () => {
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());

    let first: Promise<void> | undefined;
    await act(async () => {
      first = result.current.send('Doanh thu tháng này');
      await result.current.send('Doanh thu tháng trước');
    });

    expect(result.current.queued).toEqual(['Doanh thu tháng trước']);
    await act(async () => {
      await first;
    });
    await waitFor(() => expect(result.current.queued).toEqual([]));
    await waitFor(() => expect(result.current.messages).toHaveLength(4));
    expect(result.current.messages[2].content).toContain('Doanh thu tháng trước');
  });

  it('asks for a Data Space when none is chosen (A1.2 data_space_required)', async () => {
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Doanh thu tháng này');
    });
    expect(result.current.messages[1].status).toBe('error');
    expect(result.current.messages[1].content).toBe(
      'Chọn một Data Space ở đầu thanh bên trước khi hỏi.',
    );
  });

  it('R1-13 hydrates a conversation URL into messages with answer ids', async () => {
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(result.current.conversationId).toBeTruthy());
    const conversationId = result.current.conversationId!;
    const answerId = result.current.messages[1].answerId;
    expect(answerId).toBeTruthy();

    const reopened = renderHook(() => useQuestionStream());
    await act(async () => {
      await reopened.result.current.hydrate(conversationId);
    });
    await waitFor(() => expect(reopened.result.current.messages).toHaveLength(2));
    expect(reopened.result.current.conversationId).toBe(conversationId);
    expect(reopened.result.current.messages[0].content).toContain('nợ xấu');
    expect(reopened.result.current.messages[1].answerId).toBe(answerId);
    // Who asked is known only on a reopened conversation: the page edits plans only for them.
    expect(result.current.askerId).toBeNull();
    expect(reopened.result.current.askerId).toBe('u');
  });

  it('once a turn ends, its steps are read back, with the model calls the stream does not send', async () => {
    let reads = 0;
    server.use(
      http.get('*/v1/questions/:id/steps', ({ params }) => {
        reads += 1;
        // The worker writes the trace just after `done`: the first read finds no run yet.
        if (reads === 1)
          return HttpResponse.json({
            question_id: String(params.id),
            run_id: null,
            status: null,
            duration_ms: null,
            tokens: 0,
            steps: [],
          });
        const at = '2026-11-02T10:00:00Z';
        return HttpResponse.json({
          question_id: String(params.id),
          run_id: 'run-1',
          status: 'succeeded',
          duration_ms: 1800,
          tokens: 296,
          steps: [
            {
              step_id: 's1',
              seq: 1,
              action: 'write_answer',
              title: 'Viết câu trả lời',
              target: '',
              chips: [],
              status: 'done',
              started_at: at,
              duration_ms: 900,
              detail: null,
              summary: null,
              parent: null,
            },
            {
              step_id: 's2',
              seq: 2,
              action: 'model_call',
              title: 'Gọi mô hình responder',
              target: '',
              chips: [],
              status: 'done',
              started_at: at,
              duration_ms: 760,
              detail: { model: 'responder' },
              summary: null,
              parent: 's1',
            },
          ],
        });
      }),
    );
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(result.current.messages[1].steps?.[0]?.children).toHaveLength(1), {
      timeout: 4000,
    });
    expect(result.current.messages[1].steps?.map((step) => step.action)).toEqual(['write_answer']);
  });

  it('reads the steps of an ended turn back when the conversation is reopened', async () => {
    setDataSpace('ds-rr');
    const first = renderHook(() => useQuestionStream());
    await act(async () => {
      await first.result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(first.result.current.conversationId).toBeTruthy());
    const reopened = renderHook(() => useQuestionStream());
    await act(async () => {
      await reopened.result.current.hydrate(first.result.current.conversationId!);
    });
    await waitFor(() => expect(reopened.result.current.messages).toHaveLength(2));
    const turn = reopened.result.current.messages[1];
    expect(turn.stepsRecorded).toBe(true);
    expect(turn.steps?.map((step) => step.action)).toEqual(['understand', 'query']);
    expect(turn.durationMs).toBe(2400);
  });

  it('a turn recorded before steps were kept says so', async () => {
    server.use(
      http.get('*/v1/questions/:id/steps', ({ params }) =>
        HttpResponse.json({
          question_id: String(params.id),
          run_id: null,
          status: null,
          duration_ms: null,
          tokens: 0,
          steps: [],
        }),
      ),
    );
    setDataSpace('ds-rr');
    const first = renderHook(() => useQuestionStream());
    await act(async () => {
      await first.result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(first.result.current.conversationId).toBeTruthy());
    const reopened = renderHook(() => useQuestionStream());
    await act(async () => {
      await reopened.result.current.hydrate(first.result.current.conversationId!);
    });
    await waitFor(() => expect(reopened.result.current.messages).toHaveLength(2));
    expect(reopened.result.current.messages[1].stepsRecorded).toBe(false);
  });

  it('follows a turn still running when the conversation is reopened, from its first event', async () => {
    const events = [
      'id: 1-0\nevent: activity\ndata: {"kind":"step","step_id":"s1","seq":1,"action":"understand","title":"Hiểu câu hỏi","target":"","chips":[],"status":"done","started_at":"2026-11-02T10:00:00Z","duration_ms":80,"detail":{"reading":[]},"parent":null}\n\n',
      'id: 2-0\nevent: done\ndata: {"status":"refused"}\n\n',
    ];
    let lastIds: (string | null)[] = [];
    server.use(
      http.get('*/v1/conversations/conv-run', () =>
        HttpResponse.json({
          id: 'conv-run',
          data_space_id: 'ds',
          user_id: 'u',
          channel: 'web',
          api_client_id: null,
          title: 'Q',
          workspace_id: null,
          last_question_at: null,
          created_at: '2026-11-02T10:00:00Z',
          updated_at: '2026-11-02T10:00:00Z',
          turns: [
            {
              question_id: 'q-run',
              seq: 1,
              text: 'Doanh thu?',
              status: 'running',
              answer_id: null,
              received_at: '2026-11-02T10:00:00Z',
              answered_at: null,
            },
          ],
        }),
      ),
      http.get('*/v1/questions/q-run/stream', ({ request }) => {
        lastIds = [...lastIds, request.headers.get('Last-Event-ID')];
        return new HttpResponse(events.join(''), {
          headers: { 'Content-Type': 'text/event-stream' },
        });
      }),
    );
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.hydrate('conv-run');
    });
    await waitFor(() => expect(result.current.messages[1].status).toBe('done'));
    expect(lastIds[0]).toBeNull();
    expect(result.current.messages[1].steps?.map((step) => step.action)).toEqual(['understand']);
  });

  it('stops following every running turn of a reopened conversation when a new one starts', async () => {
    const polls: Record<string, number> = { 'q-a': 0, 'q-b': 0 };
    const turn = (id: string, seq: number) => ({
      question_id: id,
      seq,
      text: id,
      status: 'running',
      answer_id: null,
      received_at: '2026-11-02T10:00:00Z',
      answered_at: null,
    });
    server.use(
      http.get('*/v1/conversations/conv-two', () =>
        HttpResponse.json({
          id: 'conv-two',
          data_space_id: 'ds',
          user_id: 'u',
          channel: 'web',
          api_client_id: null,
          title: 'Q',
          workspace_id: null,
          last_question_at: null,
          created_at: '2026-11-02T10:00:00Z',
          updated_at: '2026-11-02T10:00:00Z',
          turns: [turn('q-a', 1), turn('q-b', 2)],
        }),
      ),
      http.get('*/v1/questions/:id/stream', ({ params }) => {
        polls[String(params.id)] = (polls[String(params.id)] ?? 0) + 1;
        return new HttpResponse('', { headers: { 'Content-Type': 'text/event-stream' } });
      }),
    );
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.hydrate('conv-two');
    });
    await waitFor(() => expect(polls['q-a'] > 0 && polls['q-b'] > 0).toBe(true));
    act(() => result.current.resetConversation());
    const after = { ...polls };
    await new Promise((resolve) => setTimeout(resolve, 1200));
    expect(polls).toEqual(after);
  });

  it('a running turn of a reopened conversation whose stream fails is shown failed, not running forever', async () => {
    server.use(
      http.get('*/v1/conversations/conv-broken', () =>
        HttpResponse.json({
          id: 'conv-broken',
          data_space_id: 'ds',
          user_id: 'u',
          channel: 'web',
          api_client_id: null,
          title: 'Q',
          workspace_id: null,
          last_question_at: null,
          created_at: '2026-11-02T10:00:00Z',
          updated_at: '2026-11-02T10:00:00Z',
          turns: [
            {
              question_id: 'q-broken',
              seq: 1,
              text: 'Doanh thu?',
              status: 'running',
              answer_id: null,
              received_at: '2026-11-02T10:00:00Z',
              answered_at: null,
            },
          ],
        }),
      ),
      http.get('*/v1/questions/q-broken/stream', () =>
        HttpResponse.json(
          {
            type: 'about:blank',
            title: 'Forbidden',
            status: 403,
            detail: 'Bạn không còn quyền đọc câu hỏi này.',
          },
          { status: 403 },
        ),
      ),
    );
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.hydrate('conv-broken');
    });
    await waitFor(() => expect(result.current.messages[1].status).toBe('error'));
    expect(result.current.messages[1].content).toBeTruthy();
  });

  it('Dừng on a running turn of a reopened conversation stops it, not leaves it spinning', async () => {
    server.use(
      http.get('*/v1/conversations/conv-open', () =>
        HttpResponse.json({
          id: 'conv-open',
          data_space_id: 'ds',
          user_id: 'u',
          channel: 'web',
          api_client_id: null,
          title: 'Q',
          workspace_id: null,
          last_question_at: null,
          created_at: '2026-11-02T10:00:00Z',
          updated_at: '2026-11-02T10:00:00Z',
          turns: [
            {
              question_id: 'q-open',
              seq: 1,
              text: 'Doanh thu?',
              status: 'running',
              answer_id: null,
              received_at: '2026-11-02T10:00:00Z',
              answered_at: null,
            },
          ],
        }),
      ),
      // A read that has not answered yet: the turn is still running on the server.
      http.get('*/v1/questions/q-open/stream', () => new Promise<never>(() => {})),
    );
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.hydrate('conv-open');
    });
    expect(result.current.messages[1].status).toBe('streaming');
    act(() => result.current.stop());
    await waitFor(() => expect(result.current.messages[1].status).toBe('error'));
    expect(result.current.messages[1].content).toMatch(/Đã dừng theo dõi/);
  });

  it('asks the same question again as a new turn', async () => {
    setDataSpace('ds-rr');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
    });
    await waitFor(() => expect(result.current.messages[1].status).toBe('done'));
    await act(async () => {
      await result.current.retry(result.current.messages[1].id);
    });
    await waitFor(() => expect(result.current.messages).toHaveLength(4));
    expect(result.current.messages[2].content).toBe('Tỷ lệ nợ xấu tháng 9/2026 theo vùng');
  });

  it('shows the question back of a clarifying turn, with a box to answer it', async () => {
    const asked =
      'Data Space không có chỉ số nào khớp đúng câu hỏi. Bạn muốn hỏi: 1. Doanh thu Internet?';
    server.use(
      http.get(
        '*/v1/questions/:id/stream',
        () =>
          new HttpResponse(
            [
              'id: 4\nevent: clarification\ndata: {"answer_id": "answer-ask-back"}\n\n',
              'id: 7\nevent: done\ndata: {"status": "clarifying", "answer_id": "answer-ask-back"}\n\n',
            ].join(''),
            { headers: { 'Content-Type': 'text/event-stream' } },
          ),
      ),
      http.get('*/v1/answers/answer-ask-back', () =>
        HttpResponse.json({ id: 'answer-ask-back', kind: 'clarification', text: asked }),
      ),
    );
    setDataSpace('ds-aw');
    const { result } = renderHook(() => useQuestionStream());
    await act(async () => {
      await result.current.send('Doanh thu Internet năm 2013 là bao nhiêu?');
    });
    await waitFor(() => expect(result.current.messages[1].status).toBe('done'));
    const back = result.current.messages[1];
    // E4: the question back and its choices are the card's, not text above an empty box.
    expect(back.answerId).toBe('answer-ask-back');
    expect(back.clarification).toEqual({
      kind: 'followup',
      questions: [{ text: asked, options: [] }],
    });
  });
});

describe('readVerification', () => {
  it('R0-8 reads the checks the worker wrote with the answer', () => {
    const verification = readVerification({
      numbers_total: 2,
      verification: {
        verdict: 'FAIL',
        iteration: 1,
        checks: [
          { name: 'Số trong câu có nguồn', passed: true, detail: '2/2 số' },
          { name: 'Khớp số đã nộp', passed: false, detail: 'Số hiện tại khác số đã nộp của kỳ' },
        ],
      },
    });
    expect(verification?.verdict).toBe('FAIL');
    expect(verification?.checks.map((c) => c.passed)).toEqual([true, false]);
  });

  it('draws no verdict from anything else', () => {
    expect(readVerification({ numbers_total: 2 })).toBeUndefined();
    expect(readVerification({ verification: { verdict: 'MAYBE', checks: [] } })).toBeUndefined();
    expect(readVerification(null)).toBeUndefined();
  });
});

describe('useQuestionStream across a change of conversation', () => {
  type Op = 'ask' | 'resolve' | 'switch' | 'reset';
  const conversation = (id: string) => ({
    id,
    data_space_id: 'ds',
    user_id: 'u',
    channel: 'web',
    api_client_id: null,
    title: 'Q',
    workspace_id: null,
    last_question_at: null,
    created_at: '2026-11-02T10:00:00Z',
    updated_at: '2026-11-02T10:00:00Z',
    turns: [],
  });
  const settle = () =>
    act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 40));
    });

  // Every interleaving of asking, the server accepting a question, opening another conversation and
  // "Cuộc trò chuyện mới": a question goes to the conversation it was asked in, and the screen ends
  // bound to the conversation last opened, showing only the questions asked there.
  it('a question asked in one conversation never lands in the one opened after it', async () => {
    const op = fc.oneof(
      { arbitrary: fc.constant<Op>('ask'), weight: 3 },
      { arbitrary: fc.constant<Op>('resolve'), weight: 2 },
      { arbitrary: fc.constant<Op>('switch'), weight: 2 },
      { arbitrary: fc.constant<Op>('reset'), weight: 1 },
    );
    await fc.assert(
      fc.asyncProperty(fc.array(op, { minLength: 1, maxLength: 8 }), async (ops) => {
        let epoch = 0;
        let opened = 0;
        let created = 0;
        // The conversation each epoch starts on: null after a reset, the one opened after a switch.
        const target: (string | null)[] = [null];
        const asked = new Map<string, number>();
        const posts: {
          text: string;
          conversationId: string | null;
          epoch: number;
          answered?: string;
        }[] = [];
        const pending: (() => void)[] = [];
        server.use(
          http.post('*/v1/questions', async ({ request }) => {
            const body = (await request.json()) as { text: string; conversation_id: string | null };
            const post: (typeof posts)[number] = {
              text: body.text,
              conversationId: body.conversation_id ?? null,
              epoch,
            };
            posts.push(post);
            await new Promise<void>((resolve) => pending.push(resolve));
            post.answered = body.conversation_id ?? `conv-new-${++created}`;
            const id = `q-${body.text}`;
            return HttpResponse.json(
              {
                id,
                question_id: id,
                conversation_id: post.answered,
                status: 'received',
                poll_after_ms: 250,
                stream_url: `/v1/questions/${id}/stream`,
              },
              { status: 202 },
            );
          }),
          http.get(
            '*/v1/questions/:id/stream',
            () =>
              new HttpResponse('id: 1\nevent: done\ndata: {"status":"answered"}\n\n', {
                headers: { 'Content-Type': 'text/event-stream' },
              }),
          ),
          http.get('*/v1/questions/:id/steps', ({ params }) =>
            HttpResponse.json({
              question_id: String(params.id),
              run_id: null,
              status: null,
              duration_ms: null,
              tokens: 0,
              steps: [],
            }),
          ),
          http.get('*/v1/conversations/:id', ({ params }) =>
            HttpResponse.json(conversation(String(params.id))),
          ),
        );
        setDataSpace('ds-rr');
        const { result, unmount } = renderHook(() => useQuestionStream());
        try {
          for (const step of ops) {
            if (step === 'ask') {
              const text = `t${asked.size}`;
              asked.set(text, epoch);
              act(() => void result.current.send(text));
            } else if (step === 'resolve') {
              pending.shift()?.();
            } else if (step === 'switch') {
              const id = `conv-open-${++opened}`;
              epoch += 1;
              target.push(id);
              await act(async () => {
                await result.current.hydrate(id);
              });
            } else {
              epoch += 1;
              target.push(null);
              act(() => result.current.resetConversation());
            }
            await settle();
          }
          for (let i = 0; i < 20 && pending.length > 0; i++) {
            while (pending.length > 0) pending.shift()?.();
            await settle();
          }
          await settle();

          for (const post of posts) {
            expect(post.epoch, `${post.text} posted after the screen changed conversation`).toBe(
              asked.get(post.text),
            );
            const first = posts.find((p) => p.epoch === post.epoch);
            expect([target[post.epoch], first?.answered]).toContain(post.conversationId);
          }
          const last = [...asked].filter(([, e]) => e === epoch).map(([text]) => text);
          expect(
            result.current.messages.filter((m) => m.role === 'user').map((m) => m.content),
          ).toEqual(last);
          const firstOfLast = posts.find((p) => p.epoch === epoch);
          expect(result.current.conversationId).toBe(
            target[epoch] ?? firstOfLast?.answered ?? null,
          );
          expect(result.current.queued).toEqual([]);
          expect(result.current.sending).toBe(false);
        } finally {
          unmount();
        }
      }),
      {
        numRuns: 40,
        // The two reports: a question queued in A is sent once B is open; an accepted question
        // binds the screen back to A after "Cuộc trò chuyện mới".
        examples: [
          [['ask', 'ask', 'switch', 'resolve']],
          [['ask', 'reset', 'resolve']],
          [['ask', 'switch', 'resolve', 'ask', 'resolve']],
        ],
      },
    );
  }, 60_000);
});
