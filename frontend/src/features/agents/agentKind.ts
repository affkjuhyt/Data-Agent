import type { AgentDef } from '../../lib/v1/types';

/** The kind of work an agent does; fixed at create (changing it could break a tool's restriction). */
export type AgentKind = AgentDef['kind'];

export const KIND_LABEL: Record<AgentKind, string> = {
  analysis: 'Phân tích',
  monitor: 'Giám sát',
  report: 'Báo cáo',
  reconcile: 'Đối soát',
  data_prep: 'Chuẩn bị dữ liệu',
  data_quality: 'Chất lượng dữ liệu',
  document: 'Tài liệu',
  custom: 'Tuỳ chỉnh',
};

export const AGENT_KINDS = Object.keys(KIND_LABEL) as AgentKind[];
