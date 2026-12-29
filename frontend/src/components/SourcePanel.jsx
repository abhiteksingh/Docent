import { useEffect, useRef, useState } from 'react';
import { citationLocation, sourceText } from '../utils/citationLocation';
import SourceText from './SourceText';

export default function SourcePanel({ citation, name, onClose }) {
  const [copied, setCopied] = useState(false);
  const closeButton = useRef(null);
  const text = sourceText(citation);

  useEffect(() => {
    const before = document.activeElement;
    closeButton.current.focus();
    return () => before?.focus?.();
  }, []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch (error) {
      console.error('Failed to copy the source:', error);
    }
  };

  return (
    <aside className="source" aria-label="Source" onKeyDown={(event) => { if (event.key === 'Escape') onClose(); }}>
      <header>
        <div><h2>{name}</h2><p>{citationLocation(citation)}</p></div>
        <button type="button" ref={closeButton} onClick={onClose}>Close</button>
      </header>
      <div className="words"><SourceText text={text} /></div>
      <footer><button type="button" className="link" onClick={copy}>{copied ? 'Copied' : 'Copy this text'}</button></footer>
    </aside>
  );
}
