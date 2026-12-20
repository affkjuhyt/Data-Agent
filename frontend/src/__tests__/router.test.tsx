/**
 * The router (router.tsx) under useAppState(): URLs are /<area>/<page>/<id> with the page
 * lowercased, and navigate()
 * is a history entry that Back undoes.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createMemoryHistory, RouterProvider, useRouterState } from '@tanstack/react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AppHosts } from '../appHosts';
import { AppStateProvider, useAppState } from '../AppStateContext';
import { SideRail } from '../components/shell/SideRail';
import { createAppRouter } from '../router';

vi.mock('../lib/AuthProvider', () => ({ useAuth: () => ({ user: null, me: null }) }));

function Where() {
  const { activeModule, subTab, routeId, navigate } = useAppState();
  return (
    <div>
      <output aria-label="where">
        {[activeModule, subTab[activeModule] ?? '', routeId ?? ''].join('|')}
      </output>
      <button onClick={() => navigate('admin', 'DATA_SPACES', 'ds-1')}>open</button>
    </div>
  );
}

const Layout = () => (
  <AppStateProvider>
    <Where />
  </AppStateProvider>
);

const at = (path: string) => {
  const router = createAppRouter({
    history: createMemoryHistory({ initialEntries: [path] }),
    layout: Layout,
  });
  render(<RouterProvider router={router} />);
  return router;
};

const hosts: AppHosts = {
  root: 'x.com',
  agents: 'agents.x.com',
  data: 'data.x.com',
  analyst: 'analyst.x.com',
  admin: 'admin.x.com',
};

function Path() {
  return (
    <output aria-label="path">{useRouterState({ select: (s) => s.location.pathname })}</output>
  );
}

const onHost = (hostname: string, path: string, appHosts: AppHosts | null = hosts) => {
  const router = createAppRouter({
    history: createMemoryHistory({ initialEntries: [path] }),
    layout: Path,
    hosts: appHosts,
    hostname,
  });
  render(<RouterProvider router={router} />);
  return router;
};

const shown = () => screen.getByRole('status', { name: 'path' }).textContent;

const where = () => screen.getByRole('status', { name: 'where' }).textContent;

afterEach(() => {
  window.history.replaceState(null, '', '/');
  vi.unstubAllGlobals();
});

describe('router', () => {
  it('lands on Hỏi', async () => {
    const router = at('/');
    await waitFor(() => expect(router.state.location.pathname).toBe('/analyst/ask'));
    expect(where()).toBe('analyst|ASK|');
  });

  it('reads the area, the page and the record from the path', async () => {
    at('/admin/data_spaces/a0000000-0000-0000-0000-000000000a01');
    await waitFor(() =>
      expect(where()).toBe('admin|DATA_SPACES|a0000000-0000-0000-0000-000000000a01'),
    );
  });

  it('lowercases a page', async () => {
    const upper = at('/admin/DATA_SPACES/ds-1');
    await waitFor(() => expect(upper.state.location.pathname).toBe('/admin/data_spaces/ds-1'));
  });

  it('redirects the legacy analysis area to analyst, keeping the query', async () => {
    window.history.replaceState(null, '', '/analysis/ask?x=1');
    const router = at('/analysis/ask?x=1');
    await waitFor(() => expect(router.state.location.pathname).toBe('/analyst/ask'));
    expect(router.state.location.href).toBe('/analyst/ask?x=1');
  });

  it('redirects a legacy analysis record', async () => {
    const router = at('/analysis/alerts/3');
    await waitFor(() => expect(router.state.location.pathname).toBe('/analyst/alerts/3'));
  });

  it.each([
    ['/needs-you?space=s', '/home?space=s&inbox=open'],
    ['/needs-you/conflict/7', '/home?request=7'],
    ['/needs-you/proposal/9', '/home/request/9'],
  ])('redirects the legacy %s to %s', async (from, to) => {
    const router = at(from);
    await waitFor(() => expect(router.state.location.href).toBe(to));
  });

  it('navigates as a history entry that Back undoes', async () => {
    const router = at('/home');
    await waitFor(() => expect(where()).toBe('home||'));
    fireEvent.click(screen.getByRole('button', { name: 'open' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/data_spaces/ds-1'));
    expect(where()).toBe('admin|DATA_SPACES|ds-1');
    act(() => router.history.back());
    await waitFor(() => expect(where()).toBe('home||'));
  });

  it('leaves the fragment Keycloak comes back with for keycloak-js to read', () => {
    window.history.replaceState(null, '', '/#state=s-1&session_state=x&code=c-1');
    createAppRouter({ history: createMemoryHistory({ initialEntries: ['/'] }), layout: Layout });
    expect(window.location.hash).toBe('#state=s-1&session_state=x&code=c-1');
    expect(window.location.pathname).toBe('/');
  });

  it("makes the area rail real links: a click stays in the app, Ctrl-click is the browser's", async () => {
    const Rail = () => (
      <AppStateProvider>
        <Where />
        <SideRail
          label="Quản trị"
          area="admin"
          active="USERS"
          groups={[
            {
              label: 'Người & quyền',
              items: [
                { id: 'USERS', label: 'Người dùng' },
                { id: 'DATA_SPACES', label: 'Data Space' },
              ],
            },
          ]}
        />
      </AppStateProvider>
    );
    const router = createAppRouter({
      history: createMemoryHistory({ initialEntries: ['/admin/users'] }),
      layout: Rail,
    });
    render(<RouterProvider router={router} />);
    const link = await screen.findByRole('link', { name: 'Data Space' });
    expect(link).toHaveAttribute('href', '/admin/data_spaces');
    expect(screen.getByRole('link', { name: 'Người dùng' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    fireEvent.click(link, { ctrlKey: true });
    expect(router.state.location.pathname).toBe('/admin/users');
    fireEvent.click(link);
    await waitFor(() => expect(where()).toBe('admin|DATA_SPACES|'));
  });
});

describe('router on app hosts', () => {
  it('reads a path on an app host as a page of that app', async () => {
    const router = onHost('agents.x.com', '/run/1');
    await waitFor(() => expect(shown()).toBe('/agents/run/1'));
    expect(router.history.location.pathname).toBe('/run/1');
  });

  it("opens an app host's root on the first item of its sidebar", async () => {
    const router = onHost('agents.x.com', '/');
    await waitFor(() => expect(shown()).toBe('/agents/team'));
    expect(router.history.location.pathname).toBe('/team');
  });

  it('lowercases a page on an app host, keeping the query', async () => {
    const router = onHost('agents.x.com', '/RUN/1?code=a&state=b');
    await waitFor(() => expect(router.history.location.pathname).toBe('/run/1'));
    expect(router.history.location.search).toBe('?code=a&state=b');
    expect(shown()).toBe('/agents/run/1');
  });

  it("strips the app's own prefix from a path on its host", async () => {
    const router = onHost('agents.x.com', '/agents/run/1');
    await waitFor(() => expect(router.history.location.pathname).toBe('/run/1'));
    expect(shown()).toBe('/agents/run/1');
  });

  it('redirects the legacy analysis prefix on the analyst host', async () => {
    const router = onHost('analyst.x.com', '/analysis/alerts/3');
    await waitFor(() => expect(router.history.location.pathname).toBe('/alerts/3'));
    expect(shown()).toBe('/analyst/alerts/3');
  });

  it('opens Trang chủ at the root host', async () => {
    const router = onHost('x.com', '/');
    await waitFor(() => expect(router.history.location.pathname).toBe('/home'));
  });

  it("sends a root-host path of another app's area to that app's host", async () => {
    const replace = vi.fn();
    vi.stubGlobal('location', { ...window.location, replace });
    onHost('x.com', '/agents/run/7?space=aw');
    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith('https://agents.x.com/run/7?space=aw'),
    );
    // The other app's page must not mount on the root host and call the api there.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole('status', { name: 'path' })).toBeNull();
  });

  it('sends an old four-segment policy link on the root host to the admin host', async () => {
    const replace = vi.fn();
    vi.stubGlobal('location', { ...window.location, replace });
    onHost('x.com', '/admin/access/policies/5');
    await waitFor(() => expect(replace).toHaveBeenCalledWith('https://admin.x.com/policies/5'));
  });

  it.each([
    ['/admin/access/policies/5', '/admin/policies/5'],
    ['/admin/access/policies', '/admin/policies'],
    ['/data/datasets/5', '/data/table/5'],
  ])('opens the old link %s as %s without a host table', async (path, want) => {
    const router = onHost('localhost', path, null);
    await waitFor(() => expect(router.history.location.pathname).toBe(want));
  });

  it('opens the old policy link on the admin host', async () => {
    const router = onHost('admin.x.com', '/access/policies/5');
    await waitFor(() => expect(router.history.location.pathname).toBe('/policies/5'));
  });

  it('keeps a page taken from the URL one segment when it lowercases it', async () => {
    const router = onHost('agents.x.com', '/%2F%2FEVIL.com');
    await waitFor(() => expect(router.history.location.pathname).toBe('/%2F%2Fevil.com'));
  });

  it('keeps the landing at / without a host table', async () => {
    const router = onHost('localhost', '/', null);
    await waitFor(() => expect(router.history.location.pathname).toBe('/analyst/ask'));
  });
});
