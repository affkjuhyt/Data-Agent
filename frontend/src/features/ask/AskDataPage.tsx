/**
 * Phân tích › Hỏi đáp — the chat (docs/design/ui.md §5.1).
 *
 * A conversation panel on the left (new conversation, search, recents); in the centre either the
 * empty chat (greeting, question box, starters, recent chats) or the thread: each question, then
 * the agent's turn — the timeline of its steps, each one opening to what it did, then the answer
 * drawn block by block, its trust label, its next questions and its footer. The question box
 * takes "@" for a metric or dimension and "/" for the chat commands.
 *
 * Questions go to POST /v1/questions and are followed on their stream (useQuestionStream). The
 * thread is durable on the server: `/analyst/ask/<conversation_id>` reopens it (R1-13).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import { Drawer } from '../../design-system/Drawer';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import type { Feedback } from '../../lib/v1/answerReports';
import { getExploreModel } from '../../lib/v1/explore';
import { inUse, listBusinessNotes } from '../../lib/v1/businessNotes';
import { saveAnswerAsBoard, saveAnswerToSession } from '../../lib/v1/questions';
import { listCollections, listDocuments } from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
import { documentStarterQuestions, starterQuestions } from '../../lib/sampleQuestion';
import { ReceiptDrawer } from '../answer-receipt/AnswerReceiptPage';
import { requestPage } from '../documents/focusPage';
import { handOffToExplore } from '../explore/handoff';
import { SaveToSessionDialog } from '../explore/SaveToSessionDialog';
import { SaveToKnowledgeDialog } from '../knowledge/SaveToKnowledgeDialog';
import { layoutForCommand } from './answerLayout';
import { commandHelp, commandPrompt, parseChatInput } from './chatCommands';
import { BusinessNotesDrawer } from './chat/BusinessNotesDrawer';
import { ChatComposer } from './chat/ChatComposer';
import { ConversationPanel } from './chat/ConversationPanel';
import { useConversationActions } from './chat/useConversations';
import { EmptyChat } from './chat/EmptyChat';
import { Thread } from './chat/Thread';
import { AnswerTheme } from './components/AnswerTheme';
import { CitationPassagePanel } from './components/CitationPassagePanel';
import { ReportDialog } from './components/ReportDialog';
import { csvFileName, downloadCsv, toCsv } from './exportCsv';
import { useQuestionStream } from './hooks/useQuestionStream';
import type { AskMessage, Citation } from './types';

export default function AskDataPage() {
  const { user, navigate, routeId } = useAppState();
  const toast = useToast();
  // Starters from the Data Space's own certified metrics, plus one named document of each of the
  // first two collections (E5: a starter names what it asks about).
  const model = useV1(['getExploreModel'], getExploreModel);
  const collections = useV1(['listCollections'], listCollections);
  const shelfIds = (collections.data?.items ?? []).slice(0, 2).map((c) => c.id);
  const firstDocuments = useV1(
    ['starterDocuments', ...shelfIds],
    shelfIds.length
      ? () =>
          Promise.all(
            shelfIds.map((id) => listDocuments(id).then((page) => page.items[0]?.title ?? '')),
          )
      : null,
  );
  const starters = useMemo(() => {
    const metric = starterQuestions(model.data, 3);
    const docs = documentStarterQuestions(
      Array.isArray(firstDocuments.data) ? firstDocuments.data : [],
    );
    return [...metric, ...docs];
  }, [model.data, firstDocuments.data]);

  const [reportFor, setReportFor] = useState<AskMessage | null>(null);
  const [receiptFor, setReceiptFor] = useState<string | null>(null);
  const [sessionFor, setSessionFor] = useState<AskMessage | null>(null);
  const [knowledgeFor, setKnowledgeFor] = useState<string | null>(null);
  const [reported, setReported] = useState<Record<string, Feedback>>({});
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  // AN-07: the business notes every question reads (targets, seasons, internal rules).
  const notes = useV1(['listBusinessNotes'], listBusinessNotes);
  const [notesOpen, setNotesOpen] = useState(false);
  const noteList = Array.isArray(notes.data) ? notes.data : [];
  const notesInUse = inUse(noteList).length;

  // The agent that answers is chosen by the system: POST /v1/questions has no agent field (A3).
  const {
    messages,
    sending,
    queued = [],
    hydrating,
    deletedId,
    conversationId,
    askerId,
    send,
    answerClarification,
    retry,
    editReading,
    stop,
    addNotice,
    hydrate,
    resetConversation,
  } = useQuestionStream();
  const [panelOpen, setPanelOpen] = useState(false);

  // Reopen from /analyst/ask/<conversation_id> (R1-13).
  useEffect(() => {
    if (routeId) void hydrate(routeId);
  }, [routeId, hydrate]);

  // Put the conversation id in the URL once the first question is accepted.
  useEffect(() => {
    if (!conversationId || routeId === conversationId) return;
    navigate('analyst', 'ASK', conversationId);
  }, [conversationId, routeId, navigate]);

  const ask = useCallback(
    (raw: string, depth: 'fast' | 'careful' = 'fast') => {
      const text = raw.trim();
      if (!text || hydrating) return;
      const parsed = parseChatInput(text);
      if (parsed.command?.name === 'new') {
        resetConversation();
        navigate('analyst', 'ASK');
        return;
      }
      if (parsed.command?.name === 'help') {
        addNotice(commandHelp());
        return;
      }
      if (parsed.command?.name === 'status') {
        addNotice(`Đang xử lý: ${sending ? 'có' : 'không'} · Đang chờ: ${queued.length}`);
        return;
      }
      if (parsed.command && !parsed.argument) {
        addNotice(`Dùng ${parsed.command.label} kèm nội dung cần phân tích.`);
        return;
      }
      const q = parsed.command
        ? commandPrompt(parsed.command.name, parsed.argument)
        : parsed.argument;
      const layout = parsed.command ? layoutForCommand(parsed.command.name) : undefined;
      void send(q, layout ?? 'auto', undefined, depth);
    },
    [hydrating, resetConversation, navigate, addNotice, sending, queued.length, send],
  );

  // A question handed over from elsewhere (Trang chủ's question bar, ⌘K) arrives as ?q=.
  // It is asked once, then dropped from the URL so a reload does not ask it again. With
  // ?session= (an investigation's "Chạy điều tra", AL-11) the new conversation is put in that
  // session, and the agent runs the plan the session shows instead of planning one.
  const handedOver = useRef(false);
  useEffect(() => {
    if (handedOver.current || routeId) return;
    handedOver.current = true;
    const params = new URLSearchParams(window.location.search);
    const q = params.get('q');
    const session = params.get('session');
    if (!q) return;
    params.delete('q');
    params.delete('session');
    const rest = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${rest ? `?${rest}` : ''}`);
    if (session) void send(q, 'auto', session);
    else ask(q);
  }, [routeId, ask, send]);

  const openCitation = (c: Citation) => {
    if (c.type === 'document') {
      setSelectedCitation(c);
      return;
    }
    if (!c.doc_id) return;
    requestPage(c.doc_id, c.page, c.box);
    navigate('data', 'DOCUMENT', c.doc_id);
  };
  const openCitationViewer = (c: Citation) => {
    if (!c.doc_id) return;
    requestPage(c.doc_id, c.page, c.box);
    navigate('data', 'DOCUMENT', c.doc_id);
  };
  const openConversation = (id: string) => {
    setPanelOpen(false);
    navigate('analyst', 'ASK', id);
  };
  const newConversation = () => {
    setPanelOpen(false);
    resetConversation();
    navigate('analyst', 'ASK');
  };
  const leaveIfOpen = (id: string) => {
    if (id === conversationId) newConversation();
  };
  const { restore } = useConversationActions();
  const restoreDeleted = async () => {
    if (deletedId && (await restore(deletedId))) await hydrate(deletedId);
  };
  const exportCsv = (m: AskMessage) => {
    const run = m.evidence?.runs[0];
    if (!run) return;
    downloadCsv(csvFileName(m.questionText ?? 'cau-tra-loi'), toCsv(run.columns, run.rows));
  };

  const composer = (
    <ChatComposer sending={sending} onSend={ask} onStop={stop} model={model.data} autoFocus />
  );
  const title = messages.find((m) => m.role === 'user')?.content ?? 'Hỏi đáp';

  return (
    <AnswerTheme mode="light" className="flex h-full min-h-0">
      <ConversationPanel
        activeId={conversationId}
        onNew={newConversation}
        onOpen={openConversation}
        onDeleted={leaveIfOpen}
      />
      <section aria-label="Hỏi đáp" className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-da-md border-b border-border px-da-xl py-da-md">
          <Button
            kind="ghost"
            size="sm"
            icon="message"
            aria-label="Cuộc trò chuyện"
            onClick={() => setPanelOpen(true)}
            className="min-[1024px]:hidden"
          />
          <h1 className="m-0 min-w-0 flex-1 truncate text-foreground da-heading-3">{title}</h1>
          <Button
            kind="ghost"
            size="sm"
            onClick={() => setNotesOpen(true)}
            title="Mục tiêu, mùa vụ, quy định agent dùng để đánh giá con số"
            className="shrink-0 text-muted-foreground da-caption"
          >
            Bối cảnh nghiệp vụ{notesInUse > 0 ? ` · ${notesInUse}` : ''}
          </Button>
          {messages.length > 0 && (
            <Button
              kind="ghost"
              size="sm"
              onClick={newConversation}
              className="text-primary min-[1024px]:hidden"
            >
              Cuộc trò chuyện mới
            </Button>
          )}
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {deletedId ? (
            <div className="mx-auto w-full max-w-[720px] px-da-xl py-[8vh]">
              <Notice
                tone="warning"
                action={
                  <Button kind="secondary" size="sm" onClick={() => void restoreDeleted()}>
                    Khôi phục
                  </Button>
                }
              >
                Hội thoại này đã xoá
              </Notice>
            </div>
          ) : messages.length === 0 && !hydrating ? (
            <EmptyChat
              name={user.name}
              starters={starters}
              composer={composer}
              onAsk={ask}
              onOpen={openConversation}
            />
          ) : (
            <Thread
              messages={messages}
              busy={sending}
              reported={reported}
              handlers={{
                onRetry: (id) => void retry(id),
                // Only the asker edits the plan (PATCH /v1/questions/{id}/plan answers 404 to others).
                onEditReading: !askerId || askerId === user.id ? editReading : undefined,
                onReport: (m) => setReportFor(m),
                onReceipt: (answerId) => setReceiptFor(answerId),
                // UC-07-12: the answer as a page version for review (SaveToKnowledgeDialog).
                onSaveKnowledge: (answerId) => setKnowledgeFor(answerId),
                onSaveSession: (m) => setSessionFor(m),
                onAsk: ask,
                onAnswerClarification: (id, reply) => void answerClarification(id, reply),
                onOpenCitation: openCitation,
                onExportCsv: exportCsv,
                onOpenExplore: (handoff) => {
                  handOffToExplore(handoff);
                  navigate('analyst', 'EXPLORE');
                },
              }}
            />
          )}
        </div>
        {!deletedId && (messages.length > 0 || hydrating) && (
          <div className="mx-auto w-full max-w-[880px] px-da-xl pb-da-xl pt-da-sm">
            {queued.length > 0 && (
              <p className="m-0 mb-da-sm truncate text-muted-foreground da-caption">
                Đang chờ {queued.length} câu: {queued.join(' · ')}
              </p>
            )}
            {composer}
          </div>
        )}
      </section>
      <CitationPassagePanel
        citation={selectedCitation}
        onOpen={openCitationViewer}
        onClose={() => setSelectedCitation(null)}
      />

      <Drawer
        open={panelOpen}
        title="Cuộc trò chuyện"
        width="md"
        onClose={() => setPanelOpen(false)}
      >
        <ConversationPanel
          variant="drawer"
          activeId={conversationId}
          onNew={newConversation}
          onOpen={openConversation}
          onDeleted={leaveIfOpen}
        />
      </Drawer>
      <BusinessNotesDrawer open={notesOpen} notes={noteList} onClose={() => setNotesOpen(false)} />
      {/* The receipt opens over the conversation, so the turns stay. */}
      <ReceiptDrawer
        answerId={receiptFor}
        onClose={() => setReceiptFor(null)}
        onAskAgain={(question) => {
          setReceiptFor(null);
          ask(question);
        }}
      />
      {knowledgeFor && (
        <SaveToKnowledgeDialog answerId={knowledgeFor} onClose={() => setKnowledgeFor(null)} />
      )}
      {sessionFor?.answerId && (
        <SaveToSessionDialog
          newTitle={(sessionFor.questionText || sessionFor.content).slice(0, 80)}
          onSaveNew={(workspaceId) =>
            saveAnswerAsBoard(workspaceId, {
              answerId: sessionFor.answerId!,
              title: sessionFor.questionText || sessionFor.content.slice(0, 80),
              blocks: sessionFor.blocks,
            })
          }
          onClose={() => setSessionFor(null)}
          onSave={(workspaceId) =>
            saveAnswerToSession(workspaceId, {
              answerId: sessionFor.answerId!,
              title: sessionFor.questionText || sessionFor.content.slice(0, 80),
            })
          }
          onSaved={(workspaceId, sessionTitle) => {
            setSessionFor(null);
            toast({
              tone: 'success',
              message: `Đã thêm vào ${sessionTitle}`,
              action: {
                label: 'Mở phiên',
                onClick: () => navigate('analyst', 'SESSIONS', workspaceId),
              },
            });
          }}
        />
      )}
      <ReportDialog
        open={!!reportFor}
        target={
          reportFor?.answerId
            ? {
                answerId: reportFor.answerId,
                question: reportFor.questionText ?? '',
                answer: reportFor.content,
              }
            : null
        }
        onClose={() => setReportFor(null)}
        onReported={(feedback) =>
          setReported((prev) => ({ ...prev, [feedback.answer_id]: feedback }))
        }
      />
    </AnswerTheme>
  );
}
