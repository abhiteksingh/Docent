import { useEffect, useRef, useState } from 'react';
import WorkspaceShell from '../../components/WorkspaceShell';
import AskBar from '../../components/AskBar';
import MissingParts from '../../components/MissingParts';
import SourcePanel from '../../components/SourcePanel';
import Thread from '../../components/Thread';
import UploadPage from '../../components/UploadPage';
import GeneralSideBar from './GeneralSideBar';
import PinnedAnswers from './PinnedAnswers';
import API_BASE, { authFetch, parseErrorDetail } from '../../api';
import { parseResults, unreadable } from '../../utils/analysis';
import { useAsk } from '../../utils/useAsk';
import { useUpload } from '../../utils/useUpload';

const WORKSPACE = 'general-workspace';
const TABS = [['chat', 'Chat'], ['pins', 'Pinned']];
const FIRST_QUESTIONS = ['Summarise this and give me the key points', 'What are the main sections?', 'What problem does this deal with?'];

const pinsIn = (results) => (Array.isArray(results.pinned_responses) ? results.pinned_responses : []);
const samePin = (pin, question, answer) => pin.answer === answer && pin.question === question;

function GeneralWorkspace({ chatId, setChatId, messages, setMessages, chats, setChats, onNavigateHome, onNavigate, onSignOut }) {
  const [error, setError] = useState(null);
  const [source, setSource] = useState(null);
  const [tab, setTab] = useState('chat');
  const [toast, setToast] = useState(null);

  const currentChat = chats.find(c => c.chat_id === chatId);
  const fileName = currentChat?.title || 'Your file';
  const isProcessing = currentChat?.status === "processing";
  const isFailed = currentChat?.status === "failed";
  const results = parseResults(currentChat?.analysis_results_json);
  const pins = pinsIn(results);
  const { ask, asking, draft, setDraft } = useAsk(WORKSPACE, { chatId, setMessages, setError });
  const upload = useUpload(WORKSPACE, { chatId, setChatId, setMessages, setChats, setError });

  const lastSave = useRef(Promise.resolve());
  const openChat = useRef(chatId);

  useEffect(() => {
    openChat.current = chatId;
    return () => { openChat.current = null; };
  }, [chatId]);

  const [prevChatId, setPrevChatId] = useState(chatId);
  if (chatId !== prevChatId) {
    setPrevChatId(chatId);
    setError(null);
    setSource(null);
    setTab('chat');
  }

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 2400);
    return () => clearTimeout(timer);
  }, [toast]);

  const changePins = async (change, message) => {
    try {
      const saved = await authFetch(`${API_BASE}/chats/${encodeURIComponent(chatId)}?workspace_type=${WORKSPACE}`);
      if (!saved.ok) throw new Error(await parseErrorDetail(saved, "That didn't save. Please try again."));
      const items = change(pinsIn(parseResults((await saved.json()).chat.analysis_results_json)));
      const response = await authFetch(`${API_BASE}/chats/${encodeURIComponent(chatId)}/clipboard`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items })
      });
      if (!response.ok) throw new Error(await parseErrorDetail(response, "That didn't save. Please try again."));
      const { pinned_responses } = await response.json();
      setChats(prev => prev.map(chat => chat.chat_id === chatId
        ? { ...chat, analysis_results_json: JSON.stringify({ ...parseResults(chat.analysis_results_json), pinned_responses }) }
        : chat));
      if (openChat.current === chatId) setToast(message);
    } catch (err) {
      if (openChat.current === chatId) setError(err.message || "That didn't save. Please try again.");
    }
  };
  const savePins = (change, message) => { lastSave.current = lastSave.current.then(() => changePins(change, message)); };

  const unpin = ({ question, answer }) => savePins(saved => saved.filter(pin => !samePin(pin, question, answer)), 'Unpinned');
  const pin = (question, { content: answer, citations = [] }) => savePins(saved => saved.some(item => samePin(item, question, answer))
    ? saved
    : [...saved, { id: `pin-${crypto.randomUUID()}`, question, answer, citations }], 'Pinned');

  const message = isProcessing ? ['Reading your file', 'You can ask about it as soon as it’s done.']
    : isFailed ? unreadable(results)
      : messages.length === 0 ? ['Ask your first question', 'Every answer shows where it came from.'] : null;

  const chat = (
    <>
      <Thread key={chatId} messages={messages} asking={asking} fileName={fileName} onOpenSource={setSource}
        actions={(question, reply) => {
          const pinned = pins.some(item => samePin(item, question, reply.content));
          return (
            <button type="button" className="link" aria-pressed={pinned} onClick={() => pinned ? unpin({ question, answer: reply.content }) : pin(question, reply)}>
              {pinned ? 'Pinned' : 'Pin this answer'}
            </button>
          );
        }}>
        <p className="file">{fileName}</p>
        {!isProcessing && !isFailed && <MissingParts warnings={results.upload_warnings} />}
        {message && <div className="first"><h1>{message[0]}</h1><p role={isProcessing ? 'status' : undefined}>{message[1]}</p></div>}
      </Thread>
      {!isFailed && (
        <div>
          {messages.length === 0 && !isProcessing && (
            <div className="starters">{FIRST_QUESTIONS.map(text => <button key={text} type="button" onClick={() => ask(text)}>{text}</button>)}</div>
          )}
          <AskBar placeholder="Ask your files" draft={draft} onDraft={setDraft} busy={asking || isProcessing} onAsk={ask} />
        </div>
      )}
    </>
  );

  return (
    <WorkspaceShell workspace={WORKSPACE} tabs={chatId ? TABS : []} tab={tab} onTab={setTab}
      onNavigateHome={onNavigateHome} onNavigate={onNavigate} onSignOut={onSignOut}
      list={(closeList) => (
        <GeneralSideBar chats={chats} chatId={chatId} setChats={setChats} setChatId={setChatId} setMessages={setMessages} setError={setError}
          onSelectionIntent={() => { upload.invalidate(); closeList(); }} />
      )}>
      <div className="stage">
        {error && <div className="notice" role="alert"><p>{error}</p><button type="button" onClick={() => setError(null)}>Dismiss</button></div>}
        {!chatId ? <UploadPage title="Start a new chat" text="Add a file and ask about it. Every answer shows where it came from." upload={upload} />
          : tab === 'pins' ? <PinnedAnswers pins={pins} fileName={fileName} onUnpin={unpin} onOpenSource={setSource} /> : chat}
      </div>
      {source && <SourcePanel key={`${source.name}-${source.citation.page}-${source.citation.text}`} {...source} onClose={() => setSource(null)} />}
      {toast && <p className="toast" role="status">{toast}</p>}
    </WorkspaceShell>
  );
}

export default GeneralWorkspace;
