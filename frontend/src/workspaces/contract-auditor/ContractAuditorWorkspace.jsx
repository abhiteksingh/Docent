import { useRef, useState } from 'react';
import WorkspaceShell from '../../components/WorkspaceShell';
import AskBar from '../../components/AskBar';
import ChatPanel from '../../components/ChatPanel';
import MissingParts from '../../components/MissingParts';
import SourcePanel from '../../components/SourcePanel';
import UploadPage from '../../components/UploadPage';
import ContractAuditorSideBar from './ContractAuditorSideBar';
import ContractReviewPanel from './ContractReviewPanel';
import { parseResults, unreadable } from '../../utils/analysis';
import { smallScreen } from '../../utils/smallScreen';
import { useAsk } from '../../utils/useAsk';
import { useUpload } from '../../utils/useUpload';

const WORKSPACE = 'contract-auditor';
const TABS = [['checks', 'Things to check'], ['dates', 'Dates']];
const FIRST_QUESTIONS = ['What are the biggest risks for me?', 'How can I end this contract?', 'What do I have to do, and by when?'];

function ContractAuditorWorkspace({ chatId, setChatId, messages, setMessages, chats, setChats, onNavigateHome, onNavigate, onSignOut }) {
  const [error, setError] = useState(null);
  const [source, setSource] = useState(null);
  const [tab, setTab] = useState('checks');
  const [chatOpen, setChatOpen] = useState(false);
  const chatButton = useRef(null);

  const [prevChatId, setPrevChatId] = useState(chatId);
  if (chatId !== prevChatId) {
    setPrevChatId(chatId);
    setError(null);
    setSource(null);
    setTab('checks');
    setChatOpen(false);
  }

  const currentChat = chats.find(c => c.chat_id === chatId);
  const fileName = currentChat?.title || 'Your contract';
  const isProcessing = currentChat?.status === 'processing';
  const isFailed = currentChat?.status === 'failed';
  const ready = Boolean(chatId) && !isProcessing && !isFailed;
  const results = parseResults(currentChat?.analysis_results_json);
  const items = (Array.isArray(results[tab]) ? results[tab] : []);

  const upload = useUpload(WORKSPACE, { chatId, setChatId, setMessages, setChats, setError });
  const { ask: send, asking, draft, setDraft } = useAsk(WORKSPACE, { chatId, setMessages, setError });
  const ask = (question) => { setChatOpen(true); send(question); };
  const closeChat = () => {
    setChatOpen(false);
    setTimeout(() => chatButton.current?.focus());
  };

  let message = null;
  if (isProcessing) message = ['Reading your contract', 'This can take a minute.'];
  else if (isFailed) message = unreadable(results);
  else if (!currentChat?.analysis_results_json) message = ['Opening your contract', 'One moment.'];
  else if (results.audit_status !== 'ok') message = ['The review didn’t finish', 'Upload the contract again to retry. You can still ask questions about it.'];
  else if (!items.length) message = tab === 'checks'
    ? ['We didn’t spot anything to check', 'The review can miss things. Read the contract before you sign.']
    : ['We didn’t find any dates', 'The review can miss things. Ask about any date you expected to see.'];

  const reviewed = results.audit_status !== 'failed';
  const notes = ready && currentChat.analysis_results_json && (
    <>
      {reviewed && results.review_truncated === true && <p>The automatic review didn’t read every line of this contract. Ask about anything it may have missed.</p>}
      {reviewed && typeof results.review_truncated !== 'boolean' && <p>Coverage information is unavailable for this saved review.</p>}
      <MissingParts warnings={results.upload_warnings} />
    </>
  );

  return (
    <WorkspaceShell workspace={WORKSPACE} tabs={ready ? TABS : []} tab={tab} onTab={setTab}
      onNavigateHome={onNavigateHome} onNavigate={onNavigate} onSignOut={onSignOut}
      action={ready && !chatOpen && <button type="button" className="link action" ref={chatButton} onClick={() => setChatOpen(true)}>Open chat</button>}
      list={(closeList) => (
        <ContractAuditorSideBar chats={chats} chatId={chatId} setChats={setChats} setChatId={setChatId} setMessages={setMessages} setError={setError}
          onSelectionIntent={() => { upload.invalidate(); closeList(); }} />
      )}
      panel={ready && (
        <ChatPanel key={chatId} open={chatOpen} onClose={closeChat} messages={messages} asking={asking} onAsk={ask} draft={draft} onDraft={setDraft}
          placeholder="Ask about this contract" starters={FIRST_QUESTIONS} fileName={fileName} onOpenSource={setSource} />
      )}>
      <div className="stage" inert={chatOpen && smallScreen()}>
        {error && <div className="notice" role="alert"><p>{error}</p><button type="button" onClick={() => setError(null)}>Dismiss</button></div>}
        {!chatId && <UploadPage title="Add a contract" text="Docent lists what to check before you sign and finds the dates. It never changes your file." upload={upload} />}
        {chatId && message && <div className="view page"><div><h1>{message[0]}</h1><p role={isProcessing ? 'status' : undefined}>{message[1]}</p>{notes}</div></div>}
        {chatId && !message && <ContractReviewPanel key={`${chatId}-${tab}`} panel={tab} items={items} fileName={fileName} notes={notes} asking={asking} onAsk={ask} />}
        {ready && !chatOpen && <AskBar placeholder="Ask about this contract" draft={draft} onDraft={setDraft} busy={asking} onAsk={ask} />}
      </div>
      {source && <SourcePanel key={`${source.name}-${source.citation.page}-${source.citation.text}`} {...source} onClose={() => setSource(null)} />}
    </WorkspaceShell>
  );
}

export default ContractAuditorWorkspace;
