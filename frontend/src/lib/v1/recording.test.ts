import { describe, expect, it } from 'vitest';
import { recordingOf } from './documents';

// DA-15: a transcribed recording drawn in the recording viewer from its timed segments.
describe('recordingOf', () => {
  const segments = [
    { time_from_ms: 1200, time_to_ms: 4800, text: 'Mở đầu cuộc họp.' },
    { time_from_ms: 90_000, time_to_ms: 99_500, text: 'Doanh thu Pacific tăng.' },
  ];

  it('reads lines at their second, the length from the last segment', () => {
    const call = recordingOf({ title: '', file_name: 'giao-ban.mp3' }, segments, 'blob:x');
    expect(call.title).toBe('giao-ban.mp3');
    expect(call.duration_s).toBe(100);
    expect(call.transcript.map((l) => [l.at_s, l.text, l.speaker])).toEqual([
      [1.2, 'Mở đầu cuộc họp.', ''],
      [90, 'Doanh thu Pacific tăng.', ''],
    ]);
    expect(call.audio_url).toBe('blob:x');
    expect(call.agent_note).toContain('máy chuyển từ âm thanh');
  });

  it('draws speech as full bars and silence as low ones', () => {
    const call = recordingOf({ title: 'Họp', file_name: 'h.mp3' }, segments, null);
    expect(call.waveform).toHaveLength(80);
    expect(call.waveform[0]).toBe(1);
    expect(call.waveform[40]).toBe(0.15);
    expect(call.waveform[75]).toBe(1);
  });
});
