/**
 * Conversation state for the Ask screen over the v1 API (UC-01-01, A1.6): a question is recorded
 * (POST /v1/questions, 202), worker-agent answers it, and the screen follows its stream — each
 * step as an `activity` event of kind "step" (steps.ts), then answer / clarification / error →
 * done. The server sends the state it has recorded and closes, so the hook polls the stream with
 * Last-Event-ID until `done`. A reopened conversation reads each ended turn's steps back
 * (GET /v1/questions/{id}/steps) and follows a turn still running from its first event.
 *
 * Each turn keeps its server ids (question_id, answer_id): Báo sai, Lưu tri thức and Biên nhận
 * act on the real answer. Questions of one screen share a conversation, so a follow-up inherits
 * the reading of the one before (UC-01-04).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { V1Error } from '../../../lib/v1/client';
import {
  askQuestion,
  cancelQuestion,
  editQuestionPlan,
  getAnswer,
  getConversation,
  getQuestion,
  getQuestionSteps,
  questionEvents,
  type AskOptions,
  type ConversationDetail,
} from '../../../lib/v1/questions';
import { invalidateV1 } from '../../../lib/v1/useV1';
import { fromAnswer } from '../answerMessage';
import type { AnswerLayout } from '../answerLayout';
import { readPlan } from '../dataAnswer';
import type { ReadingChip } from '../interpretation';
import { applyStepEvent, stepsFromView, type TurnStep } from '../steps';
import type { AskMessage, ClarificationReply } from '../types';

const POLL_MS = 400;
// Reading a turn's steps back after `done`: a few short tries while the worker writes them.
const READ_BACK_MS = 300;
const READ_BACK_TRIES = 5;
// A turn the worker has not finished in this long is shown as failed; the question stays
// recorded and can be opened again from the conversation.
const GIVE_UP_MS = 5 * 60_000;

const nowIso = () => new Date().toISOString();
let seq = 0;
const nextId = () => `${Date.now().toString(36)}-${(seq++).toString(36)}`;
/** `sessionId`: the session (workspace) a new conversation is put in, e.g. an investigation. */
type PendingTurn = {
  text: string;
  layout?: AnswerLayout;
  sessionId?: string;
  asked?: AskOptions;
};
const STREAM_PAGE = 100;
const MAX_TAIL_READS = 5;

/** The id of the stream's last event. The api returns at most STREAM_PAGE entries per read, so a
 *  long stream is read on from where the last read ended. */
async function streamTail(questionId: string): Promise<string | undefined> {
  let last: string | undefined;
  for (let read = 0; read < MAX_TAIL_READS; read++) {
    const events = await questionEvents(questionId, last);
    const next = events.at(-1)?.id;
    if (!next || next === last) break;
    last = next;
    if (events.filter((e) => /^\d+-\d+$/.test(e.id ?? '')).length < STREAM_PAGE) break;
  }
  return last;
}

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener('abort', () => {
      clearTimeout(timer);
      reject(new DOMException('aborted', 'AbortError'));
    });
  });

/** The steps of an ended turn; a turn from before steps were kept has none (C5). */
async function readSteps(
  questionId: string,
): Promise<{ steps: TurnStep[]; recorded: boolean; durationMs?: number }> {
  try {
    const view = await getQuestionSteps(questionId);
    const steps = stepsFromView(view);
    return { steps, recorded: steps.length > 0, durationMs: view.duration_ms ?? undefined };
  } catch {
    return { steps: [], recorded: false };
  }
}

const HISTORY = [['conversations']];

/** A turn still running when the conversation is opened: followed from its first event. */
const STILL_RUNNING = new Set(['received', 'planning', 'running']);

async function messagesFromConversation(
  detail: ConversationDetail,
): Promise<{ messages: AskMessage[]; running: { assistantId: string; questionId: string }[] }> {
  const out: AskMessage[] = [];
  const running: { assistantId: string; questionId: string }[] = [];
  for (const turn of detail.turns ?? []) {
    out.push({
      id: `q-${turn.question_id}`,
      role: 'user',
      content: turn.text,
      timestamp: turn.received_at,
      status: 'done',
      questionId: turn.question_id,
      asked: {
        answer_depth: turn.answer_depth,
        knowledge_mode: turn.knowledge_mode,
        knowledge_at: turn.knowledge_at,
      },
    });
    const assistantId = `a-${turn.question_id}`;
    if (turn.answer_id) {
      try {
        const answer = await getAnswer(turn.answer_id);
        const drawn = fromAnswer(answer);
        let reading: AskMessage['reading'];
        let editable: AskMessage['plan'];
        let proposal: AskMessage['proposal'];
        let operatorWhy: string | undefined;
        let newQuestion: boolean | undefined;
        let answeredBy: AskMessage['answeredBy'];
        try {
          const q = await getQuestion(turn.question_id);
          const plan = readPlan(q.plan);
          reading = plan.reading.length ? plan.reading : undefined;
          editable = plan.editable;
          proposal = plan.proposal ?? undefined;
          operatorWhy = plan.operator?.why;
          newQuestion = q.seq > 1 && !!reading?.length && !reading.some((c) => c.inherited);
          answeredBy = answeredByOf(q).answeredBy;
        } catch {
          /* plan optional on reopen */
        }
        const trace = await readSteps(turn.question_id);
        out.push({
          id: assistantId,
          role: 'assistant',
          content: '',
          timestamp: turn.answered_at ?? turn.received_at,
          status: 'done',
          questionId: turn.question_id,
          answerId: turn.answer_id,
          questionText: turn.text,
          startedAt: turn.received_at,
          steps: trace.steps,
          stepsRecorded: trace.recorded,
          ...(trace.durationMs !== undefined && { durationMs: trace.durationMs }),
          ...drawn,
          ...(reading && { reading }),
          ...(editable && { plan: editable }),
          ...(proposal && { proposal }),
          ...(operatorWhy && { operatorWhy }),
          ...(newQuestion !== undefined && { newQuestion }),
          ...(answeredBy && { answeredBy }),
        });
      } catch {
        out.push({
          id: assistantId,
          role: 'assistant',
          content: 'Không tải được câu trả lời đã lưu.',
          timestamp: turn.answered_at ?? turn.received_at,
          status: 'error',
          questionId: turn.question_id,
        });
      }
    } else if (STILL_RUNNING.has(turn.status)) {
      // Its steps are not kept until it ends: the stream is replayed from its first event.
      out.push({
        id: assistantId,
        role: 'assistant',
        content: '',
        timestamp: turn.received_at,
        status: 'streaming',
        questionId: turn.question_id,
        questionText: turn.text,
        startedAt: turn.received_at,
        steps: [],
        stepsRecorded: true,
      });
      running.push({ assistantId, questionId: turn.question_id });
    } else {
      const trace = await readSteps(turn.question_id);
      out.push({
        id: assistantId,
        role: 'assistant',
        content: 'Agent không trả lời được câu hỏi này.',
        timestamp: turn.received_at,
        status: 'error',
        questionId: turn.question_id,
        questionText: turn.text,
        steps: trace.steps,
        stepsRecorded: trace.recorded,
      });
    }
  }
  return { messages: out, running };
}

/** The agent version a question names as its answerer, as the badge under the answer says it. */
const answeredByOf = (q: {
  agent?: { id: string; name: string | null; config_version: number } | null;
}) =>
  q.agent
    ? {
        answeredBy: {
          id: q.agent.id,
          name: q.agent.name ?? '',
          configVersion: q.agent.config_version,
        },
      }
    : {};

export function useQuestionStream({ onAgentRefused }: { onAgentRefused?: () => void } = {}) {
  const refusedRef = useRef(onAgentRefused);
  refusedRef.current = onAgentRefused;
  const [messages, setMessages] = useState<AskMessage[]>([]);
  const [queued, setQueued] = useState<string[]>([]);
  const [sending, setSending] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [hydrating, setHydrating] = useState(false);
  const [deletedId, setDeletedId] = useState<string | null>(null);
  /** Who asked a reopened conversation; null for one started on this screen. */
  const [askerId, setAskerId] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  // The running turns of a reopened conversation, each followed on its own: all stop together.
  const followersRef = useRef<Set<AbortController>>(new Set());
  const stopFollowers = useCallback(() => {
    for (const controller of followersRef.current) controller.abort();
    followersRef.current.clear();
  }, []);
  /** The last stream event each turn saw: an edited turn resumes after it. */
  const lastEventIds = useRef(new Map<string, string>());
  const runningRef = useRef(false);
  const queueRef = useRef<PendingTurn[]>([]);
  // Bumped when the screen leaves its conversation (hydrate, reset). A turn or a queue drain
  // started before it is stale: its question may still be accepted by the server, but it must not
  // bind the screen, send the queue or append turns to the conversation now shown.
  const generationRef = useRef(0);
  const conversationRef = useRef<string | null>(null);
  const currentQuestionRef = useRef<string | null>(null);
  const mounted = useRef(true);

  useEffect(
    () => () => {
      mounted.current = false;
      abortRef.current?.abort();
      for (const controller of followersRef.current) controller.abort();
    },
    [],
  );

  const messagesRef = useRef<AskMessage[]>([]);
  messagesRef.current = messages;

  const patch = useCallback((id: string, fn: (m: AskMessage) => AskMessage) => {
    if (mounted.current) setMessages((prev) => prev.map((m) => (m.id === id ? fn(m) : m)));
  }, []);

  /** Once a turn ends, its steps as kept: the model calls the stream does not send included. The
   *  worker writes them just after `done`, so the first reads may find no run yet. */
  const readBack = useCallback(
    async (assistantId: string, questionId: string, signal: AbortSignal) => {
      for (let attempt = 0; attempt < READ_BACK_TRIES; attempt++) {
        try {
          await sleep(READ_BACK_MS, signal);
          const view = await getQuestionSteps(questionId);
          if (view.run_id && view.steps?.length) {
            const steps = stepsFromView(view);
            patch(assistantId, (m) => ({ ...m, steps }));
            return;
          }
        } catch {
          return;
        }
      }
    },
    [patch],
  );

  const follow = useCallback(
    async (
      assistantId: string,
      questionId: string,
      signal: AbortSignal,
      resume?: { after?: string; staleAnswerId?: string },
    ) => {
      const started = Date.now();
      let cancelled = false;
      let lastId = resume?.after;
      for (;;) {
        const events = await questionEvents(questionId, lastId, signal);
        for (const e of events) {
          lastId = e.id ?? lastId;
          if (e.id) lastEventIds.current.set(assistantId, e.id);
          const data = e.data ? (JSON.parse(e.data) as Record<string, unknown>) : {};
          // The stream is read again from its start when no cursor is known: the first run's
          // end is not this one's.
          if (
            (e.event === 'answer' || e.event === 'done') &&
            resume?.staleAnswerId &&
            data.answer_id === resume.staleAnswerId
          )
            continue;
          if (e.event === 'activity') {
            patch(assistantId, (m) => ({ ...m, steps: applyStepEvent(m.steps ?? [], data) }));
          } else if (e.event === 'progress' && typeof data.message === 'string') {
            // OP-4 commentary: short human line (no tool API names). Steps stay on `activity`.
            const title = data.message;
            patch(assistantId, (m) => ({
              ...m,
              progress: {
                agent: 'Agent Phân tích',
                steps: [
                  ...(m.progress?.steps.filter((s) => s.state === 'done') ?? []),
                  { title, state: 'running' as const },
                ],
              },
            }));
          } else if (e.event === 'block' && data.block && typeof data.block === 'object') {
            // The dynamic agent's answer, block by block as it composes it; the stored answer
            // replaces them when it arrives.
            const block = data.block as NonNullable<AskMessage['blocks']>[number];
            patch(assistantId, (m) =>
              m.answerId
                ? m
                : { ...m, blocks: [...(m.blocks ?? []).filter((b) => b.id !== block.id), block] },
            );
          } else if (e.event === 'cancelled') {
            cancelled = true;
            patch(assistantId, (m) => ({
              ...m,
              status: 'error',
              content: 'Đã dừng lượt phân tích theo yêu cầu của bạn.',
              progress: undefined,
            }));
          } else if (e.event === 'answer' && typeof data.answer_id === 'string') {
            if (cancelled) continue;
            // OP-4: final is self-contained — draw headline/blocks/text before GET fills verification.
            if (Array.isArray(data.blocks) && data.blocks.length > 0) {
              patch(assistantId, (m) => ({
                ...m,
                answerId: data.answer_id as string,
                content: typeof data.text === 'string' && data.text ? data.text : m.content,
                blocks: data.blocks as NonNullable<AskMessage['blocks']>,
                progress: undefined,
              }));
            }
            const answer = await getAnswer(data.answer_id);
            const drawn = fromAnswer(answer);
            patch(assistantId, (m) => ({
              ...m,
              ...drawn,
              answerId: answer.id,
              progress: undefined,
            }));
            // The plan: what was understood (inherited chips marked) and a step awaiting a yes.
            getQuestion(questionId)
              .then((q) => {
                const { reading, editable, proposal, operator } = readPlan(q.plan);
                const inherited = reading.some((c) => c.inherited);
                patch(assistantId, (m) => ({
                  ...m,
                  ...(reading.length && { reading }),
                  ...(editable && { plan: editable }),
                  ...(proposal && { proposal }),
                  ...(operator?.why && { operatorWhy: operator.why }),
                  newQuestion: q.seq > 1 && reading.length > 0 && !inherited,
                  ...answeredByOf(q),
                }));
              })
              .catch(() => undefined);
          } else if (e.event === 'clarification' && typeof data.answer_id === 'string') {
            // Interrupt channel (OP-4): clarify stops for the person; payload may already hold blocks.
            if (Array.isArray(data.blocks) && data.blocks.length > 0) {
              patch(assistantId, (m) => ({
                ...m,
                answerId: data.answer_id as string,
                content: typeof data.text === 'string' && data.text ? data.text : m.content,
                blocks: data.blocks as NonNullable<AskMessage['blocks']>,
                progress: undefined,
              }));
            }
            const answer = await getAnswer(data.answer_id);
            patch(assistantId, (m) => ({
              ...m,
              ...fromAnswer(answer),
              answerId: answer.id,
              progress: undefined,
            }));
          } else if (e.event === 'error') {
            patch(assistantId, (m) => ({
              ...m,
              status: 'error',
              content: m.content || 'Agent không trả lời được câu hỏi này.',
              progress: undefined,
            }));
          } else if (e.event === 'done') {
            void readBack(assistantId, questionId, signal);
            patch(assistantId, (m) => ({
              ...m,
              status: m.status === 'error' ? 'error' : 'done',
              progress: undefined,
              latencyMs: Date.now() - started,
              durationMs: m.startedAt ? Date.now() - Date.parse(m.startedAt) : Date.now() - started,
            }));
            return;
          }
        }
        if (Date.now() - started > GIVE_UP_MS) {
          patch(assistantId, (m) => ({
            ...m,
            status: 'error',
            content: 'Agent chưa trả lời sau 5 phút; câu hỏi vẫn được lưu trong hội thoại.',
          }));
          return;
        }
        await sleep(POLL_MS, signal);
      }
    },
    [patch, readBack],
  );

  /** A turn that ended in a fault rather than an event of its stream. */
  const failTurn = useCallback(
    (assistantId: string, err: unknown, aborted: boolean) =>
      patch(assistantId, (m) => ({
        ...m,
        status: 'error',
        content:
          m.content ||
          (aborted
            ? 'Đã dừng theo dõi; câu hỏi vẫn được lưu trong hội thoại.'
            : err instanceof V1Error && err.code === 'data_space_required'
              ? 'Chọn một Data Space ở đầu thanh bên trước khi hỏi.'
              : err instanceof V1Error
                ? err.message
                : 'Không kết nối được máy chủ.'),
      })),
    [patch],
  );

  const runTurn = useCallback(
    async ({ text, layout = 'auto', sessionId, asked }: PendingTurn) => {
      const q = text.trim();
      if (!q) return;
      const generation = generationRef.current;
      const assistantId = nextId();
      setMessages((prev) => [
        ...prev,
        { id: nextId(), role: 'user', content: q, timestamp: nowIso(), status: 'done', asked },
        {
          id: assistantId,
          role: 'assistant',
          content: '',
          timestamp: nowIso(),
          status: 'streaming',
          layout,
          questionText: q,
          startedAt: nowIso(),
          steps: [],
          stepsRecorded: true,
        },
      ]);
      setSending(true);
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        const accepted = await askQuestion(q, conversationRef.current, {
          asked,
          // A session takes a conversation from its first question only (POST /v1/questions).
          sessionId: conversationRef.current ? undefined : sessionId,
        });
        if (generation !== generationRef.current) return;
        conversationRef.current = accepted.conversation_id;
        currentQuestionRef.current = accepted.question_id;
        if (mounted.current) setConversationId(accepted.conversation_id);
        // The history moves with each question and its title and running mark change as it ends.
        invalidateV1(HISTORY);
        patch(assistantId, (m) => ({ ...m, questionId: accepted.question_id }));
        await follow(assistantId, accepted.question_id, controller.signal);
      } catch (err) {
        if (generation === generationRef.current) {
          if (asked?.agent_id && err instanceof V1Error && err.status === 409)
            refusedRef.current?.();
          failTurn(assistantId, err, controller.signal.aborted);
        }
      } finally {
        invalidateV1(HISTORY);
        // A stale turn ends after the next one started: the refs are that one's now.
        if (generation === generationRef.current) {
          abortRef.current = null;
          currentQuestionRef.current = null;
        }
      }
    },
    [follow, failTurn],
  );

  const drain = useCallback(
    async (first: PendingTurn) => {
      const generation = generationRef.current;
      const live = () => mounted.current && generation === generationRef.current;
      runningRef.current = true;
      try {
        await runTurn(first);
        while (queueRef.current.length > 0 && live()) {
          const next = queueRef.current.shift();
          setQueued(queueRef.current.map((turn) => turn.text));
          if (next) await runTurn(next);
        }
      } finally {
        if (live()) {
          runningRef.current = false;
          setSending(false);
        }
      }
    },
    [runTurn],
  );

  const send = useCallback(
    async (text: string, layout?: AnswerLayout, sessionId?: string, asked?: AskOptions) => {
      const q = text.trim();
      if (!q) return;
      if (runningRef.current) {
        queueRef.current.push({ text: q, layout, sessionId, asked });
        setQueued(queueRef.current.map((turn) => turn.text));
        return;
      }
      await drain({ text: q, layout, sessionId, asked });
    },
    [drain],
  );

  /** A clarification is answered by asking again in the same conversation (UC-01-04). */
  const answerClarification = useCallback(
    async (_id: string, reply: ClarificationReply, asked?: AskOptions) => {
      if (!reply.text.trim()) return;
      // The card stays and reads "Đã chọn: …" once the answer is in the thread (Thread's
      // answeredWith); cleared here, the turn's blocks drew its options again as live chips.
      await send(reply.text, 'auto', undefined, asked);
    },
    [send],
  );

  /** "Hỏi lại": the same question again, asked the same way, as a new turn (C6). */
  const retry = useCallback(
    async (id: string) => {
      const at = messagesRef.current.findIndex((m) => m.id === id);
      const text = messagesRef.current[at]?.questionText;
      if (text) await send(text, 'auto', undefined, messagesRef.current[at - 1]?.asked);
    },
    [send],
  );

  const stop = useCallback(() => {
    queueRef.current = [];
    setQueued([]);
    const questionId = currentQuestionRef.current;
    if (questionId) void cancelQuestion(questionId).catch(() => undefined);
    abortRef.current?.abort();
    stopFollowers();
  }, []);

  /** Leave the conversation shown: stop what runs in it and drop what was queued for it. */
  const leaveConversation = useCallback(() => {
    generationRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    currentQuestionRef.current = null;
    stopFollowers();
    lastEventIds.current.clear();
    queueRef.current = [];
    runningRef.current = false;
    setQueued([]);
    setSending(false);
  }, [stopFollowers]);

  /** Load a server conversation into the screen (R1-13 URL reopen). */
  const hydrate = useCallback(
    async (id: string) => {
      if (!id || conversationRef.current === id) return;
      leaveConversation();
      const generation = generationRef.current;
      const live = () => mounted.current && generation === generationRef.current;
      setHydrating(true);
      setDeletedId(null);
      try {
        const detail = await getConversation(id);
        const { messages: next, running } = await messagesFromConversation(detail);
        if (!live()) return;
        conversationRef.current = detail.id;
        setConversationId(detail.id);
        setAskerId(detail.user_id);
        setMessages(next);
        for (const turn of running) {
          const controller = new AbortController();
          followersRef.current.add(controller);
          void follow(turn.assistantId, turn.questionId, controller.signal)
            .catch((err: unknown) => {
              // Aborted by leaving the conversation (a newer generation): nothing of it is shown
              // any more. Aborted by Dừng (same generation): the turn says it stopped, not spins.
              const aborted = controller.signal.aborted;
              if (!aborted || generation === generationRef.current)
                failTurn(turn.assistantId, err, aborted);
            })
            .finally(() => followersRef.current.delete(controller));
        }
      } catch (err) {
        if (!live()) return;
        conversationRef.current = null;
        setConversationId(null);
        setAskerId(null);
        if (err instanceof V1Error && err.status === 410) {
          setDeletedId(id);
          setMessages([]);
          return;
        }
        setMessages([
          {
            id: nextId(),
            role: 'assistant',
            content:
              err instanceof V1Error && err.status === 404
                ? 'Không tìm thấy hội thoại này, hoặc bạn không có quyền mở.'
                : err instanceof V1Error
                  ? err.message
                  : 'Không tải được hội thoại.',
            timestamp: nowIso(),
            status: 'error',
          },
        ]);
      } finally {
        if (live()) setHydrating(false);
      }
    },
    [follow, failTurn, leaveConversation],
  );

  /** A chip of the reading edited: the plan is saved as a new version and the turn runs again. */
  const editReading = useCallback(
    async (assistantId: string, chip: ReadingChip, value: string) => {
      const message = messagesRef.current.find((m) => m.id === assistantId);
      const questionId = message?.questionId;
      if (!message?.plan || !questionId) return;
      const chips = message.plan.chips.map((c) =>
        c === chip.raw ? { ...c, value, label: undefined } : c,
      );
      // The stream keeps every run of the question. Resume after the last event this screen saw;
      // a reopened turn saw none, so the stream is read once for where it stands before the edit.
      const after = lastEventIds.current.get(assistantId) ?? (await streamTail(questionId));
      const accepted = await editQuestionPlan(questionId, chips, message.plan.version);
      patch(assistantId, (m) => ({
        ...m,
        status: 'streaming',
        content: '',
        answerId: undefined,
        blocks: undefined,
        steps: [],
        evidence: undefined,
        trust: undefined,
        verification: undefined,
        chartSpecs: undefined,
        citations: undefined,
        suggestions: undefined,
        drill: undefined,
        proposal: undefined,
        plan: { version: accepted.version, chips },
      }));
      const controller = new AbortController();
      followersRef.current.add(controller);
      follow(assistantId, questionId, controller.signal, {
        after,
        staleAnswerId: message.answerId,
      })
        .catch((err: unknown) => failTurn(assistantId, err, controller.signal.aborted))
        .finally(() => followersRef.current.delete(controller));
    },
    [follow, failTurn, patch],
  );

  const resetConversation = useCallback(() => {
    leaveConversation();
    setHydrating(false);
    setDeletedId(null);
    conversationRef.current = null;
    setConversationId(null);
    setAskerId(null);
    setMessages([]);
  }, [leaveConversation]);

  const addNotice = useCallback((content: string) => {
    setMessages((prev) => [
      ...prev,
      { id: nextId(), role: 'assistant', content, timestamp: nowIso(), status: 'done' },
    ]);
  }, []);

  return {
    messages,
    sending,
    hydrating,
    deletedId,
    queued,
    conversationId,
    askerId,
    send,
    answerClarification,
    retry,
    stop,
    addNotice,
    hydrate,
    editReading,
    resetConversation,
  };
}
