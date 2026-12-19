import { useInfiniteQuery } from '@tanstack/react-query';
import { useCallback } from 'react';
import { useToast } from '../../../design-system/Toast';
import { currentDataSpace } from '../../../lib/v1/client';
import {
  deleteConversation,
  listConversations,
  restoreConversation,
  updateConversation,
  type ConversationListParams,
} from '../../../lib/v1/questions';
import { queryClient } from '../../../lib/v1/queryClient';
import { useV1Mutation } from '../../../lib/v1/useV1';

type ConversationFilter = Pick<
  ConversationListParams,
  'q' | 'pinned' | 'state' | 'channel' | 'from' | 'to'
>;

const RUNNING_POLL_MS = 10_000;
const DEFAULT_PAGE_SIZE = 30;

export function useConversations(filter: ConversationFilter, options?: { pageSize?: number }) {
  const pageSize = options?.pageSize ?? DEFAULT_PAGE_SIZE;
  const query = useInfiniteQuery(
    {
      queryKey: ['v1', currentDataSpace(), 'conversations', filter],
      queryFn: ({ pageParam }) => listConversations({ ...filter, pageSize, pageToken: pageParam }),
      initialPageParam: '',
      getNextPageParam: (last) => last.next_page_token || undefined,
      refetchOnWindowFocus: true,
      refetchInterval: (q) =>
        q.state.data?.pages.some((page) => page.items.some((row) => row.running))
          ? RUNNING_POLL_MS
          : false,
    },
    queryClient,
  );
  const { fetchNextPage, refetch, hasNextPage, isFetchingNextPage } = query;
  const loadMore = useCallback(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [fetchNextPage, hasNextPage, isFetchingNextPage]);
  const reload = useCallback(() => void refetch(), [refetch]);
  return {
    rows: query.data?.pages.flatMap((page) => page.items) ?? [],
    firstLoad: query.isPending,
    loadingMore: isFetchingNextPage,
    error: query.error ?? undefined,
    hasMore: hasNextPage,
    loadMore,
    reload,
  };
}

export function useConversationActions() {
  const toast = useToast();
  const invalidates = [['conversations']];
  const rename = useV1Mutation(
    ({ id, title }: { id: string; title: string }) => updateConversation(id, { title }),
    { invalidates },
  );
  const setPinned = useV1Mutation(
    ({ id, pinned }: { id: string; pinned: boolean }) => updateConversation(id, { pinned }),
    { invalidates },
  );
  const restore = useV1Mutation((id: string) => restoreConversation(id), { invalidates });
  const remove = useV1Mutation((id: string) => deleteConversation(id), {
    invalidates,
    onSuccess: (_, id) =>
      toast({
        tone: 'success',
        message: 'Đã xoá',
        action: { label: 'Hoàn tác', onClick: () => restore.run(id) },
      }),
  });
  return {
    rename: (id: string, title: string) => rename.run({ id, title }),
    setPinned: (id: string, pinned: boolean) => setPinned.run({ id, pinned }),
    remove: remove.run,
    restore: restore.run,
    error: remove.error ?? restore.error ?? rename.error ?? setPinned.error,
  };
}
