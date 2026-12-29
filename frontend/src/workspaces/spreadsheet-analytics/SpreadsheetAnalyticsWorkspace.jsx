import { useRef, useState } from 'react';
import WorkspaceShell from '../../components/WorkspaceShell';
import AskBar from '../../components/AskBar';
import ChatPanel from '../../components/ChatPanel';
import MissingParts from '../../components/MissingParts';
import UploadPage from '../../components/UploadPage';
import SpreadsheetAnalyticsSideBar from './SpreadsheetAnalyticsSideBar';
import SheetChart from './SheetChart';
import SheetView from './SheetView';
import UnusualValues from './UnusualValues';
import { parseResults, unreadable } from '../../utils/analysis';
import { smallScreen } from '../../utils/smallScreen';
import { useAsk } from '../../utils/useAsk';
import { useUpload } from '../../utils/useUpload';

const WORKSPACE = 'spreadsheet-analytics';
const TABS = [['sheet', 'Sheet'], ['chart', 'Chart'], ['unusual', 'Unusual values']];
const FIRST_QUESTIONS = ['What are the main totals?', 'Show trends and unusual values', 'Which row has the highest value?'];

const WHOLE_SHEET = { table: 0 };

const sheetName = ({ filename, sheet }) => sheet ? `${filename}, ${sheet}` : filename;
const rowSources = (message) => (message?.citations || []).filter(citation => citation.type === 'rows');

function SpreadsheetAnalyticsWorkspace({ chatId, setChatId, messages, setMessages, chats, setChats, onNavigateHome, onNavigate, onSignOut }) {
  const [error, setError] = useState(null);
  const [tab, setTab] = useState('sheet');
  const [chatOpen, setChatOpen] = useState(false);
  const [picked, setPicked] = useState(null);
  const chatButton = useRef(null);

  const [prevChatId, setPrevChatId] = useState(chatId);
  if (chatId !== prevChatId) {
    setPrevChatId(chatId);
    setError(null);
    setTab('sheet');
    setChatOpen(false);
    setPicked(null);
  }

  const currentChat = chats.find(c => c.chat_id === chatId);
  const isProcessing = currentChat?.status === 'processing';
  const isFailed = currentChat?.status === 'failed';
  const results = parseResults(currentChat?.analysis_results_json);
  const tables = results.row_meta?.tables || [];
  const ready = Boolean(chatId) && !isProcessing && !isFailed && tables.length > 0;

  const upload = useUpload(WORKSPACE, { chatId, setChatId, setMessages, setChats, setError });
  const { ask: send, asking, draft, setDraft } = useAsk(WORKSPACE, { chatId, setMessages, setError });
  const ask = (question) => { setChatOpen(true); send(question); };
  const closeChat = () => {
    setChatOpen(false);
    setTimeout(() => chatButton.current?.focus());
  };

  const answered = asking ? messages.slice(0, -2) : messages;
  const newest = rowSources(answered.at(-1))[0];
  const shown = picked?.after === answered.length ? picked.source : newest || WHOLE_SHEET;
  const answer = messages.findIndex(message => message.citations?.includes(shown));
  const question = messages[answer - 1]?.content;
  const openInSheet = (source) => {
    setPicked({ source, after: answered.length });
    setTab('sheet');
    if (smallScreen()) setChatOpen(false);
  };

  let message = null;
  if (isProcessing) message = ['Reading your spreadsheet', 'This can take a minute.'];
  else if (isFailed) message = unreadable(results);
  else if (!currentChat?.analysis_results_json) message = ['Opening your spreadsheet', 'One moment.'];
  else if (!tables.length) message = ['There is no table in this file', 'Spreadsheets needs rows and columns, such as an Excel or CSV file. You can add this one to General chat instead.'];

  let caption = null;
  if (shown.unusual) caption = `The green row has the unusual value in ${shown.column}.`;
  else if (shown.rows) caption = `${shown.count === 1 ? 'The green row gives' : `The ${shown.count.toLocaleString()} green rows give`} the answer${question ? ` to “${question}”` : ''}.`;

  const warnings = (results.upload_warnings || []).filter(text => !String(text).startsWith('The overview covers '));
  const where = tables.length > 1 ? ` in ${sheetName(tables[0])}` : '';

  return (
    <WorkspaceShell workspace={WORKSPACE} tabs={ready ? TABS : []} tab={tab} onTab={setTab}
      onNavigateHome={onNavigateHome} onNavigate={onNavigate} onSignOut={onSignOut}
      action={ready && !chatOpen && <button type="button" className="link action" ref={chatButton} onClick={() => setChatOpen(true)}>Open chat</button>}
      list={(closeList) => (
        <SpreadsheetAnalyticsSideBar chats={chats} chatId={chatId} setChats={setChats} setChatId={setChatId} setMessages={setMessages} setError={setError}
          onSelectionIntent={() => { upload.invalidate(); closeList(); }} />
      )}
      panel={ready && (
        <ChatPanel key={chatId} open={chatOpen} onClose={closeChat} messages={messages} asking={asking} onAsk={ask} draft={draft} onDraft={setDraft}
          placeholder="Ask about this spreadsheet" starters={FIRST_QUESTIONS} fileName={currentChat.title} onOpenSource={({ citation }) => openInSheet(citation)} />
      )}>
      <div className="stage" inert={chatOpen && smallScreen()}>
        {error && <div className="notice" role="alert"><p>{error}</p><button type="button" onClick={() => setError(null)}>Dismiss</button></div>}
        {!chatId && <UploadPage title="Add a spreadsheet" text="Docent does the sums in code, and shows you the rows it used." types="Excel or CSV" upload={upload} />}
        {chatId && message && <div className="view page"><div><h1>{message[0]}</h1><p role={isProcessing ? 'status' : undefined}>{message[1]}</p></div></div>}
        {ready && tab === 'sheet' && (
          <>
            <div className="top">
              {tables.length > 1 ? (
                <select aria-label="Sheet to show" value={shown.table} onChange={(event) => openInSheet({ table: Number(event.target.value) })}>
                  {tables.map((table, index) => <option key={index} value={index}>{sheetName(table)}</option>)}
                </select>
              ) : <h1>{sheetName(tables[0])}</h1>}
              {caption && <p role="status">{caption}</p>}
              <MissingParts warnings={warnings} />
            </div>
            <SheetView key={chatId} chatId={chatId} source={shown} opened={picked} />
          </>
        )}
        {ready && tab === 'chart' && <SheetChart metric={results.target_metric} trend={results.trend || []} type={results.trend_type} grouping={results.trend_label} where={where} />}
        {ready && tab === 'unusual' && (
          <UnusualValues outliers={results.outliers || []} total={results.total_outliers} where={where}
            onOpen={({ row, column }) => openInSheet({ table: 0, rows: String(row), count: 1, column, unusual: true })} />
        )}
        {ready && !chatOpen && <AskBar placeholder="Ask about this spreadsheet" draft={draft} onDraft={setDraft} busy={asking} onAsk={ask} />}
      </div>
    </WorkspaceShell>
  );
}

export default SpreadsheetAnalyticsWorkspace;
