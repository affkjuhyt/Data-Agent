import { fireEvent, render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { queryClient } from '../../../lib/v1/queryClient';
import type { ExportJob } from '../../../lib/v1/exports';
import { commandPrompt } from '../chatCommands';
import type { AskMessage, EvidenceRun } from '../types';
import { exportsPollMs, TurnFiles, useTurnFiles } from './TurnFiles';

vi.mock('../../../AppStateContext', () => ({
  useAppState: () => ({ navigate: vi.fn(), spaceScope: undefined }),
}));

let jobs: ExportJob[] = [];
let reads = 0;
const server = setupServer(
  http.get('*/v1/answers/:id/exports', () => {
    reads += 1;
    return HttpResponse.json({ items: jobs });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  queryClient.clear();
  jobs = [];
  reads = 0;
});
afterAll(() => server.close());

const job = (over: Partial<ExportJob>): ExportJob => ({
  id: 'export-1',
  answer_id: 'answer-1',
  artifact_id: null,
  requested_by: 'u1',
  format: 'xlsx',
  include_detail_rows: false,
  row_count: 15_000,
  status: 'queued',
  hitl_request_id: null,
  expires_at: null,
  created_at: '2026-12-21T09:12:00+07:00',
  ...over,
});

const run: EvidenceRun = {
  kind: 'sql',
  sql: '',
  generated_by: 'semantic_layer',
  columns: ['Quý', 'Doanh thu'],
  rows: [{ Quý: 'Q1', 'Doanh thu': 10 }],
};

const turn = (over: Partial<AskMessage> = {}): AskMessage => ({
  id: 'a1',
  role: 'assistant',
  content: 'Doanh thu quý 1 là 10.',
  timestamp: '2026-12-21T09:12:00+07:00',
  status: 'done',
  answerId: 'answer-1',
  questionText: 'Doanh thu theo quý',
  evidence: { runs: [run], clarifications: [], warnings: [] },
  ...over,
});

function Files({ message }: { message: AskMessage }) {
  return <TurnFiles message={message} files={useTurnFiles(message)} />;
}

const rows = () => within(screen.getByRole('list', { name: 'Tệp của lượt' }));

describe('exportsPollMs', () => {
  it('reads again quickly while a file is built, slowly while one waits for approval, else never', () => {
    expect(exportsPollMs([job({ status: 'running' }), job({ status: 'waiting_approval' })])).toBe(
      2_000,
    );
    expect(exportsPollMs([job({ status: 'waiting_approval' }), job({ status: 'ready' })])).toBe(
      15_000,
    );
    expect(exportsPollMs([job({ status: 'ready' }), job({ status: 'expired' })])).toBe(false);
    expect(exportsPollMs(undefined)).toBe(false);
  });
});

describe('TurnFiles', () => {
  it('an export waiting for approval is read from the api, so it is still there after a reload', async () => {
    jobs = [job({ status: 'waiting_approval' })];
    const first = render(<Files message={turn()} />);
    expect(await screen.findByText('Chờ duyệt')).toBeInTheDocument();
    first.unmount();
    queryClient.clear();
    render(<Files message={turn()} />);
    expect(await screen.findByText('Chờ duyệt')).toBeInTheDocument();
    expect(reads).toBe(2);
  });

  it('reads a running export again until it is ready, then offers Tải', async () => {
    jobs = [job({ status: 'running' })];
    render(<Files message={turn()} />);
    expect(await screen.findByText('Đang tạo')).toBeInTheDocument();
    jobs = [job({ status: 'ready', expires_at: '2026-12-22T09:12:00+07:00' })];
    expect(
      await screen.findByText('Sẵn sàng · hết hạn 22/12/2026 09:12', {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(rows().getAllByRole('button', { name: 'Tải' }).length).toBeGreaterThan(0);
  });

  it('Tải fetches the file through the api and saves it, with no link to the file store', async () => {
    jobs = [job({ status: 'ready', expires_at: '2026-12-22T09:12:00+07:00' })];
    const fetched: string[] = [];
    server.use(
      http.get('*/v1/exports/:id/file', ({ request }) => {
        fetched.push(new URL(request.url).pathname);
        return new HttpResponse(new Blob(['xlsx bytes']), {
          headers: { 'Content-Type': 'application/octet-stream' },
        });
      }),
    );
    const saved: string[] = [];
    Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(this.download);
    });
    render(<Files message={turn()} />);
    const ready = (await screen.findByText(/^Sẵn sàng/)).closest('li') as HTMLElement;
    fireEvent.click(within(ready).getByRole('button', { name: 'Tải' }));
    await vi.waitFor(() => expect(saved).toEqual(['xuat-ket-qua-export-1.xlsx']));
    expect(fetched).toEqual(['/v1/exports/export-1/file']);
    click.mockRestore();
    Reflect.deleteProperty(URL, 'createObjectURL');
    Reflect.deleteProperty(URL, 'revokeObjectURL');
  });

  it('lists the report, the Excel and the CSV of the data; no CSV row without a data block', async () => {
    render(<Files message={turn()} />);
    expect(await screen.findByText('Báo cáo · Doanh thu theo quý')).toBeInTheDocument();
    expect(rows().getByRole('link', { name: 'Tải PDF' })).toHaveAttribute(
      'href',
      '/analyst/artifact/answer-1?print=1',
    );
    expect(rows().getByText('Excel của câu trả lời')).toBeInTheDocument();
    expect(rows().getByText('CSV · Doanh thu theo quý')).toBeInTheDocument();
  });

  it('a turn without data blocks has no CSV row and no Excel', () => {
    render(<Files message={turn({ evidence: undefined })} />);
    expect(screen.queryByText(/^CSV ·/)).toBeNull();
    expect(screen.queryByText('Excel của câu trả lời')).toBeNull();
    expect(screen.getByText('Báo cáo · Doanh thu theo quý')).toBeInTheDocument();
  });

  it('names the report of a /report turn by its subject, not the instruction it was sent with', () => {
    render(
      <Files message={turn({ questionText: commandPrompt('report', 'Doanh thu theo quý') })} />,
    );
    expect(rows().getByText('Báo cáo · Doanh thu theo quý')).toBeInTheDocument();
  });

  it("Tạo tệp asks the server for the answer's Excel", async () => {
    const created: unknown[] = [];
    server.use(
      http.post('*/v1/answers/:id/exports', async ({ request }) => {
        created.push(await request.json());
        jobs = [job({ status: 'queued' })];
        return HttpResponse.json({ id: 'export-1', status: 'queued' }, { status: 202 });
      }),
    );
    render(<Files message={turn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo tệp' }));
    expect(await screen.findByText('Đang tạo')).toBeInTheDocument();
    expect(created).toEqual([{ format: 'xlsx', include_detail_rows: false }]);
  });
});
