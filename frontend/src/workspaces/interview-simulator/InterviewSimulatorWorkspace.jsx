import { Fragment, useRef, useState } from 'react';
import WorkspaceShell from '../../components/WorkspaceShell';
import AskBar from '../../components/AskBar';
import ChatPanel from '../../components/ChatPanel';
import MissingParts from '../../components/MissingParts';
import SourcePanel from '../../components/SourcePanel';
import UploadPage from '../../components/UploadPage';
import InterviewSimulatorSideBar from './InterviewSimulatorSideBar';
import CvReview from './CvReview';
import JobMatch from './JobMatch';
import PracticeCard from './PracticeCard';
import { parseResults, unreadable } from '../../utils/analysis';
import { smallScreen } from '../../utils/smallScreen';
import { useAsk } from '../../utils/useAsk';
import { useUpload } from '../../utils/useUpload';

const WORKSPACE = 'interview-simulator';
const TABS = [['practise', 'Practise'], ['cv', 'Your CV'], ['job', 'The job']];
const FIRST_QUESTIONS = ['What is my weakest line?', 'How should I introduce myself?', 'What will they ask me about?'];
const list = (value) => Array.isArray(value) ? value : [];

function InterviewSimulatorWorkspace({ chatId, setChatId, messages, setMessages, chats, setChats, onNavigateHome, onNavigate, onSignOut }) {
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
  const rows = list(results.job_match);

  const jobQuestions = rows.filter(row => row.practice).map(({ practice, line, requirement }) => ({ question: practice, line, requirement }));
  const fromJob = jobQuestions.length > 0;
  const questions = fromJob ? jobQuestions
    : list(results.star_targets).map(target => ({ question: target.target_situation, line: target.topic, tip: target.coaching_tip }));

  const upload = useUpload(WORKSPACE, { chatId, setChatId, setMessages, setChats, setError });
  const { ask: send, asking, draft, setDraft } = useAsk(WORKSPACE, { chatId, setMessages, setError });
  const ask = (question) => { setChatOpen(true); send(question); };
  const closeChat = () => {
    setChatOpen(false);
    setTimeout(() => chatButton.current?.focus());
  };

  let message = null;
  if (isProcessing) message = ['Reading your CV', 'This can take a minute.'];
  else if (isFailed) message = unreadable(results);
  else if (!currentChat?.analysis_results_json) message = ['Opening your CV', 'One moment.'];

  let noReview = null;
  if (results.audit_status === 'cannot_analyze') noReview = ['This doesn’t look like a CV', 'Upload one with your experience, education and skills, as a PDF, Word or text file.'];
  else if (results.audit_status !== 'ok') noReview = ['We couldn’t review your CV this time', 'Upload it again to retry. You can also add a job advert to get questions, or ask in the chat.'];
  const noQuestions = questions.length > 0 ? null : noReview || ['There are no questions for this CV', 'Add a job advert to get some.'];
  const instead = message || (tab === 'practise' && noQuestions) || (tab === 'cv' && noReview);

  return (
    <WorkspaceShell workspace={WORKSPACE} tabs={chatId && !message ? TABS : []} tab={tab} onTab={setTab}
      onNavigateHome={onNavigateHome} onNavigate={onNavigate} onSignOut={onSignOut}
      action={ready && !chatOpen && <button type="button" className="link action" ref={chatButton} onClick={() => setChatOpen(true)}>Open chat</button>}
      list={(closeList) => (
        <InterviewSimulatorSideBar chats={chats} chatId={chatId} setChats={setChats} setChatId={setChatId} setMessages={setMessages} setError={setError}
          onSelectionIntent={() => { upload.invalidate(); closeList(); }} />
      )}
      panel={ready && (
        <ChatPanel key={chatId} open={chatOpen} onClose={closeChat} messages={messages} asking={asking} onAsk={ask} draft={draft} onDraft={setDraft}
          placeholder="Ask about your CV" starters={FIRST_QUESTIONS} fileName={currentChat?.title} onOpenSource={setSource} />
      )}>
      <div className="stage" inert={chatOpen && smallScreen()}>
        {error && <div className="notice" role="alert"><p>{error}</p><button type="button" onClick={() => setError(null)}>Dismiss</button></div>}
        {!chatId && <UploadPage title="Prepare for an interview" text="Add your CV first. You can add the job advert afterwards, or practise without one." types="PDF, Word or text" upload={upload} />}
        {chatId && instead && (
          <div className="view page"><div>
            <h1>{instead[0]}</h1><p role={isProcessing ? 'status' : undefined}>{instead[1]}</p>
            {ready && !message && <MissingParts warnings={results.upload_warnings} />}
          </div></div>
        )}
        {chatId && !message && (
          <Fragment key={chatId}>
            {!noQuestions && (
              <PracticeCard questions={questions} fromJob={fromJob} messages={messages} busy={asking} hidden={tab !== 'practise'}
                fileName={currentChat.title} onSend={send} onAddJob={() => setTab('job')} />
            )}
            {tab === 'cv' && !noReview && (
              <CvReview strengths={list(results.cv_analysis?.strengths)} toImprove={list(results.cv_analysis?.vague_claims)}
                missing={list(results.ats_checklist?.missing_sections)} unreadable={Boolean(results.ats_checklist?.encoding_warning)}
                partial={Boolean(results.initial_review_truncated)} chatPartial={Boolean(results.context_truncated)} fileName={currentChat.title}>
                <MissingParts warnings={results.upload_warnings} />
              </CvReview>
            )}
            <JobMatch chatId={chatId} setChats={setChats} rows={rows} partial={Boolean(results.initial_review_truncated)} hidden={tab !== 'job'}
              onPractise={() => setTab('practise')} />
          </Fragment>
        )}
        {ready && !chatOpen && (message || instead || tab === 'cv') && <AskBar placeholder="Ask about your CV" draft={draft} onDraft={setDraft} busy={asking} onAsk={ask} />}
      </div>
      {source && <SourcePanel key={`${source.name}-${source.citation.page}-${source.citation.text}`} {...source} onClose={() => setSource(null)} />}
    </WorkspaceShell>
  );
}

export default InterviewSimulatorWorkspace;
