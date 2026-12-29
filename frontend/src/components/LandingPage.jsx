import { useEffect, useRef, useState } from 'react';
import { ROUTES } from '../routes';
import { useAuth } from '../context/AuthContext';
import { FLOATING, startScene } from '../utils/landingScene';
import { startCursorDot } from '../utils/cursorDot';
import ContactForm from './ContactForm';
import '../landing.css';

const Slip = ({ file, place, children, ...props }) => (
  <div className="sl mv" {...props}><small><span>{file}</span>{place && <span>{place}</span>}</small>{children}</div>
);
const Mark = ({ children }) => <span className="sw">{children}</span>;

const PAGES = {
  sheet: <>
    <small><span>regional-sales.xlsx</span></small><h4>Sales by region</h4>
    <table>
      <thead><tr><th>Region</th><th>Q2</th><th>Q3</th><th>Q4</th></tr></thead>
      <tbody>
        <tr><td>North</td><td>398,100</td><td>412,000</td><td>448,000</td></tr>
        <tr><td>South</td><td>371,300</td><td>365,500</td><td>351,200</td></tr>
        <tr className="hl"><td>East</td><td>287,900</td><td>298,400</td><td>342,600</td></tr>
        <tr><td>West</td><td>379,400</td><td>387,900</td><td>401,300</td></tr>
        <tr><td>Central</td><td>268,700</td><td>276,000</td><td>289,800</td></tr>
      </tbody>
    </table>
  </>,
  cv: <>
    <small><span>cv.pdf</span><span>Page 1 of 2</span></small><h3>Operations manager</h3><h4>2022 to now</h4>
    <p><mark>Lead a team of fourteen across two depots.</mark></p><p>Reduced late deliveries by changing how routes are planned.</p>
    <h4>2019 to 2022</h4><p>Shift supervisor. Trained new starters and ran the evening shift.</p>
  </>,
  study: <>
    <small><span>biology-notes.docx</span><span>Chapter 3</span></small><h3>Cellular respiration</h3>
    <p>Glucose is broken down in stages, and each stage releases some of its energy.</p>
    <p>Glycolysis takes place in the cytoplasm and makes a small amount of ATP.</p>
    <p><mark>Most ATP is made in the final stage, on the inner membrane of the mitochondria.</mark></p>
  </>,
  deal: <>
    <small><span>services-agreement.pdf</span><span>Page 9 of 11</span></small><h4>11. Liability</h4>
    <p>11.1 Nothing in this agreement limits liability for fraud.</p>
    <p><mark>11.2 The Supplier’s liability under this agreement is not limited.</mark></p>
    <h4>12. Notices</h4><p>12.1 Notices must be sent by email to the addresses given on the first page.</p>
  </>,
  slide: <>
    <small><span>board-update.pptx</span><span>Slide 6</span></small><h3>East grew fastest this quarter</h3>
    <div className="bars">{[62, 48, 40, 96, 55].map(height => <i key={height} style={{ height: `${height}%` }} />)}</div>
    <p>Growth from the third quarter to the fourth, by region.</p>
  </>,
};

const CHAPTERS = [
  {
    route: ROUTES.AUDITOR, name: 'Contracts', link: 'Look at contracts',
    about: 'Lists what to check before you sign, finds the dates and suggests wording to send back.',
    example: <>
      <h3 className="mv" data-flat="true">Your liability has no limit</h3>
      <Slip file="services-agreement.pdf" place="Page 9" data-turn="1">
        <p>11.1 Nothing in this agreement limits liability for fraud.</p>
        <p><Mark>11.2 The Supplier’s liability under this agreement is not limited.</Mark></p>
        <p>12.1 Notices must be sent by email to the addresses given on the first page.</p>
      </Slip>
    </>,
  },
  {
    route: ROUTES.ANALYTICS, name: 'Spreadsheets', title: 'Spread\u00ADsheets', link: 'Look at spreadsheets',
    about: 'Works out totals, averages and growth in code, then marks the rows it used.',
    example: <>
      <div className="mv" data-flat="true"><p className="q">Which region grew the most?</p><p className="fig">+14.8%</p></div>
      <Slip file="regional-sales.xlsx" place="Row 4" data-turn="-1">
        <table>
          <thead><tr><th>Region</th><th>Jul to Sep</th><th>Oct to Dec</th></tr></thead>
          <tbody>
            <tr><td>South</td><td>365,500</td><td>351,200</td></tr>
            <tr className="r"><td>East</td><td>298,400</td><td>342,600</td></tr>
            <tr><td>West</td><td>387,900</td><td>401,300</td></tr>
          </tbody>
        </table>
      </Slip>
    </>,
  },
  {
    route: ROUTES.LEARNING, name: 'Study', link: 'Look at study cards',
    about: 'Turns your notes into cards. Write what you remember, check it, and each card comes back when it is due.',
    example: (
      <div className="deck mv">
        <div className="cd" /><div className="cd" />
        <div className="cd back">
          <small>biology-notes.docx, chapter 3</small>
          <Mark>Most ATP is made in the final stage, on the inner membrane of the mitochondria.</Mark>
          <ul><li>Again</li><li>Hard</li><li>Good</li><li>Easy</li></ul>
        </div>
        <div className="cd"><b>Where in the cell is most of the ATP made?</b></div>
      </div>
    ),
  },
  {
    route: ROUTES.SIMULATOR, name: 'Interviews', link: 'Look at interviews', dark: true,
    about: 'Asks about the lines in your CV, one question at a time, and tells you what your answer is missing.',
    example: <>
      <h3 className="mv words" data-flat="true">
        {'How did you reduce late deliveries, and by how much?'.split(' ').map((word, i) => <span key={i}>{word} </span>)}
      </h3>
      <Slip file="cv.pdf" place="Page 1" data-turn="-1.5"><p><Mark>Reduced late deliveries by changing how routes are planned.</Mark></p></Slip>
    </>,
  },
  {
    route: ROUTES.CHAT, name: 'General chat', link: 'Look at general chat',
    about: 'For everything else. Add a few files and ask about them together.',
    example: <>
      <div className="mv" data-flat="true"><p className="q">When are we moving office?</p><h3>On Monday 1 February. Pack your desk by noon on the Friday before.</h3></div>
      <div className="two">
        <Slip file="office-move.md" data-turn="-1"><p><Mark>We move to Foundry House on Monday 1 February 2027.</Mark></p></Slip>
        <Slip file="office-move.md" data-turn="1.2"><p><Mark>Desks must be packed by noon on Friday 29 January.</Mark></p></Slip>
      </div>
    </>,
  },
];

export default function LandingPage({ onNavigate, onSignOut }) {
  const { user, openAuthModal } = useAuth();
  const [contact, setContact] = useState(false);
  const page = useRef(null);
  const dot = useRef(null);

  useEffect(() => {
    const stops = [startScene(page.current), startCursorDot(dot.current)];
    return () => stops.forEach(stop => stop());
  }, []);

  const open = (route) => {
    if (user) onNavigate(route);
    else openAuthModal({ targetRoute: route.path });
  };
  const start = <button type="button" className="btn" onClick={() => open(ROUTES.CHAT)}>{user ? 'Open Docent' : 'Try Docent'}</button>;

  return (
    <div className="landing" ref={page}>
      <main className="film">
        <div className="stage">
          <nav aria-label="Main">
            <b>Docent</b>
            <div>
              <button type="button" onClick={() => setContact(true)}>Contact</button>
              {user
                ? <button type="button" onClick={onSignOut}>Sign out</button>
                : <button type="button" onClick={() => openAuthModal()}>Sign in</button>}
              <button type="button" className="btn" onClick={() => open(ROUTES.CHAT)}>{user ? 'Open' : 'Try it'}</button>
            </div>
          </nav>
          <div className="space" aria-hidden="true">
            {FLOATING.map(([kind], i) => <div key={i} className="pg">{PAGES[kind]}<div className="fog" /></div>).reverse()}
            <div className="hp">
              <div className="glow" />
              <small><span>staff-handbook.pdf</span><span>Page 13 of 40</span></small>
              <h3>Annual leave</h3>
              <p>Leave is meant to be taken in the year it is earned.</p>
              <p className="hit"><Mark>Up to five days may be carried over with a manager’s agreement before 31 December.</Mark></p>
              <p>Days that have not been agreed are lost.</p>
              <h4>Sick leave</h4>
              <p>Tell your manager before the start of your shift, or as soon as you can. A note from a doctor is needed after seven days.</p>
              <h4>Parental leave</h4>
              <p>Speak to the people team at least fifteen weeks before the due date.</p>
              <div className="ray" /><div className="scan" /><div className="shade" />
            </div>
          </div>
          <div className="haze" aria-hidden="true" />
          <div className="say opening"><h1>Every answer has a page</h1><p>Ask your own files, and check every answer.</p>{start}</div>
          <div className="askq" aria-hidden="true"><span /><b>Ask</b></div>
          <div className="got">
            <p>Can I carry over unused leave?</p>
            <p className="big">Yes, up to five days.</p>
            <p className="also">Your manager has to agree before 31 December.</p>
            <span className="tag">staff-handbook.pdf, page 13</span>
            {start}
          </div>
          {CHAPTERS.map(({ route, name, title, about, link, dark, example }) => (
            <section key={name} className="ch" data-dark={dark}>
              <div className="t"><h2>{title || name}</h2><p>{about}</p><button type="button" className="go" onClick={() => open(route)}>{link}</button></div>
              <div className="o">{example}</div>
            </section>
          ))}
          <div className="say ending">
            <h2>Ask your own files. Check every answer.</h2>
            <p>Works with PDF, Word, PowerPoint, Excel, CSV, text and Markdown files.</p>
            {start}
          </div>
          <div className="dots" role="group" aria-label="Workspaces">
            {CHAPTERS.map(({ name }) => <button key={name} type="button">{name}</button>)}
          </div>
        </div>
      </main>
      <footer>
        <b>Docent</b>
        <div>
          <p>Sample files and answers shown. AI can make mistakes. Check the source before you rely on an answer.</p>
          <p><a href="/terms">Terms</a><a href="/privacy">Privacy</a></p>
        </div>
      </footer>
      <div className="pos" aria-hidden="true" />
      <div className="dot" ref={dot} aria-hidden="true">{Array.from({ length: 9 }, (_, i) => <i key={i} />)}</div>
      <ContactForm key={user?.id} open={contact} onClose={() => setContact(false)} />
    </div>
  );
}
