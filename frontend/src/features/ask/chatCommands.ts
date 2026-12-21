import type { IconName } from '../../design-system/Icon';

export type ChatCommandName =
  | 'chart'
  | 'sql'
  | 'data'
  | 'report'
  | 'forecast'
  | 'status'
  | 'help'
  | 'new';

interface ChatCommand {
  name: ChatCommandName;
  label: string;
  description: string;
  argumentHint?: string;
  /** The answer form it asks for, as the "+" menu names it. */
  form?: { label: string; icon: IconName };
}

export const CHAT_COMMANDS: readonly ChatCommand[] = [
  {
    name: 'chart',
    label: '/chart',
    form: { label: 'Biểu đồ', icon: 'chart' },
    description: 'Ưu tiên tạo biểu đồ cho câu hỏi',
    argumentHint: 'Mô tả biểu đồ hoặc phân tích cần xem…',
  },
  {
    name: 'sql',
    label: '/sql',
    form: { label: 'SQL', icon: 'database' },
    description: 'Hiển thị SQL và kết quả đã chạy',
    argumentHint: 'Bạn muốn kiểm tra câu SQL nào…',
  },
  {
    name: 'data',
    label: '/data',
    form: { label: 'Dữ liệu', icon: 'table' },
    description: 'Khám phá bảng và dữ liệu trong Data Space',
    argumentHint: 'Bạn muốn khám phá dữ liệu nào…',
  },
  {
    name: 'report',
    label: '/report',
    form: { label: 'Báo cáo', icon: 'file' },
    description: 'Chuẩn bị nội dung báo cáo từ câu hỏi',
    argumentHint: 'Báo cáo cần phân tích nội dung gì…',
  },
  {
    name: 'forecast',
    label: '/forecast',
    form: { label: 'Dự báo', icon: 'trending-up' },
    description: 'Dự báo chỉ số kèm khoảng tin cậy (studio what-if mở riêng)',
    argumentHint: 'chỉ số và số kỳ, ví dụ DOANH_THU_INTERNET 3 tháng',
  },
  { name: 'status', label: '/status', description: 'Xem trạng thái turn và queue hiện tại' },
  { name: 'help', label: '/help', description: 'Xem các lệnh chat có thể dùng' },
  { name: 'new', label: '/new', description: 'Bắt đầu hội thoại mới' },
];

interface ParsedChatInput {
  command: ChatCommand | null;
  argument: string;
}

export function parseChatInput(input: string): ParsedChatInput {
  const trimmed = input.trim();
  if (!trimmed.startsWith('/')) return { command: null, argument: trimmed };
  const match = /^\/([a-z]+)(?:\s+([\s\S]*))?$/i.exec(trimmed);
  if (!match) return { command: null, argument: trimmed };
  const command = CHAT_COMMANDS.find((item) => item.name === match[1].toLowerCase()) ?? null;
  return { command, argument: match[2]?.trim() ?? '' };
}

type PromptedCommand = Exclude<ChatCommandName, 'status' | 'help' | 'new'>;

/** The instruction each command wraps its subject in: the text before it and after it. */
const PROMPTS: Record<PromptedCommand, [string, string]> = {
  chart: ['Phân tích dữ liệu và ưu tiên tạo biểu đồ phù hợp cho: ', ''],
  sql: ['Phân tích câu hỏi sau, đồng thời hiển thị SQL đã chạy và giải thích kết quả: ', ''],
  data: [
    'Khám phá dữ liệu trong Data Space cho yêu cầu sau, gồm các chiều và kết quả phù hợp: ',
    '',
  ],
  report: [
    'Chuẩn bị báo cáo phân tích cho yêu cầu sau, chia thành các phần có tiêu đề ## theo thứ tự: Tóm tắt, Kết quả chính, Phân tích, Lưu ý và giới hạn, Đề xuất. Phần nào không có căn cứ trong dữ liệu thì bỏ, không bịa: ',
    '',
  ],
  forecast: [
    'Dự báo ',
    ': dùng mô hình đã phát hành, trả mean và khoảng tin cậy 80%/95% theo kỳ; không what-if trong chat',
  ],
};

export function commandPrompt(command: ChatCommandName, argument: string): string {
  const subject = argument.trim();
  const prompt = PROMPTS[command as PromptedCommand];
  return prompt ? `${prompt[0]}${subject}${prompt[1]}` : subject;
}

/** A question asked through a command, for a title: its subject without the instruction around it. */
export function commandSubject(text: string): string {
  for (const [before, after] of Object.values(PROMPTS))
    if (
      text.length > before.length + after.length &&
      text.startsWith(before) &&
      text.endsWith(after)
    )
      return text.slice(before.length, text.length - after.length);
  return text;
}

export function commandHelp(): string {
  return CHAT_COMMANDS.map((command) => `${command.label} — ${command.description}`).join('\n');
}
