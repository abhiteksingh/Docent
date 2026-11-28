import { supabase } from './supabase';

const API_BASE = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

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

export async function parseErrorDetail(response, fallback = "Request failed.") {
  if (response?.status === 401) {
    return "Session expired or unauthorized. Please sign in again.";
  }
  try {
    const text = typeof response?.text === "function" ? await response.text() : "";
    if (!text) {
      if (typeof response?.json === "function") {
        const data = await response.json();
        if (data && typeof data.detail === "string" && data.detail.trim()) {
          return data.detail;
        }
      }
      return fallback;
    }
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed.detail === "string" && parsed.detail.trim()) {
      return parsed.detail;
    }
    return fallback;
  } catch {
    return response?.status ? `${fallback} (HTTP ${response.status})` : fallback;
  }
}

export function formatDropRejectionError(fileRejections = []) {
  const first = fileRejections[0];
  const name = first?.file?.name ? `"${first.file.name}"` : "This file";
  const code = first?.errors?.[0]?.code;
  if (code === "file-too-large") {
    return `${name} exceeds the 20 MB upload limit.`;
  }
  if (code === "file-invalid-type") {
    return `${name} has an unsupported file type. Please upload PDF, Word, Slides, Excel/CSV, or text.`;
  }
  return first?.errors?.[0]?.message || `${name} could not be uploaded.`;
}

export async function authFetch(url, options = {}) {
  const { timeoutMs = 30000, signal: externalSignal, ...fetchOptions } = options;
  const authHeaders = await getAuthHeaders();

  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  let didTimeout = false;
  let timerId = null;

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
    if (didTimeout || err?.name === "AbortError") {
      throw new Error("Request timed out. Please try again.", { cause: err });
    }
    throw err;
  } finally {
    if (timerId !== null) clearTimeout(timerId);
  }
}

export default API_BASE;
