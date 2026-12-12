/** A stale plan edit (AC-01-03-04): the screen loads the version the server names. */

export interface PlanProblem {
  status: number;
  code?: string;
  detail?: string;
  errors?: Array<{ field?: string; message?: string }>;
}

export interface PlanReload {
  reload: true;
  version: number;
  detail: string;
}

export function planConflict(problem: PlanProblem): PlanReload | null {
  if (problem.status !== 409 || problem.code !== 'conflict') return null;
  const raw = problem.errors?.find((error) => error.field === 'version')?.message;
  const version = Number(raw);
  if (!Number.isInteger(version)) return null;
  return {
    reload: true,
    version,
    detail: problem.detail ?? 'Hãy tải plan mới nhất.',
  };
}
