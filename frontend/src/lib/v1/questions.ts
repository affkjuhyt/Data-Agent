import { getQuerySql } from './explore';
import { pathId, v1Events, type Page, api, ok } from './client';
import type { components } from './schema';

/*
 * Hỏi đáp (A2, UC-01-01): a question is recorded with 202 and answered by worker-agent; the
 * stream (A1.6) sends understood → progress → answer/clarification/error → done. Types are
 * generated from the api (make api-types). Every call here belongs to a Data Space, so the
 * X-Data-Space header the app sidebar sets must be present (400 data_space_required otherwise).
 */

type QuestionCreate = components['schemas']['QuestionCreate'];
type QuestionAccepted = components['schemas']['QuestionAccepted'];
export type Answer = components['schemas']['AnswerView'];

export type ConversationDetail = components['schemas']['ConversationDetail'];
export type Conversation = components['schemas']['ConversationView'];

/** How a question is asked: its depth and how it reads the data (agent.md §8.3). */
export type AskOptions = Required<Pick<QuestionCreate, 'answer_depth' | 'knowledge_mode'>> &
  Pick<QuestionCreate, 'knowledge_at' | 'agent_id'>;

const DEFAULT_ASK: AskOptions = { answer_depth: 'fast', knowledge_mode: 'latest' };

/** `agent_id` goes only when an agent was chosen: without it the system picks. */
const askedBody = ({ agent_id, ...rest }: AskOptions) => ({
  ...rest,
  ...(agent_id ? { agent_id } : {}),
});

export const askQuestion = (
  text: string,
  conversationId: string | null,
  opts?: { sessionId?: string | null; asked?: AskOptions },
) =>
  ok<QuestionAccepted>(
    api.POST('/v1/questions', {
      body: {
        text,
        conversation_id: conversationId,
        ...askedBody(opts?.asked ?? DEFAULT_ASK),
        stream: true,
        // The session the new conversation belongs to: an investigation runs its prepared plan.
        ...(opts?.sessionId ? { workspace_id: opts.sessionId } : {}),
      } satisfies QuestionCreate,
    }),
  );

/** What the agent did on the question's latest turn; only the asker reads it. */
export const getQuestionSteps = async (id: string) =>
  ok<components['schemas']['QuestionStepsView']>(
    api.GET('/v1/questions/{id}/steps', { params: { path: { id } } }),
  );

export const getAnswer = async (id: string) =>
  ok<Answer>(api.GET('/v1/answers/{id}', { params: { path: { id } } }));

type AnswerLineage = components['schemas']['LineageView'];

/** Where each figure of the answer came from, read now: its metric version, the run, and a newer
 *  certified version of the metric if one came since (UC-01-02). Audited as view_lineage. */
export const getAnswerLineage = async (id: string) =>
  ok<AnswerLineage>(api.GET('/v1/answers/{id}/lineage', { params: { path: { id } } }));

/** "Đã có định nghĩa mới": the metrics of an answer whose definition was certified anew since
 *  (AC-01-02-05), each once, with the version now in force. */
export function newerDefinitions(
  lineage: AnswerLineage | null | undefined,
): { name: string; version: number }[] {
  const seen = new Map<string, { name: string; version: number }>();
  for (const f of lineage?.figures ?? []) {
    if (f.newer_version == null || !f.metric_version) continue;
    seen.set(f.metric_version.metric_id, {
      name: f.metric_version.display_name,
      version: f.newer_version,
    });
  }
  return [...seen.values()];
}

type QuestionWire = components['schemas']['QuestionView'];

/** The question with its latest plan (chips and steps), for "Hệ thống hiểu là" and the steps
 *  waiting for the person (UC-01-04, UC-03-01). */
export const getQuestion = async (id: string) =>
  ok<QuestionWire>(api.GET('/v1/questions/{id}', { params: { path: { id } } }));

/** Edit the interpretation chips and run the question again (202); the plan version guards a stale edit. */
export const editQuestionPlan = async (
  id: string,
  chips: Record<string, unknown>[],
  baseVersion: number,
) =>
  ok<components['schemas']['PlanAccepted']>(
    api.PATCH('/v1/questions/{id}/plan', {
      params: { path: { id } },
      body: { chips, base_version: baseVersion },
    }),
  );

export const cancelQuestion = async (id: string) =>
  ok<components['schemas']['JobAccepted']>(
    api.POST('/v1/questions/{id}:cancel', { params: { path: { id } } }),
  );

/** Reopen an Ask thread: ordered turns with answer_id when answered (R1-13). */
export const getConversation = async (id: string) =>
  ok<ConversationDetail>(api.GET('/v1/conversations/{id}', { params: { path: { id } } }));

export interface ConversationListParams {
  pageSize?: number;
  pageToken?: string;
  /** Searches every conversation of the caller (qa/routes.py), not only the loaded page. */
  q?: string;
  pinned?: boolean;
  state?: 'active' | 'deleted';
  channel?: string[];
  /** ISO bounds on the last question. */
  from?: string;
  to?: string;
}

export const listConversations = async (params: ConversationListParams = {}) =>
  ok<Page<Conversation>>(
    api.GET('/v1/conversations', {
      params: {
        query: {
          page_size: params.pageSize ?? 8,
          ...(params.pageToken ? { page_token: params.pageToken } : {}),
          ...(params.q ? { q: params.q } : {}),
          ...(params.pinned === undefined ? {} : { pinned: params.pinned }),
          ...(params.state ? { state: params.state } : {}),
          ...(params.channel?.length ? { channel: params.channel } : {}),
          ...(params.from ? { from: params.from } : {}),
          ...(params.to ? { to: params.to } : {}),
        },
      },
    }),
  );

export const updateConversation = async (id: string, patch: { title?: string; pinned?: boolean }) =>
  ok<Conversation>(api.PATCH('/v1/conversations/{id}', { params: { path: { id } }, body: patch }));

export const deleteConversation = async (id: string) =>
  ok<void>(api.DELETE('/v1/conversations/{id}', { params: { path: { id } } }));

export const restoreConversation = async (id: string) =>
  ok<Conversation>(api.POST('/v1/conversations/{id}:restore', { params: { path: { id } } }));

/** The question's events after `lastEventId`; the server closes the stream after what it has. */
export const questionEvents = async (id: string, lastEventId?: string, signal?: AbortSignal) =>
  v1Events(`/questions/${pathId(id)}/stream`, { lastEventId, signal });

/** "Thêm vào phiên": the answer becomes a question tile (POST /v1/workspaces/{id}/tiles). */
export const saveAnswerToSession = (
  workspaceId: string,
  answer: { answerId: string; title: string },
) =>
  ok<components['schemas']['TileView']>(
    api.POST('/v1/workspaces/{id}/tiles', {
      params: { path: { id: workspaceId } },
      body: {
        kind: 'question',
        title: answer.title,
        spec: { question: answer.title, answer_id: answer.answerId },
      },
    }),
  );

/**
 * "Phiên mới" from an answer (AN-11, a board the agent's answer builds): the answer as its first
 * tile, then one tile per chart or table the agent drew from a single query, holding that query's
 * SQL as compiled (sql_generated, before the asker's policies: a refresh runs it again under the
 * refresher's, tiles.py), so each refreshes on its own and a session report renders it. A block
 * computed from several runs (a component split) has no one query to re-run and stays in the
 * answer tile. Returns how many query tiles were made.
 */
export const saveAnswerAsBoard = async (
  workspaceId: string,
  answer: { answerId: string; title: string; blocks?: readonly unknown[] },
) => {
  await saveAnswerToSession(workspaceId, answer);
  let made = 0;
  for (const raw of answer.blocks ?? []) {
    const block = raw as {
      type?: string;
      title?: string;
      spec?: { title?: string };
      query_run_ids?: string[];
    };
    const runs = block.query_run_ids ?? [];
    if ((block.type !== 'chart' && block.type !== 'table') || runs.length !== 1) continue;
    const sql = (await getQuerySql(runs[0]).catch(() => null))?.sql_generated;
    if (!sql) continue;
    await ok(
      api.POST('/v1/workspaces/{id}/tiles', {
        params: { path: { id: workspaceId } },
        body: {
          kind: block.type === 'chart' ? 'chart' : 'sql',
          title: block.title ?? block.spec?.title ?? answer.title,
          spec: { sql },
        },
      }),
    );
    made += 1;
  }
  return made;
};
