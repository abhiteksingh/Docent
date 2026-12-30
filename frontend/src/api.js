import { supabase } from './supabase';
import { oversizedFile, unsupportedFile } from './uploadValidation';

const API_BASE = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

export async function fetchChatSummaries(workspaceType) {
  const chats = [];
  const limit = 100;
  const params = new URLSearchParams({ workspace_type: workspaceType, limit: String(limit) });
  while (true) {
    const response = await authFetch(`${API_BASE}/chats?${params}`);
    if (!response.ok) return response;
    const data = await response.json();
    chats.push(...data.chats);
    if (data.chats.length < limit) return { ok: true, json: async () => ({ chats }) };
    const last = data.chats[data.chats.length - 1];
    params.set('before_created_at', last.created_at);
    params.set('before_id', last.chat_id);
  }
}

export async function fetchChatStatuses(workspaceType, chatIds) {
  const chats = [];
  for (let offset = 0; offset < chatIds.length; offset += 100) {
    const params = new URLSearchParams({ workspace_type: workspaceType });
    chatIds.slice(offset, offset + 100).forEach(chatId => params.append('chat_id', chatId));
    const response = await authFetch(`${API_BASE}/chats/status?${params}`);
    if (!response.ok) return response;
    chats.push(...(await response.json()).chats);
  }
  return { ok: true, json: async () => ({ chats }) };
}

export async function getAuthHeaders() {
  try {
    const { data: { session } } = await supabase.auth.getSession();
    const headers = {};
    if (session?.access_token) {
      headers["Authorization"] = `Bearer ${session.access_token}`;
    }
    return headers;
  } catch {
    return {};
  }
}

export function notifyUnauthorized() {
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new CustomEvent("docent:unauthorized"));
  }
}

const publicErrorDetails = new Set([
  "This chat isn't available.",
  "Another request changed this chat. Please try again.",
  "This upload is still processing. Try deleting it again when it finishes.",
  "Could not finish deleting this chat. Please try again.",
  "Questions must be 2,000 characters or fewer.",
  "Questions must be 10,000 characters or fewer.",
  "You can pin up to 50 answers.",
  "A pinned answer can have up to 10,000 characters.",
  "Something in that request wasn't right. Check it and try again.",
  "Docent is busy. Try again in a minute.",
  "You've reached your daily AI limit. Try again after 00:00 UTC.",
  "Docent has reached its AI limit for today. Try again after 00:00 UTC.",
  "That was too much for the AI to read at once. Try a shorter question or a smaller file.",
  "Docent is busy. Try again in a moment.",
  "Search is temporarily unavailable. Please try again.",
  "Docent can't tell which page this came from. Upload the file again.",
  "No rows matched your query.",
  "Docent can't reach the AI right now. Try again in a moment.",
  "Docent couldn't answer that. Try asking in another way.",
  "Your latest changes couldn't be saved. Refresh the page and try again.",
  "Something went wrong while generating the response. Please try again.",
]);

export function publicErrorMessage(detail, fallback) {
  return publicErrorDetails.has(detail) ? detail : fallback;
}

export function authErrorMessage(error, fallback) {
  if (error?.status === 429 || error?.code === "over_request_rate_limit") {
    return "Too many sign-in attempts. Please wait a moment and try again.";
  }
  switch (error?.code) {
    case "invalid_credentials": return "Email or password is incorrect.";
    case "email_not_confirmed": return "Please confirm your email before signing in.";
    case "weak_password": return "Please choose a stronger password.";
    default: return fallback;
  }
}

export async function parseErrorDetail(response, fallback = "Request failed.") {
  if (response?.status === 401) {
    return "You've been signed out. Please sign in again.";
  }
  let data = null;
  try {
    const text = typeof response?.text === "function" ? await response.text() : "";
    if (text) data = JSON.parse(text);
    else if (typeof response?.json === "function") data = await response.json();
  } catch {
    data = null;
  }
  if (data?.public === true && typeof data.detail === "string") return data.detail;
  if (response?.status === 413) return "This upload is too large. Reduce the size and try again.";
  if (response?.status === 429) return publicErrorMessage(data?.detail, "Docent is busy. Try again in a minute.");
  return publicErrorMessage(data?.detail, fallback);
}

export function formatDropRejectionError(fileRejections = []) {
  const first = fileRejections[0];
  const name = first?.file?.name || "that file";
  const code = first?.errors?.[0]?.code;
  if (code === "file-too-large") return oversizedFile(name);
  if (code === "file-invalid-type") return unsupportedFile(name);
  return "That file couldn't be added.";
}

export async function authFetch(url, options = {}) {
  const { timeoutMs = 30000, signal: externalSignal, ...fetchOptions } = options;
  const authHeaders = await getAuthHeaders();

  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  let didTimeout = false;
  let timerId = null;
  let failureMessage;

  if (controller && timeoutMs > 0) {
    timerId = setTimeout(() => {
      didTimeout = true;
      controller.abort();
    }, timeoutMs);
  }

  if (controller && externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", () => controller.abort(), { once: true });
    }
  }

  try {
    const response = await fetch(url, {
      ...fetchOptions,
      ...(controller ? { signal: controller.signal } : {}),
      headers: {
        ...authHeaders,
        ...(fetchOptions.headers || {})
      }
    });
    if (response?.status === 401) {
      notifyUnauthorized();
    }
    return response;
  } catch (err) {
    failureMessage = didTimeout || err?.name === "AbortError"
      ? "Request timed out. Please try again."
      : "Unable to reach Docent. Please try again.";
  } finally {
    if (timerId !== null) clearTimeout(timerId);
  }
  throw new Error(failureMessage);
}

export default API_BASE;
