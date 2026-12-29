import { showNumber } from './showNumber';

const show = (value) => typeof value === 'number' ? showNumber(value) : String(value);

export default function UnusualValues({ outliers, total, where, onOpen }) {
  if (!outliers.length) {
    return <div className="view page"><div><h1>Nothing unusual found</h1><p>No number{where} stood out from its column. This check can miss things, so look over the sheet too.</p></div></div>;
  }
  const count = Math.max(total || 0, outliers.length);
  return (
    <div className="view page">
      <div>
        <h1>{count.toLocaleString()} unusual {count === 1 ? 'value' : 'values'}</h1>
        <p>Far from the other numbers in the same column{where}. It can be right, or a typing mistake.{count > outliers.length && ` Here are ${outliers.length} of them.`}</p>
        <ul className="odd">
          {outliers.map((item) => (
            <li key={`${item.column}-${item.row}`}>
              <button type="button" onClick={() => onOpen(item)}>
                <span>{item.column}<small>Row {item.row}</small></span>
                <b>{show(item.value)}{typeof item.upper_bound === 'number' && <small>Usually {show(item.lower_bound)} to {show(item.upper_bound)}</small>}</b>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
