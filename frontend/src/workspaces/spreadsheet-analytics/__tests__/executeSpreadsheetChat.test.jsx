import { describe, it, expect, vi, beforeAll } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { useState } from 'react';
import SpreadsheetAnalyticsWorkspace from '../SpreadsheetAnalyticsWorkspace';
import * as streamModule from '../../../stream';

vi.mock('../../../stream', () => ({
  streamChat: vi.fn(),
}));

beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn();
  HTMLCanvasElement.prototype.getContext = vi.fn(() => ({
    fillRect: vi.fn(),
    clearRect: vi.fn(),
    getImageData: vi.fn(),
    putImageData: vi.fn(),
    createImageData: vi.fn(),
    setTransform: vi.fn(),
    drawImage: vi.fn(),
    save: vi.fn(),
    fillText: vi.fn(),
    restore: vi.fn(),
    beginPath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    closePath: vi.fn(),
    stroke: vi.fn(),
    strokeRect: vi.fn(),
    fill: vi.fn(),
    arc: vi.fn(),
    createLinearGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    measureText: vi.fn(() => ({ width: 0 })),
    setLineDash: vi.fn(),
  }));

  globalThis.fetch = vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({ chats: [] }),
  });
});

const sampleChat = {
  chat_id: 'chat-test-stream',
  title: 'sales_test.xlsx',
  status: 'completed',
  analysis_results_json: JSON.stringify({
    target_metric: 'Sales',
    baseline_total: 1000.0,
    correlations: {},
    distribution: { bins: [] },
    trend: [],
    outliers: [],
    variables: []
  })
};

function TestChatWrapper({ onStreamMock }) {
  const [messages, setMessages] = useState([]);
  const [chats, setChats] = useState([sampleChat]);
  const [chatId, setChatId] = useState('chat-test-stream');

  // Configure the mock for streamChat
  vi.mocked(streamModule.streamChat).mockImplementation(async (opts) => {
    if (onStreamMock) {
      await onStreamMock(opts);
    }
  });

  return (
    <SpreadsheetAnalyticsWorkspace
      chatId={chatId}
      setChatId={setChatId}
      messages={messages}
      setMessages={setMessages}
      chats={chats}
      setChats={setChats}
      onNavigateHome={vi.fn()}
      workspaceType="spreadsheet-analytics"
    />
  );
}

describe('executeSpreadsheetChat Streaming Paths & Error Handling', () => {
  it('Path 1: Backend SSE error event displays error message and Query Error badge in assistant bubble', async () => {
    render(
      <TestChatWrapper
        onStreamMock={async (opts) => {
          // Simulate SSE error event from backend
          opts.onError('Groq API rate limit reached: Try again in 60s');
          opts.onDone();
        }}
      />
    );

    // Click quick prompt to trigger executeSpreadsheetChat
    const promptBtn = screen.getByText('Calculate total sum and averages across categories');
    await act(async () => {
      fireEvent.click(promptBtn);
    });

    // Verify error text is rendered in the assistant bubble
    expect(screen.getByText(/Error: Groq API rate limit reached: Try again in 60s/i)).toBeDefined();

    // Verify error styling & badge
    expect(screen.getByText('Query Error')).toBeDefined();
    expect(screen.queryByText('No response generated.')).toBeNull();
  });

  it('Path 2: Backend killed mid-stream / network failure saves partial tokens plus readable connection error', async () => {
    render(
      <TestChatWrapper
        onStreamMock={async (opts) => {
          // Stream partial tokens
          opts.onToken('Total sales calculated across 4 categories is $100,000.');
          // Simulate network drop / killed backend
          opts.onError('Failed to fetch');
          opts.onDone();
        }}
      />
    );

    const promptBtn = screen.getByText('Calculate total sum and averages across categories');
    await act(async () => {
      fireEvent.click(promptBtn);
    });

    // Verify partial answer remains preserved
    expect(screen.getByText(/Total sales calculated across 4 categories is \$100,000\./i)).toBeDefined();

    // Verify readable error marker is appended
    expect(screen.getByText(/Connection error: Unable to reach the server\. Please verify the backend is running\./i)).toBeDefined();

    // Verify Query Error badge
    expect(screen.getByText('Query Error')).toBeDefined();
    expect(screen.queryByText('No response generated.')).toBeNull();
  });

  it('Path 3: Empty response with zero tokens sets clear fallback message and error state', async () => {
    render(
      <TestChatWrapper
        onStreamMock={async (opts) => {
          // Complete immediately with no tokens and no error
          opts.onDone();
        }}
      />
    );

    const promptBtn = screen.getByText('Calculate total sum and averages across categories');
    await act(async () => {
      fireEvent.click(promptBtn);
    });

    // Must never leave a blank assistant bubble or "No response generated."
    expect(screen.getByText('I could not generate an answer for this query. Please check your data or try rephrasing.')).toBeDefined();
    expect(screen.getByText('Query Error')).toBeDefined();
    expect(screen.queryByText('No response generated.')).toBeNull();
  });

  it('Unmounted component guard: avoids state updates when unmounted during active stream', async () => {
    let capturedOpts = null;
    const { unmount } = render(
      <TestChatWrapper
        onStreamMock={async (opts) => {
          capturedOpts = opts;
        }}
      />
    );

    const promptBtn = screen.getByText('Calculate total sum and averages across categories');
    await act(async () => {
      fireEvent.click(promptBtn);
    });

    expect(capturedOpts).not.toBeNull();

    // Unmount component while stream is supposedly pending
    unmount();

    // Firing callbacks after unmount must not throw state update errors
    expect(() => {
      act(() => {
        capturedOpts.onToken('late token');
        capturedOpts.onError('late error');
        capturedOpts.onDone();
      });
    }).not.toThrow();
  });
});
