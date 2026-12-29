import { useRef, useState } from 'react';
import WorkspaceShell from '../../components/WorkspaceShell';
import AskBar from '../../components/AskBar';
import ChatPanel from '../../components/ChatPanel';
import MissingParts from '../../components/MissingParts';
import SourcePanel from '../../components/SourcePanel';
import UploadPage from '../../components/UploadPage';
import SpacedLearningSideBar from './SpacedLearningSideBar';
import CardList from './CardList';
import StudyCards from './StudyCards';
import { useCards } from './useCards';
import { parseResults, unreadable } from '../../utils/analysis';
import { smallScreen } from '../../utils/smallScreen';
import { useAsk } from '../../utils/useAsk';
import { useUpload } from '../../utils/useUpload';

const WORKSPACE = 'spaced-learning';
const TABS = [['practise', 'Practise'], ['cards', 'Your cards']];
const FIRST_QUESTIONS = ['Ask me a practice question', 'Explain the hardest idea simply', 'What should I learn first?'];

function SpacedLearningWorkspace({ chatId, setChatId, messages, setMessages, chats, setChats, onNavigateHome, onNavigate, onSignOut }) {
  const [error, setError] = useState(null);
  const [source, setSource] = useState(null);
  const [tab, setTab] = useState('practise');
  const [chatOpen, setChatOpen] = useState(false);
  const chatButton = useRef(null);

  const [prevChatId, setPrevChatId] = useState(chatId);
  if (chatId !== prevChatId) {
    setPrevChatId(chatId);
    setError(null);
    setSource(null);
    setTab('practise');
    setChatOpen(false);
  }

  const currentChat = chats.find(c => c.chat_id === chatId);
  const isProcessing = currentChat?.status === 'processing';
  const isFailed = currentChat?.status === 'failed';
  const ready = Boolean(chatId) && !isProcessing && !isFailed;
  const results = parseResults(currentChat?.analysis_results_json);
  const cards = results.flashcards || [];
  const examDate = results.exam_date || '';
  const warnings = results.upload_warnings || [];

  const upload = useUpload(WORKSPACE, { chatId, setChatId, setMessages, setChats, setError });
  const { ask: send, asking, draft, setDraft } = useAsk(WORKSPACE, { chatId, setMessages, setError });
  const { rate, saveExamDate } = useCards({ chatId, examDate, setChats, setError });
  const ask = (question) => { setChatOpen(true); send(question); };
  const closeChat = () => {
    setChatOpen(false);
    setTimeout(() => chatButton.current?.focus());
  };

  let message = null;
  if (isProcessing) message = ['Making your cards', 'This can take a minute.'];
  else if (isFailed) message = unreadable(results);
  else if (!currentChat?.analysis_results_json) message = ['Opening your notes', 'One moment.'];
  else if (!cards.length) message = ['There are no cards for these notes', warnings.join(' ') || 'Upload the file again to retry, or ask questions about it.'];

  return (
    <WorkspaceShell workspace={WORKSPACE} tabs={chatId && !message ? TABS : []} tab={tab} onTab={setTab}
      onNavigateHome={onNavigateHome} onNavigate={onNavigate} onSignOut={onSignOut}
      action={ready && !chatOpen && <button type="button" className="link action" ref={chatButton} onClick={() => setChatOpen(true)}>Open chat</button>}
      list={(closeList) => (
        <SpacedLearningSideBar chats={chats} chatId={chatId} setChats={setChats} setChatId={setChatId} setMessages={setMessages} setError={setError}
          onSelectionIntent={() => { upload.invalidate(); closeList(); }} />
      )}
      panel={ready && (
        <ChatPanel key={chatId} open={chatOpen} onClose={closeChat} messages={messages} asking={asking} onAsk={ask} draft={draft} onDraft={setDraft}
          placeholder="Ask about your notes" starters={FIRST_QUESTIONS} fileName={currentChat?.title} onOpenSource={setSource} />
      )}>
      <div className="stage" inert={chatOpen && smallScreen()}>
        {error && <div className="notice" role="alert"><p>{error}</p><button type="button" onClick={() => setError(null)}>Dismiss</button></div>}
        {!chatId && <UploadPage title="Add your notes" text="Docent turns them into cards, and brings each one back when it’s time to remember it." upload={upload} />}
        {chatId && message && <div className="view page"><div><h1>{message[0]}</h1><p role={isProcessing ? 'status' : undefined}>{message[1]}</p></div></div>}
        {chatId && !message && (
          <>
            <StudyCards key={chatId} cards={cards} hidden={tab !== 'practise'} onRate={rate}>
              {results.cards_from_part && <p>This file is long, so these cards cover only parts of it. You can ask about the rest in the chat.</p>}
              <MissingParts warnings={warnings} />
            </StudyCards>
            {tab === 'cards' && <CardList cards={cards} examDate={examDate} onExamDate={saveExamDate} />}
          </>
        )}
        {ready && !chatOpen && (message || tab !== 'practise') && <AskBar placeholder="Ask about your notes" draft={draft} onDraft={setDraft} busy={asking} onAsk={ask} />}
      </div>
      {source && <SourcePanel key={`${source.name}-${source.citation.page}-${source.citation.text}`} {...source} onClose={() => setSource(null)} />}
    </WorkspaceShell>
  );
}

export default SpacedLearningWorkspace;
