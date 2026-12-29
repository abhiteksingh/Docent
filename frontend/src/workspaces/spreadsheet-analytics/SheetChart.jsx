import { useState } from 'react';
import { showNumber } from './showNumber';

const TICKS = 4;
const short = (value) => Math.abs(value) < 10_000 ? showNumber(value) : value.toLocaleString(undefined, { notation: 'compact' });

const roundTicks = (values) => {
  const low = Math.min(0, ...values), high = Math.max(0, ...values);
  const rough = (high - low) / TICKS || 1;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].find(size => size * power >= rough) * power;
  const from = Math.floor(low / step), to = Math.max(from + 1, Math.ceil(high / step));
  return Array.from({ length: to - from + 1 }, (_, index) => (from + index) * step);
};

const dayName = (label) => {
  const [, year, month, day] = /^(\d{4})-(\d\d)(?:-(\d\d))?$/.exec(label) || [];
  if (!year) return label;
  return new Date(Date.UTC(year, month - 1, day || 1)).toLocaleDateString(undefined, { timeZone: 'UTC', year: 'numeric', month: 'short', day: day && 'numeric' });
};

function Bars({ points }) {
  const values = points.map(point => point.y);
  const low = Math.min(0, ...values), size = Math.max(0, ...values) - low || 1;
  return (
    <ul className="bars">
      {points.map(({ label, y }) => (
        <li key={label}>
          <span>{label}</span>
          <i data-below={y < 0}><i style={{ left: `${(Math.min(0, y) - low) / size * 100}%`, width: `${Math.abs(y) / size * 100}%` }} /></i>
          <b>{showNumber(y)}</b>
        </li>
      ))}
    </ul>
  );
}

function Line({ points }) {
  const [active, setActive] = useState(null);
  const ticks = roundTicks(points.map(point => point.y));
  const bottom = ticks[0], size = ticks.at(-1) - bottom;
  const x = (index) => points.length > 1 ? index / (points.length - 1) * 100 : 50;
  const y = (value) => 100 - (value - bottom) / size * 100;
  const path = points.map((point, index) => `${index ? 'L' : 'M'}${x(index)} ${y(point.y)}`).join('');
  const pick = (event) => {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    setActive(Math.min(points.length - 1, Math.max(0, Math.round((event.clientX - left) / width * (points.length - 1)))));
  };
  const ends = [...new Set([0, points.length > 4 ? Math.floor((points.length - 1) / 2) : 0, points.length - 1])];
  return (
    <div className="plot">
      {ticks.map(tick => <div className="tick" key={tick} style={{ top: `${y(tick)}%` }}><span>{short(tick)}</span></div>)}
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path className="area" d={`${path}L${x(points.length - 1)} ${y(0)}L${x(0)} ${y(0)}Z`} />
        <path className="stroke" d={path} />
      </svg>
      {ends.map((index) => <span className="end" key={index} style={{ left: `${x(index)}%`, translate: `-${x(index)}% 0` }}>{points[index].label}</span>)}
      <div className="hits" onPointerMove={pick} onPointerDown={pick} onPointerLeave={() => setActive(null)} />
      {active !== null && (
        <>
          <div className="cross" style={{ left: `${x(active)}%` }} />
          <div className="dot" style={{ left: `${x(active)}%`, top: `${y(points[active].y)}%` }} />
          <div className="tip" style={{ left: `${x(active)}%`, translate: `-${x(active)}% 0` }}><b>{showNumber(points[active].y)}</b>{points[active].label}</div>
        </>
      )}
    </div>
  );
}

export default function SheetChart({ metric, trend, type, grouping, where }) {
  const [, column, step] = /^Grouped by (.*?)(?: \(by (Year|Month)\))?$/.exec(grouping || '') || [];
  if (!trend.length) {
    return (
      <div className="view page">
        <div>
          <h1>There is no chart for this sheet</h1>
          <p>{type === 'unclear' ? `The order of the dates in “${column}” isn’t certain, so a line could be wrong.` : 'It needs a column of numbers to draw.'} You can still ask about it.</p>
        </div>
      </div>
    );
  }
  const inOrder = type === 'row_order';
  const points = trend.map((point, index) => ({ y: Number(point.y), label: inOrder ? `Value ${index + 1}` : type === 'date' ? dayName(String(point.label)) : String(point.label) }));
  const title = inOrder ? `${metric}, from top to bottom` : step ? `${metric} for each ${step.toLowerCase()}` : `${metric} by ${column}`;
  const about = inOrder ? `The first ${points.length} numbers in that column${where}.`
    : `The ${metric} numbers${where}, added up for each ${step ? step.toLowerCase() : column}.${type === 'category' && points.length === 15 ? ' These are the 15 biggest.' : ''}`;
  return (
    <div className="view page">
      <div className="chart">
        <h1>{title}</h1>
        <p>{about}</p>
        {type === 'category' ? <Bars points={points} /> : (
          <>
            <Line points={points} />
            <details className="gaps">
              <summary>Show the numbers</summary>
              <table><tbody>{points.map(({ label, y }, index) => <tr key={index}><th scope="row">{label}</th><td>{showNumber(y)}</td></tr>)}</tbody></table>
            </details>
          </>
        )}
      </div>
    </div>
  );
}
