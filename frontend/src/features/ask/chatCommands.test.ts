import { describe, expect, it } from 'vitest';
import { commandHelp, commandPrompt, commandSubject, parseChatInput } from './chatCommands';

describe('chat commands', () => {
  it('parses a command and preserves its free-form argument', () => {
    expect(parseChatInput('/chart doanh thu theo tháng')).toMatchObject({
      command: { name: 'chart' },
      argument: 'doanh thu theo tháng',
    });
  });

  it('leaves normal questions untouched', () => {
    expect(parseChatInput('Doanh thu theo vùng')).toEqual({
      command: null,
      argument: 'Doanh thu theo vùng',
    });
  });

  it('turns supported modes into explicit agent prompts', () => {
    expect(commandPrompt('sql', 'doanh thu 2026')).toContain('hiển thị SQL đã chạy');
    expect(commandPrompt('forecast', 'DOANH_THU_INTERNET 3 tháng')).toContain('Dự báo');
  });

  it('asks /report for a report in five titled sections, in order', () => {
    const prompt = commandPrompt('report', 'doanh thu 2026');
    const sections = ['Tóm tắt', 'Kết quả chính', 'Phân tích', 'Lưu ý và giới hạn', 'Đề xuất'];
    expect(prompt).toContain('##');
    const at = sections.map((title) => prompt.indexOf(title));
    expect(at.every((i) => i >= 0)).toBe(true);
    expect([...at].sort((x, y) => x - y)).toEqual(at);
    expect(prompt.endsWith(': doanh thu 2026')).toBe(true);
  });

  it("titles a command's question by its subject, and leaves a plain question as asked", () => {
    expect(commandSubject(commandPrompt('report', 'doanh thu 2026'))).toBe('doanh thu 2026');
    expect(commandSubject(commandPrompt('forecast', 'DOANH_THU 3 tháng'))).toBe(
      'DOANH_THU 3 tháng',
    );
    expect(commandSubject('Dự báo doanh thu quý tới')).toBe('Dự báo doanh thu quý tới');
  });

  it('provides a discoverable help message', () => {
    expect(commandHelp()).toContain('/chart');
    expect(commandHelp()).toContain('/forecast');
    expect(commandHelp()).toContain('/new');
  });
});
