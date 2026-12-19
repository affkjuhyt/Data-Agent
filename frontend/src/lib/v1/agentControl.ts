import { api, ok, okAs, type Page } from './client';
import type { components } from './schema';
import type { AgentDef } from './types';

type Schemas = components['schemas'];

/*
 * Locking an agent stops every run and trigger of the agent and hands its open HITL requests to
 * the owner; the agent is then `locked`, with the reason in paused_reason, and unlocking restores
 * the status it had. The API requires a reason; the confirmation dialog currently supplies the standard
 * UI reason because it does not collect a separate free-text explanation.
 */
export const lockAgent = async (id: string) =>
  okAs<AgentDef>(
    api.POST('/v1/agents/{id}:lock', {
      params: { path: { id } },
      body: {
        reason: 'Khoá theo yêu cầu của người dùng.',
      },
    }),
  );

export const unlockAgent = async (id: string) =>
  okAs<AgentDef>(api.POST('/v1/agents/{id}:unlock', { params: { path: { id } } }));

export const isLocked = (agent: AgentDef) => agent.status === 'locked';

/** Name and monthly budget only; the goal changes by a new config version. If-Match is the client's. */
export const patchAgent = async (id: string, body: Schemas['AgentPatch']) =>
  ok<Schemas['AgentView']>(api.PATCH('/v1/agents/{id}', { params: { path: { id } }, body }));

/** A 409 names what still depends on the agent (a run, a deployment, a caller); callers show it. */
export const retireAgent = async (id: string) =>
  okAs<AgentDef>(
    api.POST('/v1/agents/{id}:retire', {
      params: { path: { id } },
      body: { reason: 'Cho nghỉ hưu theo yêu cầu của người dùng.' },
    }),
  );

export const listDeployments = async (agentId: string) =>
  ok<Page<Schemas['DeploymentView']>>(
    api.GET('/v1/deployments', { params: { query: { agent_id: agentId, page_size: 500 } } }),
  );

export const rollbackDeployment = async (id: string, reason: string) =>
  ok<Schemas['DeploymentView']>(
    api.POST('/v1/deployments/{id}:rollback', { params: { path: { id } }, body: { reason } }),
  );

/** 202 with the eval run's id; Agent Review reads the run from there. */
export const startEvalRun = async (id: string, configVersion: number) =>
  ok<Schemas['RunAccepted']>(
    api.POST('/v1/agents/{id}/eval-runs', {
      params: { path: { id } },
      body: { config_version: configVersion },
    }),
  );
