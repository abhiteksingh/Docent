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

export async function authFetch(url, options = {}) {
  const authHeaders = await getAuthHeaders();
  return fetch(url, {
    ...options,
    headers: {
      ...authHeaders,
      ...(options.headers || {})
    }
  });
}

export default API_BASE;
