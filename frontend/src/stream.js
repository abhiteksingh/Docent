import API_BASE, { getAuthHeaders, notifyUnauthorized, parseErrorDetail } from './api';

/**
 * Consumes the /chat/stream SSE endpoint and dispatches real-time events.
 * 
 * @param {Object} payload - { chat_id, question, page, workspace_type }
 * @param {Object} handlers - { onToken, onCitations, onAnalysis, onError, onDone }
 */
export async function streamChat(arg1, arg2 = {}) {
  let payload = { ...arg1 };
  let handlers = { ...arg2 };

  // If passed as a single unified options object
  if (payload.onToken || payload.onCitations || payload.onAnalysis || payload.onError || payload.onDone) {
    handlers = {
      onToken: payload.onToken || handlers.onToken,
      onCitations: payload.onCitations || handlers.onCitations,
      onAnalysis: payload.onAnalysis || handlers.onAnalysis,
      onError: payload.onError || handlers.onError,
      onDone: payload.onDone || handlers.onDone,
    };
    delete payload.onToken;
    delete payload.onCitations;
    delete payload.onAnalysis;
    delete payload.onError;
    delete payload.onDone;
  }

  // Normalize camelCase to snake_case for backend API compatibility
  if (payload.chatId && !payload.chat_id) {
    payload.chat_id = payload.chatId;
    delete payload.chatId;
  }
  if (payload.workspaceType && !payload.workspace_type) {
    payload.workspace_type = payload.workspaceType;
    delete payload.workspaceType;
  }

  const { onToken, onCitations, onAnalysis, onError, onDone } = handlers;

  let connectTimer = null;
  let didTimeout = false;
  try {
    const authHeaders = await getAuthHeaders();
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    if (controller) {
      connectTimer = setTimeout(() => {
        didTimeout = true;
        controller.abort();
      }, 60000);
    }

    const response = await fetch(`${API_BASE}/chat/stream`, {
      method: "POST",
      ...(controller ? { signal: controller.signal } : {}),
      headers: {
        "Content-Type": "application/json",
        ...authHeaders
      },
      body: JSON.stringify(payload)
    });
    if (connectTimer !== null) {
      clearTimeout(connectTimer);
      connectTimer = null;
    }

    if (!response.ok) {
      if (response.status === 401) {
        notifyUnauthorized();
      }
      const detail = await parseErrorDetail(response, `Server returned HTTP ${response.status}`);
      throw new Error(detail);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed || !trimmed.startsWith("data:")) continue;

        const dataStr = trimmed.slice(5).trim();
        if (dataStr === "[DONE]") {
          if (onDone) onDone();
          return;
        }

        try {
          const parsed = JSON.parse(dataStr);
          if (parsed.type === "token" && onToken) {
            onToken(parsed.content);
          } else if (parsed.type === "citations" && onCitations) {
            onCitations(parsed.citations || []);
          } else if (parsed.type === "analysis" && onAnalysis) {
            onAnalysis(parsed.analysis || {});
          } else if (parsed.type === "error" && onError) {
            onError(parsed.error || "Streaming error");
          }
        } catch (e) {
          console.warn("Failed to parse SSE JSON line:", dataStr, e);
        }
      }
    }

    if (onDone) onDone();
  } catch (err) {
    if (connectTimer !== null) clearTimeout(connectTimer);
    console.error("Stream read failure:", err);
    const message = (didTimeout || err?.name === "AbortError")
      ? "Connection timed out. Please try again."
      : err.message;
    if (onError) onError(message);
    if (onDone) onDone();
  }
}
