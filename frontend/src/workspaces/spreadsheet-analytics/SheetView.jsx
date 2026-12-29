import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import API_BASE, { authFetch, parseErrorDetail } from '../../api';

const LOAD_ERROR = "Couldn't open this sheet. Try again.";

const parseRanges = (rows) => rows ? rows.split(',').map((part) => {
  const [start, end = start] = part.split('-').map(Number);
  return [start, end];
}) : [];

const start = ({ table, rows }) => ({ table, query: rows ? `row=${parseRanges(rows)[0][0]}` : 'offset=0' });
const isNumber = (cell) => /^[-(]?\s*[$€£₹]?\s*-?[\d.,]*\d\s*%?\)?$/.test(cell);

export default function SheetView({ chatId, source, opened }) {
  const [last, setLast] = useState({ source, opened });
  const [place, setPlace] = useState(() => start(source));
  const [page, setPage] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const frame = useRef(null);

  if (source !== last.source || opened !== last.opened) {
    setLast({ source, opened });
    setPlace(start(source));
  }

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const response = await authFetch(`${API_BASE}/chats/${encodeURIComponent(chatId)}/rows?table=${place.table}&${place.query}`);
        if (!response.ok) throw new Error(await parseErrorDetail(response, LOAD_ERROR));
        const data = await response.json();
        if (cancelled) return;
        setPage({ ...data, table: place.table });
        setError(null);
      } catch (err) {
        if (!cancelled) setError(err.message || LOAD_ERROR);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [chatId, place, attempt]);

  useLayoutEffect(() => {
    const view = frame.current;
    if (!view) return;
    const row = view.querySelector('tr[data-used=true]');
    const cell = row?.querySelector('[data-main=true]');
    const number = view.querySelector('tbody th').offsetWidth;
    view.scrollTop = row ? row.offsetTop - view.clientHeight / 3 : 0;
    view.scrollLeft = cell && cell.offsetLeft + cell.offsetWidth > view.clientWidth ? cell.offsetLeft - number : 0;
  }, [page, source]);

  const failed = error && <div className="notice" role="alert"><p>{error}</p><button type="button" onClick={() => setAttempt(n => n + 1)}>Try again</button></div>;
  if (!page || page.table !== source.table) {
    return <div className="view grid">{failed || <p className="quiet" role="status">Opening the sheet</p>}</div>;
  }

  const ranges = parseRanges(source.rows);
  const isUsed = (number) => ranges.some(([from, to]) => number >= from && number <= to);
  const lastRow = page.rows.at(-1).number;
  const next = ranges.find(([, end]) => end > lastRow);
  const go = (query) => setPlace({ table: source.table, query });
  const numeric = page.columns.map((_, index) => {
    const cells = page.rows.map(row => row.cells[index]).filter(Boolean);
    return cells.length > 0 && cells.every(isNumber);
  });

  return (
    <div className="view grid">
      {failed}
      <div className="cells" ref={frame} tabIndex={0} role="region" aria-label="Sheet">
        <table>
          <thead>
            <tr>
              <th scope="col" aria-label="Row">1</th>
              {page.columns.map((column, index) => <th key={column} scope="col" className={numeric[index] ? 'number' : undefined}>{column}</th>)}
            </tr>
          </thead>
          <tbody>
            {page.rows.map((row) => {
              const used = isUsed(row.number);
              return (
                <tr key={row.number} data-used={used}>
                  <th scope="row" aria-label={used ? `Row ${row.number}, ${source.unusual ? 'unusual value' : 'used in the answer'}` : `Row ${row.number}`}>{row.number}</th>
                  {row.cells.map((cell, index) => (
                    <td key={page.columns[index]} className={numeric[index] ? 'number' : undefined} data-main={used && page.columns[index] === source.column}>{cell}</td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {(page.total > page.page_size || next) && (
        <div className="pages">
          <span>Rows {page.rows[0].number.toLocaleString()} to {lastRow.toLocaleString()} ({page.total.toLocaleString()} in all)</span>
          <button type="button" className="link" disabled={page.offset === 0} onClick={() => go(`offset=${page.offset - page.page_size}`)}>Previous</button>
          <button type="button" className="link" disabled={page.offset + page.page_size >= page.total} onClick={() => go(`offset=${page.offset + page.page_size}`)}>Next</button>
          {next && <button type="button" className="link" onClick={() => go(`row=${Math.max(next[0], lastRow + 1)}`)}>More green rows</button>}
        </div>
      )}
    </div>
  );
}
