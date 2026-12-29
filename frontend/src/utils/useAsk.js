import { useEffect, useRef, useState } from 'react';
import { streamChat } from '../stream';

export function useAsk(workspace, { chatId, setMessages, setError }) {
  const [asking, setAsking] = useState(false);
  const [drafts, setDrafts] = useState({});
  const running = useRef(null);

  useEffect(() => () => {
    running.current?.abort();
    running.current = null;
    setAsking(false);
  }, [chatId]);

  const ask = async (question) => {
    if (running.current) return false;
    const controller = new AbortController();
    running.current = controller;
    let complete = false;
    setError(null);
    setAsking(true);
    setMessages(prev => [...prev, { role: "user", content: question }, { role: "assistant", content: "", citations: [] }]);

    const updateAnswer = (change) => setMessages(prev => {
      const last = prev.at(-1);
      return last?.role === "assistant" ? [...prev.slice(0, -1), { ...last, ...change(last) }] : prev;
    });
    await streamChat({ chat_id: chatId, question, page: null, workspace_type: workspace }, {
      signal: controller.signal,
      onToken: (token, options) => updateAnswer(last => ({ content: options?.replace ? token : last.content + token })),
      onCitations: (citations) => updateAnswer(() => ({ citations })),
      onError: setError,
      onDone: (result) => {
        complete = Boolean(result?.ok);
        if (running.current !== controller) return;
        running.current = null;
        setAsking(false);
      }
    });
    return complete;
  };

  const setDraft = (text) => setDrafts(prev => ({ ...prev, [chatId]: text }));
  return { ask, asking, draft: drafts[chatId] || '', setDraft };
}
