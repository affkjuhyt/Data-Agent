/*
 * Asking about a source or a table hands the question to Hỏi đáp the way the home bar does: ?q=
 * on /analysis/ask, which the Ask screen reads when it opens. A plain link to ASK opens an empty
 * box and the table the reader was looking at is lost.
 */
export function askAbout(navigate: (area: string, page?: string) => void, question: string) {
  window.history.replaceState(null, '', `/analysis/ask?q=${encodeURIComponent(question)}`);
  navigate('analysis', 'ASK');
}

export const tableQuestion = (table: string, source: string) =>
  `Bảng ${table} của nguồn ${source} có những cột nào, cột nào đang trống, và số mới đến đâu?`;
