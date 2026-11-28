import { describe, it, expect, vi, afterEach } from 'vitest';
import { authFetch, parseErrorDetail, formatDropRejectionError } from './api';

describe('api.js AUTH-01 & UPLOAD-01 helpers', () => {
  const origFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = origFetch;
    vi.restoreAllMocks();
  });

  it('dispatches docent:unauthorized event when authFetch receives HTTP 401', async () => {
    const listener = vi.fn();
    window.addEventListener('docent:unauthorized', listener);
    globalThis.fetch = vi.fn().mockResolvedValue({ status: 401, ok: false });

    const res = await authFetch('http://localhost:8000/chats');
    expect(res.status).toBe(401);
    expect(listener).toHaveBeenCalledTimes(1);

    window.removeEventListener('docent:unauthorized', listener);
  });

  it('throws readable timeout error when authFetch aborts on timeout', async () => {
    globalThis.fetch = vi.fn().mockImplementation((_url, { signal }) =>
      new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => {
          const err = new Error('The operation was aborted');
          err.name = 'AbortError';
          reject(err);
        });
      })
    );

    await expect(authFetch('http://localhost:8000/chats', { timeoutMs: 15 }))
      .rejects.toThrow(/Request timed out/i);
  });

  it('parseErrorDetail safely handles non-JSON HTML error bodies without SyntaxError', async () => {
    const htmlResp = {
      status: 502,
      text: async () => '<html><body>Bad Gateway</body></html>'
    };
    const msg = await parseErrorDetail(htmlResp, 'Upload failed.');
    expect(msg).toBe('Upload failed. (HTTP 502)');
  });

  it('formatDropRejectionError formats unsupported type and >20MB errors clearly', () => {
    expect(formatDropRejectionError([
      { file: { name: 'malware.exe' }, errors: [{ code: 'file-invalid-type' }] }
    ])).toContain('unsupported file type');

    expect(formatDropRejectionError([
      { file: { name: 'huge.pdf' }, errors: [{ code: 'file-too-large' }] }
    ])).toContain('20 MB upload limit');
  });
});
