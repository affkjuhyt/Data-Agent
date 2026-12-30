/** Step 5 says which tables bring access policies with them into the Data Spaces they are put in. */
import { render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, expect, it } from 'vitest';
import { createHandlers } from '../../mocks/handlers';
import { AssignTables } from './AssignTables';

const policy = (id: string, status: string, dataset_ids: string[]) => ({
  id,
  type: 'access',
  name: id,
  kind: 'mask',
  status,
  dataset_ids,
});
const server = setupServer(
  http.get('*/v1/policies', () =>
    HttpResponse.json([
      policy('a', 'active', ['customers', 'customers-copy']),
      policy('b', 'active', ['customers']),
      policy('c', 'draft', ['customers']),
    ]),
  ),
  ...createHandlers(),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

it('counts the active policies that follow each table', async () => {
  const table = (dataset_id: string) => ({ name: `shop.${dataset_id}`, dataset_id });
  render(
    <AssignTables
      tables={[table('customers'), table('orders')] as never}
      mode="federated"
      assign={{}}
      setAssign={() => {}}
      schedule={{ schema_scan: 'daily_0200', profiling: 'weekly_sun_0300' }}
      setSchedule={() => {}}
      load={{} as never}
      setLoad={() => {}}
      cursorColumns={{}}
      needsMask={false}
      maskConfirmed={false}
      setMaskConfirmed={() => {}}
    />,
  );
  expect(await screen.findByText('2 chính sách đi theo bảng này')).toBeInTheDocument();
  expect(screen.getAllByText(/chính sách đi theo bảng này/)).toHaveLength(1);
});
