import { api, ok } from './client';
import type { components } from './schema';

type Schemas = components['schemas'];

export const listAgentTemplates = (
  query: { q?: string; source?: 'builtin' | 'org'; page_token?: string } = {},
) => ok<Schemas['TemplatePage']>(api.GET('/v1/agent-templates', { params: { query } }));

export const getAgentTemplate = (id: string) =>
  ok<Schemas['TemplateView']>(api.GET('/v1/agent-templates/{id}', { params: { path: { id } } }));

export const saveAsTemplate = (agentId: string, body: Schemas['TemplateSave']) =>
  ok<Schemas['TemplateView']>(
    api.POST('/v1/agents/{id}:save-as-template', { params: { path: { id: agentId } }, body }),
  );

/** If-Match comes from the client, as for every PATCH. */
export const renameTemplate = (id: string, body: Schemas['TemplatePatch']) =>
  ok<Schemas['TemplateView']>(
    api.PATCH('/v1/agent-templates/{id}', { params: { path: { id } }, body }),
  );

export const deleteTemplate = (id: string) =>
  ok<void>(api.DELETE('/v1/agent-templates/{id}', { params: { path: { id } } }));

/**
 * Skills the caller cannot see come back by id only (`skipped_skills`, a draft's `out_of_scope`,
 * a template's invisible `skills`), so the screens count them and never name them.
 */
export const unusableSkillsText = (count: number) =>
  `${count} kỹ năng không dùng được ở Data Space này`;

/** The copy keeps the config; `skipped_skills` lists by id those the Data Space does not let it use. */
export const copyAgent = (agentId: string, body: Schemas['AgentCopy']) =>
  ok<Schemas['AgentCreated']>(
    api.POST('/v1/agents/{id}:copy', { params: { path: { id: agentId } }, body }),
  );
