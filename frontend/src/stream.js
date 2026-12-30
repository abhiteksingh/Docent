import API_BASE, { getAuthHeaders, notifyUnauthorized, parseErrorDetail, publicErrorMessage } from './api';

const STREAM_FAILURE = "Something went wrong while generating the response. Please try again.";

export async function streamChat(payload, { signal: externalSignal, onToken, onCitations, onError, onDone }) {
  let connectTimer = null;
  let didTimeout = false;
  let onExternalAbort = null;
  let failed = false;
  try {
    const authHeaders = await getAuthHeaders();
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    if (controller) {
      connectTimer = setTimeout(() => {
        didTimeout = true;
        controller.abort();
      }, 60000);
      if (externalSignal) {
        if (externalSignal.aborted) {
          controller.abort();
        } else {
          onExternalAbort = () => controller.abort();
          externalSignal.addEventListener("abort", onExternalAbort, { once: true });
        }
      }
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
    if (controller) {
      clearTimeout(connectTimer);
      connectTimer = setTimeout(() => {
        didTimeout = true;
        controller.abort();
      }, 60000);
    }
    if (externalSignal?.aborted) {
      onDone?.({ ok: false });
      return;
    }

    if (!response.ok) {
      if (response.status === 401) {
        notifyUnauthorized();
      }
      const detail = await parseErrorDetail(response, STREAM_FAILURE);
      if (externalSignal?.aborted) {
        onDone?.({ ok: false });
        return;
      }
      onError?.(detail);
      onDone?.({ ok: false });
      return;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (externalSignal?.aborted) {
        onDone?.({ ok: false });
        return;
      }
      if (done) break;

      if (controller) {
        clearTimeout(connectTimer);
        connectTimer = setTimeout(() => {
          didTimeout = true;
          controller.abort();
        }, 60000);
      }

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        if (externalSignal?.aborted) {
          onDone?.({ ok: false });
          return;
        }
        const trimmed = line.trim();
        if (!trimmed || !trimmed.startsWith("data:")) continue;

        const dataStr = trimmed.slice(5).trim();
        if (dataStr === "[DONE]") {
          onDone?.({ ok: !failed });
          return;
        }

        try {
          const parsed = JSON.parse(dataStr);
          if (parsed.type === "token" && onToken) {
            onToken(parsed.content);
          } else if (parsed.type === "final" && onToken) {
            onToken(parsed.content, { replace: true });
          } else if (parsed.type === "citations" && onCitations) {
            onCitations(parsed.citations || []);
          } else if (parsed.type === "error") {
            failed = true;
            onError?.(publicErrorMessage(parsed.error, STREAM_FAILURE));
          }
        } catch {
          console.warn("Failed to process a stream event.");
        }
      }
    }

    if (!failed) onError?.('The response was interrupted. Please try again.');
    onDone?.({ ok: false });
  } catch (err) {
    if (connectTimer !== null) clearTimeout(connectTimer);
    if (externalSignal?.aborted && !didTimeout) {
      onDone?.({ ok: false });
      return;
    }
    const message = (didTimeout || err?.name === "AbortError")
      ? "Connection timed out. Please try again."
      : "Unable to reach Docent. Please try again.";
    if (onError) onError(message);
    onDone?.({ ok: false });
  } finally {
    if (connectTimer !== null) clearTimeout(connectTimer);
    if (externalSignal && onExternalAbort) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }
}
