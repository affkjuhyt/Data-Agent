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
/** As qa/conversations.py: a longer title is refused with 422. */
export const TITLE_MAX = 200;

export function useConversations(filter: ConversationFilter, options?: { pageSize?: number }) {
  const pageSize = options?.pageSize ?? DEFAULT_PAGE_SIZE;
  const query = useInfiniteQuery(
    {
      queryKey: ['v1', currentDataSpace(), 'conversations', filter, pageSize],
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

/** Each action says in a toast when the api refuses it; `restore` resolves to whether it landed. */
export function useConversationActions(options?: { onDeleted?: (id: string) => void }) {
  const toast = useToast();
  const invalidates = [['conversations']];
  const failed = (what: string) => (error: Error) =>
    toast({ tone: 'error', message: `${what}: ${error.message}` });
  const rename = useV1Mutation(
    ({ id, title }: { id: string; title: string }) => updateConversation(id, { title }),
    { invalidates, onError: failed('Không đổi được tên') },
  );
  const setPinned = useV1Mutation(
    ({ id, pinned }: { id: string; pinned: boolean }) => updateConversation(id, { pinned }),
    {
      invalidates,
      onError: (error, { pinned }) =>
        failed(pinned ? 'Không ghim được' : 'Không bỏ ghim được')(error),
    },
  );
  const restore = useV1Mutation((id: string) => restoreConversation(id), {
    invalidates,
    onError: failed('Không khôi phục được'),
  });
  const remove = useV1Mutation((id: string) => deleteConversation(id), {
    invalidates,
    onError: failed('Không xoá được'),
    onSuccess: (_, id) => {
      options?.onDeleted?.(id);
      toast({
        tone: 'success',
        message: 'Đã xoá',
        action: { label: 'Hoàn tác', onClick: () => restore.run(id) },
      });
    },
  });
  return {
    rename: (id: string, title: string) => rename.run({ id, title }),
    setPinned: (id: string, pinned: boolean) => setPinned.run({ id, pinned }),
    remove: remove.run,
    restore: (id: string): Promise<boolean> =>
      restore.runAsync(id).then(
        () => true,
        () => false,
      ),
  };
}
