import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import API_BASE, { authFetch, fetchChatSummaries, parseErrorDetail } from '../api';

const capitalizeTitle = (str = "") => {
  if (!str) return "Document";
  return str.charAt(0).toUpperCase() + str.slice(1);
};

export default function ChatList({ workspace, word, chats, chatId, setChats, setChatId, setMessages, onSelectionIntent, setError = null }) {
  const [deleting, setDeleting] = useState(null);
  const selectSeqRef = useRef(0);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);
  const selectedRef = useRef(chatId);
  useLayoutEffect(() => {
    if (selectedRef.current !== chatId) {
      selectedRef.current = chatId;
      selectSeqRef.current += 1;
    }
  }, [chatId]);
  useEffect(() => () => { selectSeqRef.current += 1; }, []);

  useEffect(() => {
    let cancelled = false;
    async function fetchChats() {
      const failure = "Couldn't load your saved list. Reload the page to try again.";
      try {
        const response = await fetchChatSummaries(workspace);
        if (!response.ok) throw new Error(await parseErrorDetail(response, failure));
        const data = await response.json();
        if (!cancelled) setChats(previous => [...previous, ...data.chats.filter(item => !previous.some(chat => chat.chat_id === item.chat_id))]);
      } catch (error) {
        console.error(error);
        if (!cancelled) setError?.(error.message || failure);
      }
    }
    fetchChats();
    return () => { cancelled = true; };
  }, [setChats, setError, workspace]);

  const handleChatSelect = async (selectedId) => {
    onSelectionIntent?.();
    const seq = ++selectSeqRef.current;
    if (setError) setError(null);
    if (selectedId === chatId) return;
    try {
      const response = await authFetch(`${API_BASE}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: selectedId })
      });
      if (!response.ok) throw new Error('Could not load this chat. Click it again to retry.');
      const data = await response.json();
      if (seq !== selectSeqRef.current || !mountedRef.current) return;
      selectedRef.current = selectedId;
      setChatId(selectedId);
      setMessages(data.messages);
    } catch {
      if (seq !== selectSeqRef.current || !mountedRef.current) return;
      if (setError) setError('Could not load this chat. Click it again to retry.');
    }
  };

  const handleNewChat = () => {
    onSelectionIntent?.();
    selectedRef.current = "";
    selectSeqRef.current += 1;
    setChatId("");
    setMessages([]);
    if (setError) setError(null);
  };

  const handleDelete = async (chatIdToDelete) => {
    setDeleting(null);
    try {
      const response = await authFetch(`${API_BASE}/delete`, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chatIdToDelete })
      });
      if (!mountedRef.current) return;
      if (!response.ok) {
        const msg = await parseErrorDetail(response, "Failed to delete chat.");
        if (!mountedRef.current) return;
        if (setError) setError(msg);
        return;
      }
      selectSeqRef.current += 1;
      setChats(prev => prev.filter(chat => chat.chat_id !== chatIdToDelete));
      if (selectedRef.current === chatIdToDelete) {
        selectedRef.current = "";
        selectSeqRef.current += 1;
        setChatId("");
        setMessages([]);
      }
    } catch (error) {
      console.error(error);
      if (!mountedRef.current) return;
      if (setError) setError(error?.message || "Failed to delete chat.");
    }
  };

  return (
    <>
      <button type="button" className="new" onClick={handleNewChat}>New {word}</button>
      <h2>Your {word.endsWith('s') ? word : `${word}s`}</h2>
      <ul className="chats">
        {chats.map(({ chat_id: id, title, status }) => (
          <li key={id} data-open={chatId === id}>
            {deleting === id ? (
              <div className="sure" role="group" aria-label={`Delete ${word}?`} onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); setDeleting(null); } }}>
                <p>Delete “{capitalizeTitle(title)}” and its answers? This can’t be undone.</p>
                <div>
                  <button type="button" className="yes" onClick={() => handleDelete(id)}>Delete</button>
                  <button type="button" autoFocus onClick={() => setDeleting(null)}>Keep it</button>
                </div>
              </div>
            ) : (
              <>
                <button type="button" className="pick" aria-current={chatId === id || undefined} onClick={() => handleChatSelect(id)}>
                  {capitalizeTitle(title)}
                  {status === 'processing' && <small>Reading it now</small>}
                  {status === 'failed' && <small>Couldn’t read it</small>}
                </button>
                <button type="button" className="bin" title={`Delete ${word}`} aria-label={`Delete ${word} ${capitalizeTitle(title)}`} onClick={() => setDeleting(id)}>
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6.500h16M9 6.500V4h6v2.500M6.500 6.500l1 13.500h9l1-13.500M10 10.500v6M14 10.500v6" /></svg>
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
