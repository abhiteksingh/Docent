import { daysUntil, inDays, isDue, localToday } from './dueDates';

export default function CardList({ cards, examDate, onExamDate }) {
  const today = localToday();
  const wait = (card) => isDue(card, today) ? 0 : daysUntil(card.due, today);
  const sorted = [...cards].sort((a, b) => wait(a) - wait(b));
  return (
    <div className="view page">
      <div>
        <div className="exam">
          <h1>{cards.length} {cards.length === 1 ? 'card' : 'cards'}</h1>
          <label>Exam date
            <input key={examDate} type="date" defaultValue={examDate} onBlur={(e) => onExamDate(e.target)} onKeyDown={(e) => { if (e.key === 'Enter') e.target.blur(); }} />
          </label>
        </div>
        <p>{examDate ? 'Your cards come back in time for your exam.' : 'Add your exam date, and your cards will come back in time for it.'}</p>
        <ul className="cards">
          {sorted.map((card) => (
            <li key={card.id}>
              <div><b>{card.topic}</b><span>{card.question}</span></div>
              <em data-due={!wait(card)}>{wait(card) ? `Back ${inDays(wait(card))}` : 'Due today'}</em>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
