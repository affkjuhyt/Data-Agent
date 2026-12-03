import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CalibrationChart } from './ScoresTab';
import type { Band } from '../../lib/vault/calibration';

const bands: Band[] = [
  { label: '50–59%', count: 0, correct: 0, meanConfidence: null, hitRate: null },
  { label: '80–89%', count: 4, correct: 2, meanConfidence: 0.85, hitRate: 0.5 },
];

describe('CalibrationChart', () => {
  it('draws the confidence curve and the ideal diagonal with Recharts', () => {
    const { container } = render(<CalibrationChart bands={bands} />);
    const figure = screen.getByRole('figure', {
      name: 'Biểu đồ tỷ lệ đúng theo mức tự tin; đường chéo là hiệu chỉnh lý tưởng',
    });
    expect(figure.querySelector('.recharts-wrapper')).not.toBeNull();
    expect(container.querySelector('[stroke-dasharray]')).not.toBeNull();
    expect(container.querySelector('.recharts-scatter-symbol, .recharts-symbols')).not.toBeNull();
  });
});
