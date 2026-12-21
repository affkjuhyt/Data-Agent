import { createContext, useCallback, useContext, useState } from 'react';

/*
 * The "Cách làm" panel's state (docs/design/ui.md §5.7), owned by AskDataPage: which turn, which
 * tab, which item to scroll to, open or not. Every way in calls `show` (Mediator): the blocks of
 * an answer reach it through TurnPanelOpener, bound to their turn by AssistantTurn.
 */

export type PanelTab = 'steps' | 'data' | 'sources' | 'files';

/** Opens the panel on this turn: a tab and, for Dữ liệu a query_run_id, for Nguồn a citation [n]. */
type OpenPanel = (tab: PanelTab, focus?: string) => void;

export const TurnPanelOpener = createContext<OpenPanel | null>(null);
export const useOpenTurnPanel = () => useContext(TurnPanelOpener);

const STORED = 'ask.turnPanel';

/** Left open, it opens again only where it sits beside the chat: below 1280px it would float
 *  over the answer, so there it opens only when someone opens it. */
function storedOpen() {
  try {
    return (
      localStorage.getItem(STORED) === 'open' && window.matchMedia('(min-width: 1280px)').matches
    );
  } catch {
    return false;
  }
}

function store(open: boolean) {
  try {
    localStorage.setItem(STORED, open ? 'open' : 'closed');
  } catch {
    // Storage refused (private mode): the choice lasts this page only.
  }
}

interface View {
  /** null: the latest turn. */
  turnId: string | null;
  tab: PanelTab;
  focus?: string;
}

export function useTurnPanel(latestTurnId: string | undefined) {
  // Closed the first time; afterwards as this browser left it (owner, 20/12).
  const [open, setOpen] = useState(storedOpen);
  const [view, setView] = useState<View>({ turnId: null, tab: 'steps' });
  // A new turn takes the panel with it, on its live steps.
  const [latest, setLatest] = useState(latestTurnId);
  if (latest !== latestTurnId) {
    setLatest(latestTurnId);
    setView({ turnId: null, tab: 'steps' });
  }

  const show = useCallback((turnId: string | null, tab: PanelTab, focus?: string) => {
    setView({ turnId, tab, focus });
    setOpen(true);
    store(true);
  }, []);
  const close = useCallback(() => {
    setOpen(false);
    store(false);
  }, []);

  return {
    open,
    turnId: view.turnId ?? latestTurnId,
    tab: view.tab,
    focus: view.focus,
    show,
    close,
  };
}
