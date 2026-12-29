import { useState } from 'react';
import MarkdownContent from './MarkdownContent';
import MessageErrorBoundary from './MessageErrorBoundary';
import { citationLocation, sourceText } from '../utils/citationLocation';

const LONG_QUESTION = 180;
const LONG_SOURCE = 300;

function Question({ text }) {
  const [open, setOpen] = useState(false);
  if (text.length <= LONG_QUESTION) return <h2>{text}</h2>;
  return (
    <>
      <h2 className={open ? '' : 'folded'}>{text}</h2>
      <button type="button" className="fold" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Show less' : 'Show all'}</button>
    </>
  );
}

export default function Exchange({ question, answer, citations = [], status, waiting, fileName, onOpenSource, children }) {
  const sources = [...citations].sort((a, b) => (Number(a.page) || 0) - (Number(b.page) || 0));
  const nameOf = (source) => {
    const twin = source.source_id && citations.some(other => other.filename === source.filename && other.source_id && other.source_id !== source.source_id);
    return `${source.filename || fileName}${source.sheet ? `, ${source.sheet}` : ''}${twin ? `, file ${source.source_id.replace(/^file-/, '')}` : ''}`;
  };
  const open = (source) => onOpenSource({ citation: source, name: nameOf(source) });
  const stopped = status === 'interrupted' || status === 'disconnected';

  return (
    <article className="exchange">
      <div>
        {question && <Question text={question} />}
        {answer
          ? <div className="answer"><MessageErrorBoundary fallbackText={answer}><MarkdownContent content={answer} citations={citations} onSelectCitation={open} /></MessageErrorBoundary></div>
          : <p className="quiet" role={waiting ? 'status' : undefined}>{waiting ? 'Reading your files' : 'There is no answer here. Try asking again.'}</p>}
        {answer && !waiting && status === 'error' && <p className="quiet">Something went wrong with this answer. Try asking again.</p>}
        {answer && !waiting && stopped && <p className="quiet">This answer was cut short.</p>}
        {children}
      </div>
      <div className="slips">
        {sources.map((source, index) => {
          const text = sourceText(source);
          return (
            <button type="button" className="slip" key={index} onClick={() => open(source)}>
              <small><span>{nameOf(source)}</span><span>{citationLocation(source)}</span></small>
              <span className={text.length > LONG_SOURCE ? 'words long' : 'words'}>{text}</span>
              {text.length > LONG_SOURCE && <span className="more">Read all of it</span>}
            </button>
          );
        })}
      </div>
    </article>
  );
}
