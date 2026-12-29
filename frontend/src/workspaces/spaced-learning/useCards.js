import { useEffect, useRef } from 'react';
import API_BASE, { authFetch, parseErrorDetail } from '../../api';
import { parseResults } from '../../utils/analysis';
import { localToday } from './dueDates';

export function useCards({ chatId, examDate, setChats, setError }) {
  const open = useRef(null);
  useEffect(() => {
    open.current = chatId;
    return () => { open.current = null; };
  }, [chatId]);

  const save = async (command, failure) => {
    const send = () => authFetch(`${API_BASE}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: chatId, question: command, workspace_type: "spaced-learning", silent: true })
    });
    setError(null);
    try {
      let response = await send();
      if (response.status === 409) response = await send();
      if (!response.ok) throw new Error(await parseErrorDetail(response, failure));
      const data = await response.json();
      if (!data.flashcards) throw new Error(data.answer);
      return open.current === chatId ? data : null;
    } catch (e) {
      if (open.current === chatId) setError(e.message || failure);
      return null;
    }
  };

  const show = (changes) => setChats(prev => prev.map(chat => chat.chat_id === chatId
    ? { ...chat, analysis_results_json: JSON.stringify({ ...parseResults(chat.analysis_results_json), ...changes }) } : chat));

  const rate = async (id, grade) => {
    const data = await save(`/review ${JSON.stringify({ id, grade, today: localToday() })}`, "Couldn't save this grade. Try again.");
    const saved = data?.flashcards.find(card => card.id === id);
    if (saved) show({ flashcards: data.flashcards });
    else if (data) setError("Couldn't confirm this grade was saved. Try again.");
    return saved;
  };

  const saveExamDate = async (input) => {
    const date = input.value;
    if (input.validity?.badInput) {
      setError("Enter the full exam date.");
      return;
    }
    if (date === examDate) return;
    input.disabled = true;
    const data = await save(`/set_exam_date ${date}`, "Couldn't save the exam date. Try again.");
    input.disabled = false;
    if (data) show({ flashcards: data.flashcards, exam_date: date });
    else input.value = examDate;
  };

  return { rate, saveExamDate };
}
