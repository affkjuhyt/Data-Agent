import { api, ok, type Page } from '../../lib/v1/client';
import type { TileComment, TileTask } from '../../lib/v1/sessions';

/**
 * A comment as the notebook draws it. `tileChanged` is the "ô đã thay đổi" label
 * (AC-02-05-06): the tile was saved again after the comment.
 */
export interface ThreadComment extends TileComment {
  tileChanged: boolean;
}

type CommentWire = {
  id: string;
  tile_id?: string | null;
  author?: TileComment['author'];
  author_name?: string | null;
  body: string;
  created_at: string;
  assignee_id?: string | null;
  assignee_name?: string | null;
  due_at?: string | null;
  tile_changed?: boolean;
};

const person = (name: string | null | undefined): TileComment['author'] => ({
  kind: 'person',
  name: name ?? 'Người dùng',
});

/**
 * Session parameters the tile does not list as dimensions do not apply (AC-02-01-04).
 * A tile that does not say which dimensions it takes is left alone.
 */
export function filterSkipped(spec: unknown, params: { name: string }[]): boolean {
  if (typeof spec !== 'object' || spec === null || !('dimensions' in spec)) return false;
  const dims = (spec as { dimensions?: unknown }).dimensions;
  if (!Array.isArray(dims)) return false;
  const have = new Set(dims.map((d) => String(d).toLocaleLowerCase('vi-VN')));
  return params.some((p) => p.name !== '' && !have.has(p.name.toLocaleLowerCase('vi-VN')));
}

export async function loadTileThread(
  tileId: string,
): Promise<{ items: ThreadComment[]; tasks: TileTask[] }> {
  const raw = (await ok(
    api.GET('/v1/tiles/{id}/comments', {
      params: { path: { id: tileId }, query: { page_size: 100 } },
    }),
  )) as Page<CommentWire> & { tasks?: TileTask[] };
  if (Array.isArray(raw.tasks)) {
    return {
      items: (raw.items ?? []).map((comment) => ({
        id: comment.id,
        tile_id: comment.tile_id ?? tileId,
        author: comment.author ?? person(comment.author_name),
        body: comment.body,
        created_at: comment.created_at,
        tileChanged: comment.tile_changed === true,
      })),
      tasks: raw.tasks,
    };
  }
  const items = (raw.items ?? []).map((comment) => ({
    id: comment.id,
    tile_id: comment.tile_id ?? tileId,
    author: person(comment.author_name),
    body: comment.body,
    created_at: comment.created_at,
    tileChanged: comment.tile_changed === true,
  }));
  const tasks = (raw.items ?? [])
    .filter((comment) => comment.assignee_id && comment.due_at)
    .map((comment) => ({
      id: comment.id,
      tile_id: comment.tile_id ?? tileId,
      title: comment.body,
      assignee_name: comment.assignee_name ?? 'Người được giao',
      due_at: comment.due_at as string,
    }));
  return { items, tasks };
}
