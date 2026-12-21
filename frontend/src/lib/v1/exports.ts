import { api, ok } from './client';
import type { components } from './schema';

/*
 * Xuất kết quả (UC-01-06): POST /v1/answers/{id}/exports answers 202 with an export job that a
 * worker builds; GET /v1/exports/{id} gives a signed download_url once `ready` (A1.1: downloads
 * are signed, expiring links, never bytes in the API) and audits it. Detail rows with personal
 * data stop at `waiting_approval` until someone approves in the inbox (BR-85). The turn's Tệp tab
 * follows the jobs through GET /v1/answers/{id}/exports.
 */

export type ExportJob = components['schemas']['ExportView'];
type ExportFormat = components['schemas']['ExportCreate']['format'];

/** Request an export; the job is followed in the answer's list of exports. */
export const exportAnswer = (answerId: string, format: ExportFormat) =>
  ok<components['schemas']['JobAccepted']>(
    api.POST('/v1/answers/{id}/exports', {
      params: { path: { id: answerId } },
      body: { format, include_detail_rows: false },
    }),
  );

/** The caller's own exports of an answer, newest first; none carries a link. */
export const listAnswerExports = (answerId: string) =>
  ok<components['schemas']['ExportList']>(
    api.GET('/v1/answers/{id}/exports', { params: { path: { id: answerId } } }),
  );

/** A signed link to a ready export's file (each one handed out is audited). */
export async function exportDownloadUrl(id: string): Promise<string> {
  const job = await ok<ExportJob>(api.GET('/v1/exports/{id}', { params: { path: { id } } }));
  if (!job.download_url) throw new Error('Tệp chưa sẵn sàng để tải.');
  return job.download_url;
}
