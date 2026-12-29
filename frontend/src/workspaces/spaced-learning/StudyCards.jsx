import { useEffect, useRef, useState } from 'react';
import FileLine from '../../components/FileLine';
import { smallScreen } from '../../utils/smallScreen';
import { daysUntil, inDays, isDue, localToday } from './dueDates';

const GRADES = [['Again', 'I forgot it'], ['Hard', 'I got part of it'], ['Good', 'I had to think'], ['Easy', 'I knew it']];

export default function StudyCards({ cards, hidden, onRate, children }) {
  const [draft, setDraft] = useState('');
  const [shownId, setShownId] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState('');
  const box = useRef(null);
  const answer = useRef(null);

  const today = localToday();
  const due = cards.filter((card) => isDue(card, today));
  const card = due[0];
  const shown = card !== undefined && shownId === card.id;

  const wasShown = useRef(false);
  useEffect(() => {
    if (wasShown.current === shown) return;
    wasShown.current = shown;
    if (shown) answer.current.focus();
    else if (!smallScreen()) box.current?.focus();
  }, [shown]);

  const rate = async (grade) => {
    setSaving(true);
    const result = await onRate(card.id, grade);
    setSaving(false);
    if (!result) return;
    setDraft('');
    setShownId(null);
    const days = daysUntil(result.due, today);
    const start = result.grade === grade ? 'Saved.' : 'You already rated that card.';
    setSaved(`${start} ${days > 0 ? `It comes back ${inDays(days)}.` : 'You’ll see it again today.'}`);
  };

  return (
    <div className="view practise" hidden={hidden}>
      <div>
        <div className="study" data-shown={shown}>
          {!card ? (
            <div className="card done">
              <h1>Nothing due today</h1>
              <p>Next card {inDays(Math.min(...cards.map((c) => daysUntil(c.due, today))))}.</p>
            </div>
          ) : (
            <>
              <div className="pile" data-under={Math.min(due.length - 1, 2)}>
                <div className="card" key={card.id}>
                  <p>{due.length} due today</p>
                  <h1>{card.question}</h1>
                  {!shown && (
                    <>
                      <textarea ref={box} aria-label="Your answer" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Write what you remember" />
                      <button type="button" className="do" onClick={() => setShownId(card.id)}>Show answer</button>
                    </>
                  )}
                  {shown && draft.trim() && <><h2>You wrote</h2><p className="mine">{draft}</p></>}
                </div>
              </div>
              {shown && (
                <>
                  <div className="reveal">
                    <h2 ref={answer} tabIndex={-1}>{card.answer}</h2>
                    {card.sources.map((source, index) => <FileLine key={index} line={source} />)}
                  </div>
                  <div className="rate" role="group" aria-label="How well did you remember it?">
                    <h2>How well did you remember it?</h2>
                    {GRADES.map(([grade, meaning]) => (
                      <button key={grade} type="button" aria-label={grade} disabled={saving} onClick={() => rate(grade)}>{grade}<small>{meaning}</small></button>
                    ))}
                  </div>
                </>
              )}
            </>
          )}
        </div>
        <div className="under">
          <p role="status">{saved}</p>
          {children}
        </div>
      </div>
    </div>
  );
}
