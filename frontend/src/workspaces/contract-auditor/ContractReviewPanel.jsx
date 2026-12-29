import { useState } from 'react';
import FileLine from '../../components/FileLine';
import { smallScreen } from '../../utils/smallScreen';

const MAX_CLAUSE = 1500;

function CopyButton({ text }) {
  const [state, setState] = useState('Copy this wording');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState('Copied');
    } catch {
      setState('Couldn’t copy');
    }
    setTimeout(() => setState('Copy this wording'), 2000);
  };
  return <button type="button" className="do" onClick={copy}>{state}</button>;
}

export default function ContractReviewPanel({ panel, items, fileName, notes, asking, onAsk }) {
  const [open, setOpen] = useState(() => smallScreen() ? null : 0);
  const isChecks = panel === 'checks';
  const ask = ({ title, lines }) => onAsk(`Explain “${title}” in this contract. It says: “${lines.map(line => line.text).join(' […] ').slice(0, MAX_CLAUSE)}”`);

  return (
    <div className="view review">
      <div>
        <h1>{isChecks ? `${items.length} ${items.length === 1 ? 'thing' : 'things'} to check before you sign` : 'Dates in this contract'}</h1>
        {notes}
        <ul className="points" style={{ '--rows': items.length }}>
          {items.map((item, index) => (
            <li key={index}>
              <button type="button" className="point" aria-expanded={open === index} onClick={() => setOpen(open === index && smallScreen() ? null : index)}>
                {isChecks ? item.title : item.when}
                {!isChecks && <small>{item.what}</small>}
              </button>
              {open === index && (
                <div className="detail">
                  {isChecks && <p>{item.kind === 'contradiction' ? 'These lines may not fit together. Ask which one applies before you sign.' : item.why}</p>}
                  {item.lines.map((line, position) => <FileLine key={position} line={line} fileName={fileName} />)}
                  {isChecks && item.wording && <div><h2>You could ask for this instead</h2><p className="wording">{item.wording}</p></div>}
                  {isChecks && (
                    <div className="steps">
                      {item.wording && <CopyButton text={item.wording} />}
                      <button type="button" className="link" disabled={asking} onClick={() => ask(item)}>Ask about this</button>
                    </div>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
        <p className="quiet">The review can miss things. Read the contract before you sign.</p>
      </div>
    </div>
  );
}
