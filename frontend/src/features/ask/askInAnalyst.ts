import type { useAppState } from '../../AppStateContext';

type Navigate = ReturnType<typeof useAppState>['navigate'];

/**
 * Hands a question to Hỏi đáp, which asks ?q= once on arrival (AskDataPage); the query crosses to
 * the analyst host with the page. `session` puts the conversation in that investigation session.
 */
export const askInAnalyst = (navigate: Navigate, question: string, session?: string) =>
  navigate('analyst', 'ASK', undefined, {
    query: session ? { q: question, session } : { q: question },
  });
