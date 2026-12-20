import { Card } from '../../design-system/Card';
import type { Onboarding } from '../../lib/v1/explore';

/** First-run steps, shown only while the server still has the viewer's onboarding pending. */
export function OnboardingProgress({ onboarding }: { onboarding: Onboarding | undefined }) {
  if (onboarding?.state !== 'pending') return null;
  const done = onboarding.steps.filter((step) => step.state === 'done').length;
  return (
    <Card title={`Làm quen: ${done}/${onboarding.steps.length} bước`}>
      <ol className="m-0 flex list-none flex-col gap-da-xs p-0 da-body-small">
        {onboarding.steps.map((step) => (
          <li
            key={step.key}
            className={step.state === 'todo' ? 'text-muted-foreground' : 'text-foreground'}
          >
            {step.state === 'done' ? '✓' : step.state === 'current' ? '→' : '○'} {step.label}
          </li>
        ))}
      </ol>
    </Card>
  );
}
