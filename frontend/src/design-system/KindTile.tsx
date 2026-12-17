import {
  Bot,
  Box,
  Database,
  FileText,
  ShieldCheck,
  Table2,
  Workflow,
  type LucideIcon,
} from 'lucide-react';
import { cn } from '../lib/utils';

export type ObjectKind =
  | 'source'
  | 'dataset'
  | 'pipeline'
  | 'model'
  | 'quality'
  | 'document'
  | 'agent';

const KIND: Record<ObjectKind, { icon: LucideIcon; tone: string }> = {
  source: { icon: Database, tone: 'text-kind-source-ink bg-kind-source/12' },
  dataset: { icon: Table2, tone: 'text-kind-dataset-ink bg-kind-dataset/12' },
  pipeline: { icon: Workflow, tone: 'text-kind-pipeline-ink bg-kind-pipeline/12' },
  model: { icon: Box, tone: 'text-kind-model-ink bg-kind-model/12' },
  quality: { icon: ShieldCheck, tone: 'text-kind-quality-ink bg-kind-quality/12' },
  document: { icon: FileText, tone: 'text-kind-document-ink bg-kind-document/12' },
  agent: { icon: Bot, tone: 'text-kind-agent-ink bg-kind-agent/12' },
};

/** The icon a kind's tile carries, for drawings made outside the DOM (an exported file). */
export const kindIcon = (kind: ObjectKind): LucideIcon => KIND[kind].icon;

/** The tile that says what kind of object a page or a node is (the palette's only job here). */
export function KindTile({ kind, size = 'sm' }: { kind: ObjectKind; size?: 'sm' | 'lg' }) {
  const { icon: KindIcon, tone } = KIND[kind];
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-md',
        size === 'lg' ? 'size-10' : 'size-7',
        tone,
      )}
    >
      <KindIcon className={size === 'lg' ? 'size-5' : 'size-4'} strokeWidth={1.5} />
    </span>
  );
}
