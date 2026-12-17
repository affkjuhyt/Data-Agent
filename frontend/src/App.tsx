import React from 'react';
import { AppStateProvider, useAppState } from './AppStateContext';
import { AppShell } from './components/shell/AppShell';
import type { AreaId } from './components/shell/areas';
import { useForbiddenToast } from './features/auth/useForbiddenToast';
import { FirstRunGate } from './features/onboarding/FirstRunGate';
import { EmptyState } from './design-system/EmptyState';
import { ToastProvider } from './design-system/Toast';
import { SkeletonRows } from './design-system/SkeletonRow';
import { useDelayedFlag } from './design-system/useDelayedFlag';
import { screenOf, SINGLE_SCREEN } from './routes';
import { PageBoundary } from './design-system/ErrorBoundaries';
import { firstPageOf, viewerOf } from './constants';
import { useCapabilities } from './components/shell/useCapabilities';

/* Under 300 ms nothing shows (no flash); after that a skeleton in the page's place. */
const RouteLoading = () => {
  const show = useDelayedFlag(true);
  return show ? (
    <div className="px-da-3xl py-da-2xl">
      <SkeletonRows label="Đang tải màn hình…" />
    </div>
  ) : null;
};

/* Needs the toast context, so it sits inside ToastProvider. */
function ForbiddenToasts() {
  useForbiddenToast();
  return null;
}

function AppContent() {
  const { activeModule, subTab } = useAppState();
  const area = activeModule as AreaId;
  const viewer = viewerOf(useCapabilities());

  // Identity is never sent from the client: the bearer token goes to Kong, which
  // injects the authoritative X-* identity headers the backend trusts.

  const renderView = () => {
    const page =
      subTab[area] ?? firstPageOf(area, viewer.surface, viewer.capabilities) ?? SINGLE_SCREEN;
    const entry = screenOf(area, page);

    if (!entry) {
      return (
        <div className="px-da-3xl py-da-2xl">
          <EmptyState
            icon="alert"
            title="Không có màn hình này"
            description="Đường dẫn này không còn dùng. Chọn một app ở cột bên trái."
          />
        </div>
      );
    }
    // A page that throws while rendering shows its own failure; the shell stays (ErrorBoundaries).
    return (
      <PageBoundary resetKeys={[area, page]}>
        <React.Suspense fallback={<RouteLoading />}>{entry.render()}</React.Suspense>
      </PageBoundary>
    );
  };

  return (
    <ToastProvider>
      <ForbiddenToasts />
      <FirstRunGate>
        {(spaceId) => <AppShell initialSpaceId={spaceId}>{renderView()}</AppShell>}
      </FirstRunGate>
    </ToastProvider>
  );
}

export default function App() {
  return (
    <AppStateProvider>
      <AppContent />
    </AppStateProvider>
  );
}
