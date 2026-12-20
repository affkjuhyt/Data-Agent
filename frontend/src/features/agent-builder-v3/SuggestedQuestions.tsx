import { useState } from 'react';
import { Button } from '../../design-system/Button';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import { patchAgent } from '../../lib/v1/agentControl';
import { V1Error } from '../../lib/v1/client';
import { invalidateV1, useV1Mutation } from '../../lib/v1/useV1';

const MAX_QUESTIONS = 6;
const MAX_LENGTH = 300;

const sameList = (a: string[], b: string[]) =>
  a.length === b.length && a.every((q, i) => q === b[i]);

/** The questions the agent's owner offers in Agent Chat; they do not follow the config version. */
export function SuggestedQuestions({
  agentId,
  saved,
  editable,
}: {
  agentId: string;
  saved: string[];
  editable: boolean;
}) {
  const toast = useToast();
  const [questions, setQuestions] = useState(saved);
  // The server copy the editor started from. A new one replaces the editor's when nothing was
  // edited, or after a 412: the next save would otherwise overwrite the other person's change.
  const [base, setBase] = useState(saved);
  const [conflict, setConflict] = useState(false);
  if (!sameList(base, saved)) {
    setBase(saved);
    if (conflict || sameList(questions, base)) setQuestions(saved);
    setConflict(false);
  }
  const dirty = !sameList(questions, saved);
  const blank = questions.some((q) => q.trim() === '');
  const save = useV1Mutation(
    () => patchAgent(agentId, { suggested_questions: questions.map((q) => q.trim()) }),
    {
      invalidates: [['getAgent'], ['listAgents']],
      onSuccess: () => toast({ tone: 'success', message: 'Đã lưu câu hỏi gợi ý' }),
      onError: (e) => {
        if (e instanceof V1Error && e.status === 412) {
          setConflict(true);
          invalidateV1([['getAgent']]);
        }
      },
    },
  );
  const edit = (index: number, value: string) =>
    setQuestions(questions.map((q, i) => (i === index ? value : q)));
  const move = (index: number, by: -1 | 1) => {
    const next = [...questions];
    [next[index], next[index + by]] = [next[index + by], next[index]];
    setQuestions(next);
  };

  if (!editable) {
    return questions.length === 0 ? (
      <p className="text-muted-foreground da-caption">Agent chưa có câu hỏi gợi ý.</p>
    ) : (
      <ul className="list-disc pl-da-xl text-foreground da-body-small">
        {questions.map((q) => (
          <li key={q}>{q}</li>
        ))}
      </ul>
    );
  }
  return (
    <>
      <p className="text-muted-foreground da-caption">
        Hiện trong Agent Chat khi người hỏi chọn agent này; tối đa {MAX_QUESTIONS} câu. Không có câu
        nào thì Agent Chat gợi ý theo phạm vi dữ liệu của agent.
      </p>
      {questions.map((question, index) => (
        <div key={index} className="flex w-full max-w-[720px] items-center gap-da-sm">
          <Input
            aria-label={`Câu hỏi gợi ý ${index + 1}`}
            className="flex-1"
            maxLength={MAX_LENGTH}
            value={question}
            onChange={(e) => edit(index, e.target.value)}
          />
          <Button kind="ghost" size="sm" disabled={index === 0} onClick={() => move(index, -1)}>
            Lên
          </Button>
          <Button
            kind="ghost"
            size="sm"
            disabled={index === questions.length - 1}
            onClick={() => move(index, 1)}
          >
            Xuống
          </Button>
          <Button
            kind="ghost"
            size="sm"
            onClick={() => setQuestions(questions.filter((_, i) => i !== index))}
          >
            Xoá
          </Button>
        </div>
      ))}
      <div className="flex gap-da-sm">
        <Button
          kind="secondary"
          disabled={questions.length >= MAX_QUESTIONS}
          onClick={() => setQuestions([...questions, ''])}
        >
          Thêm câu hỏi
        </Button>
        <Button disabled={!dirty || blank} loading={save.pending} onClick={() => save.run()}>
          Lưu câu hỏi gợi ý
        </Button>
      </div>
      {save.error && <Notice tone="error">{save.error.message}</Notice>}
    </>
  );
}
