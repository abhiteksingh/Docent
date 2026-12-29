import { useEffect, useRef } from 'react';
import Exchange from './Exchange';

const toExchanges = (messages) => messages.reduce((exchanges, message) => {
  if (message.role === 'user') return [...exchanges, { question: message.content }];
  const last = exchanges.at(-1);
  return last && !last.reply ? [...exchanges.slice(0, -1), { ...last, reply: message }] : [...exchanges, { question: '', reply: message }];
}, []);

export default function Thread({ messages, asking, shown = true, fileName, onOpenSource, actions, children }) {
  const view = useRef(null);
  const exchanges = toExchanges(messages);
  const wasAsking = useRef(false);

  useEffect(() => {
    const last = view.current.querySelector('.exchange:last-child');
    if (!shown || !last) return;
    const top = view.current.scrollTop + last.getBoundingClientRect().top - view.current.getBoundingClientRect().top;
    view.current.scrollTo?.({ top: exchanges.length > 1 ? top : 0, behavior: wasAsking.current ? 'smooth' : 'auto' });
    wasAsking.current = true;
  }, [exchanges.length, shown]);

  return (
    <div className="view thread" ref={view}>
      <div data-many={exchanges.length > 1}>
        {children}
        {exchanges.map(({ question, reply }, index) => {
          const waiting = asking && index === exchanges.length - 1;
          return (
            <Exchange key={index} question={question} answer={reply?.content} citations={reply?.citations} status={reply?.status}
              waiting={waiting} fileName={fileName} onOpenSource={onOpenSource}>
              {reply?.content && !waiting && actions?.(question, reply)}
            </Exchange>
          );
        })}
      </div>
    </div>
  );
}
