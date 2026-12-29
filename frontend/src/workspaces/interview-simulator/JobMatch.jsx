import { useState } from 'react';
import API_BASE, { authFetch, parseErrorDetail } from '../../api';
import { parseResults } from '../../utils/analysis';

const MAX_ADVERT = 9000;
const FALLBACK = "Couldn't compare them this time. Please try again.";
const MATCH = { yes: 'On your CV', partly: 'Partly', no: 'Not found', unconfirmed: 'Couldn’t confirm' };

export default function JobMatch({ chatId, setChats, rows, partial, hidden, onPractise }) {
  const [advert, setAdvert] = useState('');
  const [writing, setWriting] = useState(false);
  const [comparing, setComparing] = useState(false);
  const [error, setError] = useState('');
  const length = advert.trim().length;
  const tooLong = length > MAX_ADVERT;

  const compare = async (event) => {
    event.preventDefault();
    setComparing(true);
    setError('');
    try {
      const response = await authFetch(`${API_BASE}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chatId, question: `/job_match ${advert.trim()}`, workspace_type: "interview-simulator", silent: true }),
        timeoutMs: 60000
      });
      if (!response.ok) throw new Error(await parseErrorDetail(response, FALLBACK));
      const data = await response.json();
      if (!Array.isArray(data.job_match)) throw new Error(data.answer || FALLBACK);
      setChats(prev => prev.map(chat => chat.chat_id === chatId
        ? { ...chat, analysis_results_json: JSON.stringify({ ...parseResults(chat.analysis_results_json), job_match: data.job_match }) } : chat));
      setAdvert('');
      setWriting(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setComparing(false);
    }
  };

  return (
    <div className="view page" hidden={hidden}>
      {rows.length === 0 || writing ? (
        <div>
          <h1>Which job are you going for?</h1>
          <p>Paste the advert to see how your CV fits it, and to practise questions about that job.</p>
          <form className="advert" onSubmit={compare}>
            <textarea className="write" aria-label="Job advert" placeholder="Paste the job advert" value={advert} disabled={comparing}
              onChange={(event) => { setAdvert(event.target.value); setWriting(true); }} />
            {tooLong && <p className="wrong">{`${length.toLocaleString('en-US')} / ${MAX_ADVERT.toLocaleString('en-US')} characters. Please shorten it.`}</p>}
            {error && <p className="wrong" role="alert">{error}</p>}
            <div className="steps">
              <button type="submit" className="do" disabled={!length || tooLong || comparing}>{comparing ? 'Comparing' : 'Compare with my CV'}</button>
              {rows.length > 0 && !comparing && <button type="button" className="link" onClick={() => setWriting(false)}>Back to the last job</button>}
            </div>
          </form>
        </div>
      ) : (
        <div>
          <h1>How your CV fits this job</h1>
          <p>The AI judged these, so check them against your CV.</p>
          {partial && <p className="quiet">Your CV is quite long, so only the first part was compared. A good CV is usually 1–2 pages.</p>}
          <ul className="cards">
            {rows.map((row, index) => (
              <li key={index}>
                <div>
                  <b>{row.requirement}</b>
                  {row.line && <span className="said">Your CV says: “{row.line}”</span>}
                  {row.question && <span>{row.question}</span>}
                </div>
                <em data-due={row.match === 'yes'}>{MATCH[row.match]}</em>
              </li>
            ))}
          </ul>
          <div className="steps">
            {rows.some(row => row.practice) && <button type="button" className="do" onClick={onPractise}>Practise for this job</button>}
            <button type="button" className="link" onClick={() => setWriting(true)}>Compare another job</button>
          </div>
        </div>
      )}
    </div>
  );
}
