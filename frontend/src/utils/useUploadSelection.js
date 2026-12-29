import { useLayoutEffect, useRef } from 'react';

export function useUploadSelection(chatId) {
  const state = useRef({ chatId, revision: 0, upload: 0, pending: 0, mounted: false });
  useLayoutEffect(() => {
    const current = state.current;
    current.mounted = true;
    return () => { current.mounted = false; current.revision += 1; };
  }, []);
  useLayoutEffect(() => {
    if (state.current.chatId !== chatId) {
      state.current.chatId = chatId;
      state.current.revision += 1;
    }
  }, [chatId]);
  return {
    state,
    invalidate: () => { state.current.revision += 1; },
    begin: () => { state.current.pending += 1; return { revision: state.current.revision, upload: ++state.current.upload }; },
    end: () => { state.current.pending -= 1; return state.current.pending; },
  };
}
