import { api, ok } from './client';
import type { components, operations } from './schema';

/*
 * Feedback on an answer (A2 · Hỏi đáp): the reader's 👍/👎 and report (POST
 * /v1/answers/{id}/feedback). An up or down replaces the same person's open one; `wrong` sends it
 * to the data steward and stays until someone decides it. The steward lists the Data Space's
 * feedback, decides it and sends a confirmed one into an eval set (capability approve).
 */

type FeedbackCreate = components['schemas']['FeedbackCreate'];
export type MyFeedback = components['schemas']['MyFeedback'];
export type ErrorKind = NonNullable<FeedbackCreate['error_kind']>;

export const ERROR_KINDS: { value: ErrorKind; label: string }[] = [
  { value: 'wrong_scope', label: 'Hiểu sai câu hỏi' },
  { value: 'wrong_metric', label: 'Sai chỉ số' },
  { value: 'wrong_period', label: 'Sai kỳ' },
  { value: 'wrong_number', label: 'Sai con số' },
  { value: 'wrong_document', label: 'Sai tài liệu' },
  { value: 'other', label: 'Khác' },
];

export const rateAnswer = (answerId: string, body: FeedbackCreate) =>
  ok<components['schemas']['FeedbackView']>(
    api.POST('/v1/answers/{id}/feedback', { params: { path: { id: answerId } }, body }),
  );

export type FeedbackRow = components['schemas']['FeedbackRow'];
export type FeedbackFilter = NonNullable<operations['listFeedback']['parameters']['query']>;
export type ExpectedAction = NonNullable<
  components['schemas']['FeedbackToEval']['expected_action']
>;

export const listFeedback = (query: FeedbackFilter) =>
  ok<components['schemas']['FeedbackPage']>(api.GET('/v1/feedback', { params: { query } }));

export const reviewFeedback = (id: string, body: components['schemas']['FeedbackPatch']) =>
  ok<components['schemas']['FeedbackView']>(
    api.PATCH('/v1/feedback/{id}', { params: { path: { id } }, body }),
  );

export const sendFeedbackToEval = (id: string, body: components['schemas']['FeedbackToEval']) =>
  ok<components['schemas']['EvalItemAccepted']>(
    api.POST('/v1/feedback/{id}:to-eval', { params: { path: { id } }, body }),
  );
