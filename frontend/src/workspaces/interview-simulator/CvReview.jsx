function Lines({ title, items, note, empty, fileName }) {
  return (
    <section>
      <h2>{title}</h2>
      {items.length === 0 && <p className="quiet">{empty}</p>}
      <ul>
        {items.map((item, index) => (
          <li key={index}>
            <div className="slip"><small><span>{fileName}</span></small><p className="lines">{note === 'reason' ? <mark>{item.line}</mark> : item.line}</p></div>
            <p>{item[note]}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function CvReview({ strengths, toImprove, missing, unreadable, partial, chatPartial, fileName, children }) {
  return (
    <div className="view page">
      <div className="cv">
        <h1>Your CV, as an interviewer sees it</h1>
        {partial && <p className="quiet">Your CV is quite long, so only the first part was reviewed. A good CV is usually 1–2 pages.</p>}
        {chatPartial && <p className="quiet">The chat only reads the first 32,000 characters.</p>}
        {missing.length > 0 && <p className="quiet">We didn’t find these on your CV: {missing.join(', ')}.</p>}
        {unreadable && <p className="quiet">Some characters in this file couldn’t be read. Other software may have the same problem with it.</p>}
        {children}
        <Lines title="Strong lines" items={strengths} note="reason" empty="No strong lines found." fileName={fileName} />
        <Lines title="Lines to improve" items={toImprove} note="fix" empty="No lines to improve found." fileName={fileName} />
      </div>
    </div>
  );
}
