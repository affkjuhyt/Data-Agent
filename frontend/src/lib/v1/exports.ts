import { downloadBlob } from '../csv';
import { api, ok, pathId, v1Blob } from './client';
import type { components } from './schema';

/*
 * Xuất kết quả (UC-01-06): POST /v1/answers/{id}/exports answers 202 with an export job that a
 * worker builds. Its file is streamed by GET /v1/exports/{id}/file to its requester alone, and
 * each download is audited (AC-01-06-05). Detail rows with personal data stop at
 * `waiting_approval` until someone approves in the inbox (BR-85). The turn's Tệp tab follows the
 * jobs through GET /v1/answers/{id}/exports.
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

/** Saves a ready export's file; each download is audited, so it is fetched at the click. */
export async function downloadExport(job: Pick<ExportJob, 'id' | 'format'>): Promise<void> {
  const blob = await v1Blob(`/exports/${pathId(job.id)}/file`);
  downloadBlob(`xuat-ket-qua-${job.id}.${job.format}`, blob);
}
