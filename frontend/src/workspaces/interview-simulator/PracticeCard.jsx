import { useEffect, useRef, useState } from 'react';
import MarkdownContent from '../../components/MarkdownContent';
import MessageErrorBoundary from '../../components/MessageErrorBoundary';
import { smallScreen } from '../../utils/smallScreen';

const PREFIX = 'Practice question: ';
const MAX_ANSWER = 5000;

const textOf = ({ question, line, requirement }) =>
  `${PREFIX}${question}\n${line ? `From your CV: “${line}”` : `The job asks for: ${requirement}`}\n\n`;

export default function PracticeCard({ questions, fromJob, messages, busy, hidden, fileName, onSend, onAddJob }) {
  const [active, setActive] = useState(null);
  const [answer, setAnswer] = useState('');
  const [sent, setSent] = useState('');
  const [passed, setPassed] = useState([]);
  const [restarted, setRestarted] = useState(false);
  const view = useRef(null);
  const box = useRef(null);
  const feedback = useRef(null);

  const hasFeedback = (item) => messages.some(({ role, content }, index) => {
    const reply = messages[index + 1];
    return role === 'user' && content?.startsWith(textOf(item))
      && reply?.role === 'assistant' && Boolean(reply.content) && (reply.status ?? 'complete') === 'complete';
  });
  if (sent && !busy && hasFeedback(active) && !questions.some(other => textOf(other) === textOf(active))) {
    setActive(null);
    setAnswer('');
    setSent('');
  }
  const item = active ?? questions.find(other => !passed.includes(textOf(other)) && (restarted || !hasFeedback(other)));
  const number = item ? questions.findIndex(other => textOf(other) === textOf(item)) + 1 : 0;
  const reply = sent && messages[messages.findLastIndex(({ role, content }) => role === 'user' && content === sent) + 1]?.content;

  const place = `${sent && 'feedback'}${passed.length}`;
  const lastPlace = useRef(place);
  useEffect(() => {
    if (lastPlace.current === place) return;
    lastPlace.current = place;
    if (sent) feedback.current.focus();
    else {
      view.current.scrollTop = 0;
      if (!smallScreen()) box.current?.focus();
    }
  }, [place, sent]);

  const goOn = () => {
    setPassed([...passed, textOf(item)]);
    setActive(null);
    setAnswer('');
    setSent('');
  };

  const send = async (event) => {
    event.preventDefault();
    if (!answer.trim() || busy) return;
    const message = `${textOf(item)}My answer: ${answer.trim()}`;
    setActive(item);
    setSent(message);
    if (!await onSend(message)) setSent('');
  };

  const addJob = <button type="button" className="link" onClick={onAddJob}>Add the job advert</button>;

  return (
    <section className="view room" aria-label="Practice" hidden={hidden} ref={view}>
      {!item ? (
        <div className="finished">
          <h1>That’s all the questions</h1>
          <p>{fromJob ? 'You can go through them again, or compare another job.' : 'Going for a particular job? You’ll get questions about it too.'}</p>
          <div className="steps">
            <button type="button" className="do" onClick={() => { setPassed([]); setRestarted(true); }}>Start again</button>
            {!fromJob && addJob}
          </div>
        </div>
      ) : (
        <div className="pair">
          <div className="face" key={textOf(item)}>
            <div>
              <p>{number ? `Question ${number} of ${questions.length}` : 'Your question'}</p>
              <h1>{item.question}</h1>
            </div>
            <div>
              <p>{item.line ? 'Asked because your CV says' : 'Asked because the job asks for'}</p>
              <div className="slip">
                <small><span>{item.line ? fileName : 'Job advert'}</span></small>
                <p className="lines"><mark>{item.line || item.requirement}</mark></p>
              </div>
            </div>
          </div>
          {sent ? (
            <div className="yours">
              <h2>You said</h2>
              <p className="mine">{answer.trim()}</p>
              <h2 ref={feedback} tabIndex={-1}>Feedback</h2>
              {reply
                ? <div className="answer"><MessageErrorBoundary fallbackText={reply}><MarkdownContent content={reply} /></MessageErrorBoundary></div>
                : <p className="quiet" role="status">Reading your answer</p>}
              {!busy && (
                <div className="steps">
                  <button type="button" className="do" onClick={goOn}>Next question</button>
                  <button type="button" className="link" onClick={() => setSent('')}>Try again</button>
                </div>
              )}
            </div>
          ) : (
            <form className="yours" onSubmit={send}>
              <textarea ref={box} className="write" aria-label="Your answer" value={answer} maxLength={MAX_ANSWER} placeholder="Write what you’d say in the interview"
                onChange={(event) => { setActive(item); setAnswer(event.target.value); }} />
              <div className="steps">
                <button type="submit" className="do" disabled={!answer.trim() || busy}>Get feedback</button>
                <button type="button" className="link" onClick={goOn}>Skip</button>
              </div>
              {item.tip && <p className="quiet">Tip: {item.tip}</p>}
              {!fromJob && <p className="quiet">Going for a particular job? {addJob}</p>}
            </form>
          )}
        </div>
      )}
    </section>
  );
}
