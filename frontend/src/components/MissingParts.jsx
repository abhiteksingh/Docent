export default function MissingParts({ warnings }) {
  const shown = Array.isArray(warnings) ? warnings.filter(item => typeof item === 'string') : [];
  if (!shown.length) return null;
  return <details className="gaps"><summary>Some of this file may be missing</summary><ul>{shown.map((warning, index) => <li key={index}>{warning}</li>)}</ul></details>;
}
