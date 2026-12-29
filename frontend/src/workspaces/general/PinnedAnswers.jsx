import { useState } from 'react';
import Exchange from '../../components/Exchange';
import { citationLocation } from '../../utils/citationLocation';

const asText = (pins, fileName) => pins.map(({ question, answer, citations = [] }) => {
  const sources = citations.map(source => `${source.filename || fileName}, ${citationLocation(source)}`);
  return `${question}\n\n${answer}\n\nSources: ${sources.join('; ') || 'none'}`;
}).join('\n\n---\n\n');

export default function PinnedAnswers({ pins, fileName, onUnpin, onOpenSource }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(asText(pins, fileName));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (error) {
      console.error('Failed to copy the pinned answers:', error);
    }
  };

  return (
    <div className="view thread">
      <div className="pins">
        <h1>Pinned answers</h1>
        <p>{pins.length ? 'Answers you wanted to keep, with their sources.' : 'Nothing yet. Choose “Pin this answer” under an answer to keep it here.'}</p>
        {pins.length > 0 && <button type="button" className="link" onClick={copy}>{copied ? 'Copied' : 'Copy all'}</button>}
        {pins.map(pin => (
          <Exchange key={pin.id} question={pin.question} answer={pin.answer} citations={pin.citations} fileName={fileName} onOpenSource={onOpenSource}>
            <button type="button" className="link" onClick={() => onUnpin(pin)}>Unpin</button>
          </Exchange>
        ))}
      </div>
    </div>
  );
}
