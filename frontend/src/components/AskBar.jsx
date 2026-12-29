import { useEffect, useLayoutEffect, useRef } from 'react';

const fit = (box) => {
  box.style.height = 'auto';
  box.style.height = `${box.scrollHeight}px`;
};

export default function AskBar({ placeholder, draft, onDraft, busy, onAsk }) {
  const box = useRef(null);

  useLayoutEffect(() => fit(box.current), [draft]);
  useEffect(() => {
    if (typeof ResizeObserver === 'undefined') return;
    const element = box.current;
    let width = 0;
    const watch = new ResizeObserver(([{ contentRect }]) => {
      if (contentRect.width === width) return;
      width = contentRect.width;
      fit(element);
    });
    watch.observe(element);
    return () => watch.disconnect();
  }, []);

  const send = (event) => {
    event.preventDefault();
    if (busy || !draft.trim()) return;
    onAsk(draft.trim());
    onDraft('');
  };

  return (
    <div className="ask">
      <form onSubmit={send}>
        <textarea ref={box} rows={1} value={draft} placeholder={placeholder} aria-label={placeholder}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) send(event); }} />
        <button type="submit" className="do" disabled={busy || !draft.trim()}>Ask</button>
      </form>
      <p>AI can make mistakes, so check the source.</p>
    </div>
  );
}
