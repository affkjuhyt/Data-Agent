/**
 * Phân tích › Hỏi đáp — the chat (docs/design/ui.md §5.1).
 *
 * A conversation panel on the left (new conversation, search, recents); in the centre either the
 * empty chat (greeting, question box, starters, recent chats) or the thread: each question, then
 * the agent's turn — the answer drawn block by block, its trust label, its next questions and its
 * footer. On the right the turn panel ("Cách làm", useTurnPanel): one turn's steps, queries and
 * sources. The question box takes "@" for a metric or dimension and "/" for the chat commands.
 *
 * Questions go to POST /v1/questions and are followed on their stream (useQuestionStream). The
 * thread is durable on the server: `/analyst/ask/<conversation_id>` reopens it (R1-13).
 */
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import { CHAT_COLUMN, ScrollToBottom, useStickToBottom } from '../../design-system/Chat';
import { Drawer } from '../../design-system/Drawer';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import { getAgent } from '../../lib/v1/agentBuilder';
import { listAgents } from '../../lib/v1/api';
import { getExploreModel } from '../../lib/v1/explore';
import { inUse, listBusinessNotes } from '../../lib/v1/businessNotes';
import { saveAnswerAsBoard, saveAnswerToSession } from '../../lib/v1/questions';
import { listCollections, listDocuments } from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
import { cn } from '../../lib/utils';
import { agentSuggestions } from '../../lib/sampleQuestion';
import { ReceiptDrawer } from '../answer-receipt/AnswerReceiptPage';
import { requestPage } from '../documents/focusPage';
import { handOffToExplore, type ExploreHandoff } from '../explore/handoff';
import { SaveToSessionDialog } from '../explore/SaveToSessionDialog';
import { SaveToKnowledgeDialog } from '../knowledge/SaveToKnowledgeDialog';
import { layoutForCommand } from './answerLayout';
import { commandHelp, commandPrompt, parseChatInput } from './chatCommands';
import { BusinessNotesDrawer } from './chat/BusinessNotesDrawer';
import { ChatComposer } from './chat/ChatComposer';
import { askOptions, composerReducer, composeText, EMPTY_COMPOSER } from './chat/composerState';
import { ConversationPanel } from './chat/ConversationPanel';
import { useConversationActions } from './chat/useConversations';
import { EmptyChat } from './chat/EmptyChat';
import { answeredWith, Thread } from './chat/Thread';
import { TurnPanel } from './chat/TurnPanel';
import { AnswerTheme } from './components/AnswerTheme';
import { csvFileName, downloadCsv, toCsv } from './exportCsv';
import { useQuestionStream } from './hooks/useQuestionStream';
import { useTurnPanel } from './hooks/useTurnPanel';
import type { AskMessage, Citation } from './types';

export default function AskDataPage() {
  const { user, navigate, routeId, searchStr } = useAppState();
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
  // ?agent= puts the question to one agent (the link of "Hỏi agent này"); empty is the system's pick.
  // It counts only while that agent is askable in this Data Space: a link from another space, a
  // Data Space switch or a paused agent leave the system's pick, as the picker shows.
  const urlAgentId = new URLSearchParams(searchStr).get('agent') || null;
  const askable = useV1(['listAgents', 'askable'], () => listAgents({ askable: true }), {
    keepPrevious: false,
  });
  const agentId =
    urlAgentId && askable.data?.items.some((a) => a.id === urlAgentId) ? urlAgentId : null;
  const agentDetail = useV1(['getAgent', agentId], agentId ? () => getAgent(agentId) : null, {
    keepPrevious: false,
  });
  const suggestions = useMemo(
    () =>
      // Until the agent is read, nothing: a starter worded for the space would go to the agent.
      agentId && !agentDetail.data
        ? { label: null, questions: [] }
        : agentSuggestions({
            agent: agentId ? agentDetail.data : null,
            model: model.data,
            documentTitles: Array.isArray(firstDocuments.data) ? firstDocuments.data : [],
          }),
    [agentId, agentDetail.data, model.data, firstDocuments.data],
  );

  const [receiptFor, setReceiptFor] = useState<string | null>(null);
  const [sessionFor, setSessionFor] = useState<AskMessage | null>(null);
  const [knowledgeFor, setKnowledgeFor] = useState<string | null>(null);
  // AN-07: the business notes every question reads (targets, seasons, internal rules).
  const notes = useV1(['listBusinessNotes'], listBusinessNotes);
  const [notesOpen, setNotesOpen] = useState(false);
  const noteList = Array.isArray(notes.data) ? notes.data : [];
  const notesInUse = inUse(noteList).length;

  const {
    messages,
    sending,
    queued = [],
    hydrating,
    deletedId,
    conversationId,
    askerId,
    send,
    retry,
    editReading,
    stop,
    addNotice,
    hydrate,
    resetConversation,
  } = useQuestionStream({
    // Only the agent picked now is reset: a "Hỏi lại" of an older turn may name another.
    onAgentRefused: (refused) => {
      askable.reload();
      if (refused !== options.agentId) return;
      toast({
        tone: 'info',
        message: 'Agent này không còn hỏi được; đã chuyển về Hệ thống chọn.',
      });
      pickAgent(null);
    },
  });
  // The question box's options. Every way of asking goes through `ask`, which composes the text and
  // the request from them, so a chip is what is sent.
  const [options, dispatch] = useReducer(composerReducer, { ...EMPTY_COMPOSER, agentId });
  // The address holds the agent (a link, a reload); the options follow it.
  useEffect(() => dispatch({ type: 'agent', agentId }), [agentId]);
  function pickAgent(id: string | null) {
    dispatch({ type: 'agent', agentId: id });
    navigate('analyst', 'ASK', routeId, { replace: true, query: { agent: id ?? '' } });
  }
  const [panelOpen, setPanelOpen] = useState(false);
  const lastTurn = messages.filter((m) => m.role === 'assistant').at(-1);
  const turnPanel = useTurnPanel(lastTurn?.id);
  const turnAt = messages.findIndex((m) => m.id === turnPanel.turnId);
  const turn = turnAt >= 0 ? messages[turnAt] : undefined;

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
    (raw: string) => {
      const typed = raw.trim();
      if (!typed || hydrating) return;
      const client = parseChatInput(typed).command?.name;
      if (client === 'new') {
        resetConversation();
        navigate('analyst', 'ASK');
        return;
      }
      if (client === 'help') {
        addNotice(commandHelp());
        return;
      }
      if (client === 'status') {
        addNotice(`Đang xử lý: ${sending ? 'có' : 'không'} · Đang chờ: ${queued.length}`);
        return;
      }
      const text = composeText(options, typed);
      const parsed = parseChatInput(text);
      if (parsed.command && !parsed.argument) {
        addNotice(`Dùng ${parsed.command.label} kèm nội dung cần phân tích.`);
        return;
      }
      const q = parsed.command
        ? commandPrompt(parsed.command.name, parsed.argument)
        : parsed.argument;
      const layout = parsed.command ? layoutForCommand(parsed.command.name) : undefined;
      void send(q, layout, undefined, askOptions(options, text));
      dispatch({ type: 'sent' });
    },
    [hydrating, resetConversation, navigate, addNotice, sending, queued.length, send, options],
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

  // A report's "Hỏi lại" comes back as ?rerun=<question id>: that turn's own "Hỏi lại", once the
  // conversation is read, and dropped from the URL first so a reload does not ask it again.
  const rerun = useRef(new URLSearchParams(window.location.search).get('rerun'));
  useEffect(() => {
    const questionId = rerun.current;
    if (!questionId || hydrating || !routeId || conversationId !== routeId) return;
    rerun.current = null;
    const params = new URLSearchParams(window.location.search);
    params.delete('rerun');
    const rest = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${rest ? `?${rest}` : ''}`);
    const turn = messages.find((m) => m.role === 'assistant' && m.questionId === questionId);
    if (turn) void retry(turn.id);
    else toast({ tone: 'error', message: 'Không tìm thấy câu hỏi để hỏi lại.' });
  }, [hydrating, routeId, conversationId, messages, retry, toast]);

  // "Mở đoạn gốc" of the turn panel's Nguồn tab: the viewer, on the cited page.
  const openDocument = (c: Citation) => {
    if (!c.doc_id) return;
    requestPage(c.doc_id, c.page, c.box);
    navigate('data', 'DOCUMENT', c.doc_id);
  };
  const openExplore = (handoff: ExploreHandoff) => {
    handOffToExplore(handoff);
    navigate('analyst', 'EXPLORE');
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

  const thread = useStickToBottom<HTMLDivElement>(messages);
  const composer = (
    <ChatComposer
      state={options}
      dispatch={dispatch}
      sending={sending}
      onSend={(text) => {
        // A question sent from higher up the thread brings the reader to it.
        thread.scrollToBottom();
        ask(text);
      }}
      onStop={stop}
      model={model.data}
      agents={askable.data?.items}
      onAgentChange={pickAgent}
      autoFocus
    />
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
          {lastTurn && (
            <Button
              kind="ghost"
              size="sm"
              icon="sparkles"
              aria-pressed={turnPanel.open}
              onClick={() =>
                turnPanel.open ? turnPanel.close() : turnPanel.show(null, turnPanel.tab)
              }
              className="shrink-0 text-muted-foreground da-caption"
            >
              Cách làm
            </Button>
          )}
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
        <div className="relative flex min-h-0 flex-1 flex-col">
          <div
            ref={thread.ref}
            onScroll={thread.onScroll}
            className="min-h-0 flex-1 overflow-y-auto"
          >
            {deletedId ? (
              <div className={cn(CHAT_COLUMN, 'py-[8vh]')}>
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
                starters={suggestions.questions}
                startersLabel={suggestions.label}
                composer={composer}
                onAsk={ask}
                onOpen={openConversation}
              />
            ) : (
              <Thread
                messages={messages}
                busy={sending}
                handlers={{
                  onRetry: (id) => void retry(id),
                  // Only the asker edits the plan (PATCH /v1/questions/{id}/plan answers 404 to others).
                  onEditReading: !askerId || askerId === user.id ? editReading : undefined,
                  onReceipt: (answerId) => setReceiptFor(answerId),
                  // UC-07-12: the answer as a page version for review (SaveToKnowledgeDialog).
                  onSaveKnowledge: (answerId) => setKnowledgeFor(answerId),
                  onSaveSession: (m) => setSessionFor(m),
                  onAsk: ask,
                  // A question back is answered by asking again in the same conversation (UC-01-04); its
                  // card reads "Đã chọn: …" once the answer is in the thread (Thread's answeredWith).
                  onAnswerClarification: (_id, reply) => ask(reply.text),
                  onExportCsv: exportCsv,
                  onOpenExplore: openExplore,
                  // Another app: a page load.
                  onOpenAgent: (id) => navigate('agents', 'AGENT', id),
                  onOpenReport: (answerId) => navigate('analyst', 'ARTIFACT', answerId),
                }}
                onShowPanel={turnPanel.show}
              />
            )}
          </div>
          {!thread.atBottom && messages.length > 0 && (
            <ScrollToBottom onClick={thread.scrollToBottom} />
          )}
        </div>
        {!deletedId && (messages.length > 0 || hydrating) && (
          <div className={cn(CHAT_COLUMN, 'pb-da-xl pt-da-sm')}>
            {queued.length > 0 && (
              <p className="m-0 mb-da-sm truncate text-muted-foreground da-caption">
                Đang chờ {queued.length} câu: {queued.join(' · ')}
              </p>
            )}
            {composer}
          </div>
        )}
      </section>
      {turnPanel.open && turn && !deletedId && (
        <TurnPanel
          message={turn}
          question={turn.questionText ?? messages[turnAt - 1]?.content ?? ''}
          // "Đang chờ làm rõ từ người hỏi" is no longer so once the question back is answered.
          operatorWhy={answeredWith(messages, turnAt) === undefined ? turn.operatorWhy : undefined}
          tab={turnPanel.tab}
          focus={turnPanel.focus}
          onShow={(tab, focus) => turnPanel.show(turn.id, tab, focus)}
          onClose={turnPanel.close}
          onOpenDocument={openDocument}
          onOpenExplore={openExplore}
        />
      )}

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
    </AnswerTheme>
  );
}
