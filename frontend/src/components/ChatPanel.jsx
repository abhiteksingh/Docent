import { useEffect, useRef } from 'react';
import AskBar from './AskBar';
import Thread from './Thread';
import { smallScreen } from '../utils/smallScreen';

export default function ChatPanel({ open, onClose, messages, asking, onAsk, draft, onDraft, placeholder, starters, fileName, onOpenSource }) {
  const panel = useRef(null);
  useEffect(() => {
    if (open) panel.current.querySelector(smallScreen() ? 'header button' : 'textarea').focus({ preventScroll: true });
  }, [open]);

  return (
    <aside className="chat" aria-label="Chat" ref={panel} hidden={!open} onKeyDown={(event) => { if (event.key === 'Escape') onClose(); }}>
      <header><h2>Chat</h2><button type="button" onClick={onClose}>Close</button></header>
      <Thread messages={messages} asking={asking} shown={open} fileName={fileName} onOpenSource={onOpenSource} />
      {messages.length === 0 && <div className="starters">{starters.map(text => <button key={text} type="button" onClick={() => onAsk(text)}>{text}</button>)}</div>}
      <AskBar placeholder={placeholder} draft={draft} onDraft={onDraft} busy={asking} onAsk={onAsk} />
    </aside>
  );
}
