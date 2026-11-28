import { describe, it, expect, vi, beforeAll } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import SpreadsheetAnalyticsSideBar from '../SpreadsheetAnalyticsSideBar';
import SpreadsheetAnalyticsWorkspace from '../SpreadsheetAnalyticsWorkspace';

// Canvas 2D context mock & scrollIntoView mock for jsdom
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

describe('SpreadsheetAnalyticsSideBar Component Tests', () => {
  const sampleProps = {
    chats: [{ chat_id: 'chat-1', title: 'q3_sales.xlsx', status: 'completed' }],
    chatId: 'chat-1',
    setChats: vi.fn(),
    setChatId: vi.fn(),
    setMessages: vi.fn(),
    onNavigateHome: vi.fn(),
    onDrop: vi.fn(),
  };

  it('renders clean generalized sidebar with active dataset and dataset history', () => {
    render(<SpreadsheetAnalyticsSideBar {...sampleProps} />);
    
    // Check header and new sheet button
    expect(screen.getByText('Data Analytics')).toBeDefined();
    expect(screen.getByText('+ New Sheet')).toBeDefined();
    
    // Check Active dataset renders cleanly without emojis
    expect(screen.getByText(/Active Datasets/i)).toBeDefined();
    expect(screen.getAllByText('Q3_sales.xlsx').length).toBeGreaterThanOrEqual(1);

    // Check DATASET HISTORY header has no parenthesized number
    expect(screen.getByText('DATASET HISTORY')).toBeDefined();
    expect(screen.queryByText(/DATASET HISTORY \(/i)).toBeNull();

    // Confirm that scaling slider controls are NOT in the sidebar
    expect(screen.queryByText(/TARGET SCALING/i)).toBeNull();
  });

  it('renders past dataset and delete button', () => {
    render(<SpreadsheetAnalyticsSideBar {...sampleProps} />);
    const deleteBtn = screen.getByTitle('Delete dataset');
    expect(deleteBtn).toBeDefined();
  });

  it('renders cleanly with empty/missing data without crashing', () => {
    const emptyProps = {
      chats: [],
      chatId: '',
      setChats: vi.fn(),
      setChatId: vi.fn(),
      setMessages: vi.fn(),
      onNavigateHome: vi.fn(),
      onDrop: vi.fn(),
    };

    render(<SpreadsheetAnalyticsSideBar {...emptyProps} />);
    expect(screen.getByText('Data Analytics')).toBeDefined();
    expect(screen.getByText(/DRAG DATASET HERE/i)).toBeDefined();
  });
});

describe('SpreadsheetAnalyticsWorkspace Panels Component Tests', () => {
  const sampleChat = {
    chat_id: 'chat-1',
    title: 'financials.csv',
    status: 'completed',
    analysis_results_json: JSON.stringify({
      target_metric: 'Sales',
      baseline_total: 1000000.0,
      correlations: {
        Sales: [
          { column: 'Profit', r: 0.85, direction: 'positive' },
          { column: 'Discount', r: -0.42, direction: 'inverse' }
        ]
      },
      distribution: {
        bins: [
          { bin_start: 100, bin_end: 200, count: 15 },
          { bin_start: 200, bin_end: 300, count: 45 }
        ],
        min: 100,
        max: 300
      },
      trend: [
        { x: 1, y: 150.0 },
        { x: 2, y: 220.0 }
      ],
      outliers: [
        { row: 14, column: 'Sales', value: 98500.0, description: 'Value deviates from IQR bounds' }
      ],
      variables: [{ name: 'Sales', value: 500.0, mean: 500.0 }]
    })
  };

  const baseProps = {
    chatId: 'chat-1',
    setChatId: vi.fn(),
    messages: [],
    setMessages: vi.fn(),
    chats: [sampleChat],
    setChats: vi.fn(),
    onNavigateHome: vi.fn(),
    workspaceType: 'spreadsheet-analytics'
  };

  it('renders Key Drivers & Correlations panel with sample correlation data', () => {
    render(<SpreadsheetAnalyticsWorkspace {...baseProps} />);
    
    // Open Drivers panel via ⚡ button
    const driversBtn = screen.getByTitle(/Key Drivers & Correlations/i);
    expect(driversBtn).toBeDefined();
    fireEvent.click(driversBtn);

    // Verify Drivers header and content
    expect(screen.getByText('KEY DRIVERS & CORRELATIONS')).toBeDefined();
    expect(screen.getByText('Profit')).toBeDefined();
    expect(screen.getByText('Discount')).toBeDefined();
    expect(screen.getByText('Positive')).toBeDefined();
    expect(screen.getByText('Inverse')).toBeDefined();
    expect(screen.getByText('+0.85')).toBeDefined();
    expect(screen.getByText('-0.42')).toBeDefined();
  });

  it('renders Key Drivers panel fallback with empty/missing correlation data', () => {
    const emptyChat = {
      chat_id: 'chat-empty',
      title: 'empty.csv',
      status: 'completed',
      analysis_results_json: JSON.stringify({
        target_metric: '',
        baseline_total: 0.0,
        correlations: {},
        distribution: { bins: [] },
        trend: [],
        outliers: []
      })
    };

    render(
      <SpreadsheetAnalyticsWorkspace 
        {...baseProps} 
        chatId="chat-empty" 
        chats={[emptyChat]} 
      />
    );

    const driversBtn = screen.getByTitle(/Key Drivers & Correlations/i);
    fireEvent.click(driversBtn);

    expect(screen.getByText('KEY DRIVERS & CORRELATIONS')).toBeDefined();
    expect(screen.getByText(/No multi-column correlations detected/i)).toBeDefined();
  });

  it('renders Canvas panel and toggles Trend and Distribution modes with sample data', () => {
    render(<SpreadsheetAnalyticsWorkspace {...baseProps} />);

    // Open Canvas panel via 📈 button
    const canvasBtn = screen.getByTitle(/Simulation Canvas/i);
    fireEvent.click(canvasBtn);

    expect(screen.getByText(/DATASET VISUALIZATION CANVAS/i)).toBeDefined();
    const trendBtn = screen.getByText('Trend Line');
    const distBtn = screen.getByText('Distribution Histogram');
    expect(trendBtn).toBeDefined();
    expect(distBtn).toBeDefined();

    // Toggle to distribution
    fireEvent.click(distBtn);
    expect(distBtn.className).toContain('bg-[#3ECF8E]');

    // Toggle back to trend
    fireEvent.click(trendBtn);
    expect(trendBtn.className).toContain('bg-[#3ECF8E]');
  });

  it('renders Outlier panel with clean row, column and no [p.undefined] bug', () => {
    render(<SpreadsheetAnalyticsWorkspace {...baseProps} />);

    // Open Canvas panel which contains Outlier anomalies
    const canvasBtn = screen.getByTitle(/Simulation Canvas/i);
    fireEvent.click(canvasBtn);

    expect(screen.getByText(/ROW OUTLIER ANOMALIES/i)).toBeDefined();
    expect(screen.getByText(/Row 14 • Sales/i)).toBeDefined();
    expect(screen.getByText(/98,500/i)).toBeDefined();
    expect(screen.getByText(/"Value deviates from IQR bounds"/i)).toBeDefined();

    // Confirm that 'undefined' text never appears anywhere in the outlier output
    expect(screen.queryByText(/undefined/i)).toBeNull();
  });

  it('renders Outlier panel cleanly when outliers list is empty', () => {
    const noOutlierChat = {
      chat_id: 'chat-clean',
      title: 'clean.csv',
      status: 'completed',
      analysis_results_json: JSON.stringify({
        target_metric: 'Sales',
        baseline_total: 5000.0,
        correlations: {},
        distribution: { bins: [] },
        trend: [],
        outliers: []
      })
    };

    render(
      <SpreadsheetAnalyticsWorkspace 
        {...baseProps} 
        chatId="chat-clean" 
        chats={[noOutlierChat]} 
      />
    );

    const canvasBtn = screen.getByTitle(/Simulation Canvas/i);
    fireEvent.click(canvasBtn);

    // With 0 outliers, section header should not render
    expect(screen.queryByText(/ROW OUTLIER ANOMALIES/i)).toBeNull();
  });

  it('interactively updates scaled total number when slider is adjusted in workspace', () => {
    render(<SpreadsheetAnalyticsWorkspace {...baseProps} />);
    
    // Open Scenario Manager where simulation controls reside
    const scenariosBtn = screen.getByTitle(/Scenario Manager/i);
    fireEvent.click(scenariosBtn);

    // Baseline total in sampleChat is 1,000,000.0. Initially at 0%, scaled total is 1,000,000.0
    expect(screen.getByText(/What-If Factor/i)).toBeDefined();
    
    // Find slider input and drag/change to +25%
    const slider = screen.getByRole('slider');
    fireEvent.change(slider, { target: { value: '25' } });
    
    // At +25%, scaled total must be exactly 1,250,000.0 (1,000,000 * 1.25)
    expect(screen.getByText(/\+25%/i)).toBeDefined();
    expect(screen.getByText(/Net Shift:/i)).toBeDefined();
    // Scaled total value is updated to 1,250,000.00 (or $12,50,000.00 in en-IN)
    expect(screen.getByText(/\$(1,250,000|12,50,000)\.00/)).toBeDefined();
    // Net shift value is updated to +$250,000.00 (or +$2,50,000.00)
    expect(screen.getByText(/\+\$(250,000|2,50,000)\.00/)).toBeDefined();
  });

  it('renders DATASET HISTORY list in sidebar and calls handleChatSelect on click', () => {
    const multiChatProps = {
      ...baseProps,
      chats: [
        { chat_id: 'chat-1', title: 'q3_sales.xlsx', status: 'completed' },
        { chat_id: 'chat-2', title: 'q4_forecast.csv', status: 'completed' }
      ]
    };
    render(<SpreadsheetAnalyticsWorkspace {...multiChatProps} />);

    // Verify Dataset History section header
    expect(screen.getByText('DATASET HISTORY')).toBeDefined();
    expect(screen.getByText(/Q4_forecast\.csv/i)).toBeDefined();

    // Clicking Q4_forecast.csv triggers selection
    const secondItem = screen.getByText(/Q4_forecast\.csv/i);
    fireEvent.click(secondItem);
    expect(baseProps.setChatId).toHaveBeenCalledWith('chat-2');
  });

  it('renders Calculated Column badge for drivers with |r| > 0.98 in Key Drivers panel', () => {
    const collinearChat = {
      chat_id: 'chat-collinear',
      title: 'sales.xlsx',
      status: 'completed',
      analysis_results_json: JSON.stringify({
        target_metric: 'revenue',
        baseline_total: 500000.0,
        correlations: {
          revenue: [
            { column: 'cost', r: 0.9991, spearman_r: 0.995, direction: 'positive' },
            { column: 'unit_price', r: 0.212, spearman_r: 0.814, direction: 'positive' },
            { column: 'discount', r: 0.001, spearman_r: -0.043, direction: 'none' }
          ]
        },
        distribution: { bins: [] },
        trend: [],
        outliers: []
      })
    };

    render(
      <SpreadsheetAnalyticsWorkspace 
        {...baseProps} 
        chatId="chat-collinear" 
        chats={[collinearChat]} 
      />
    );

    const driversBtn = screen.getByTitle(/Key Drivers & Correlations/i);
    fireEvent.click(driversBtn);

    expect(screen.getByText('KEY DRIVERS & CORRELATIONS')).toBeDefined();
    expect(screen.getByText('DERIVED / CALCULATED COLUMNS')).toBeDefined();
    expect(screen.getByText('cost')).toBeDefined();
    // Should render the Calculated Column badge, Outlier Skew warning, Spearman, and NONE label
    expect(screen.getByText('Calculated Column')).toBeDefined();
    expect(screen.getByText('Outlier Skew')).toBeDefined();
    expect(screen.getByText('NONE')).toBeDefined();
    expect(screen.getByText(/Spearman ρ: 0\.814/i)).toBeDefined();
  });

  it('renders "Showing X of Y" total outliers across all columns', () => {
    const outlierChat = {
      chat_id: 'chat-outliers',
      title: 'sales.xlsx',
      status: 'completed',
      analysis_results_json: JSON.stringify({
        target_metric: 'revenue',
        baseline_total: 500000.0,
        correlations: {},
        distribution: { bins: [] },
        trend: [],
        total_outliers: 65,
        outliers: [
          { row: 25, column: 'unit_price', value: 999.0, total_outliers: 19, description: 'Value deviates from IQR bounds' },
          { row: 40, column: 'revenue', value: 201115.98, total_outliers: 14, description: 'Value deviates from IQR bounds' }
        ]
      })
    };

    render(
      <SpreadsheetAnalyticsWorkspace 
        {...baseProps} 
        chatId="chat-outliers" 
        chats={[outlierChat]} 
      />
    );

    const canvasBtn = screen.getByTitle(/Simulation Canvas/i);
    fireEvent.click(canvasBtn);

    // Verify "Showing 2 of 65" header
    expect(screen.getByText(/ROW OUTLIER ANOMALIES \(Showing 2 of 65\)/i)).toBeDefined();
    expect(screen.getByText(/Row 25 • unit_price/i)).toBeDefined();
    expect(screen.getByText(/Row 40 • revenue/i)).toBeDefined();
  });

  it('synchronizes Baseline Scenario in Scenario Manager with actual baselineTotal from dataset', () => {
    render(<SpreadsheetAnalyticsWorkspace {...baseProps} />);

    // Open Scenario Manager via 📑 button
    const scenariosBtn = screen.getByTitle(/Scenario Manager/i);
    fireEvent.click(scenariosBtn);

    expect(screen.getByText('SCENARIO MANAGER')).toBeDefined();
    expect(screen.getByText('Baseline Scenario')).toBeDefined();
    // Outcome must be $1,000,000.00 matching sampleChat.baseline_total, NOT $0.00
    expect(screen.getAllByText(/\$(1,000,000|10,00,000)\.00/).length).toBeGreaterThanOrEqual(2);
  });

  it('renders Assumption Log & Formulas panel with transparency equations and modification logs', () => {
    render(<SpreadsheetAnalyticsWorkspace {...baseProps} />);

    // Open Assumptions & Formulas panel via 📜 button
    const formulasBtn = screen.getByTitle(/Assumption History & Formulas/i);
    fireEvent.click(formulasBtn);

    expect(screen.getByText('ASSUMPTION LOG & FORMULAS')).toBeDefined();
    expect(screen.getByText(/MODIFICATION LOG/i)).toBeDefined();
    expect(screen.getByText(/MATHEMATICAL TRANSPARENCY/i)).toBeDefined();
    expect(screen.getByText(/1\. Target Scaling Equation:/i)).toBeDefined();
    expect(screen.getByText(/2\. Driver Correlation \(Pearson r\):/i)).toBeDefined();
    expect(screen.getByText(/3\. Outlier IQR Bounds:/i)).toBeDefined();
  });

  it('displays upload error banner when upload fails and dismisses it cleanly', async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn().mockImplementation((url) => {
      if (String(url).includes('/upload')) {
        return Promise.resolve({
          ok: false,
          status: 400,
          json: async () => ({ detail: 'Disallowed XML entity declaration' })
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ chats: [] })
      });
    });

    const { container } = render(<SpreadsheetAnalyticsWorkspace {...baseProps} chatId="" chats={[]} />);
    const input = container.querySelector('input[type="file"]');
    const file = new File(['dummy'], 'bad.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    });
    fireEvent.change(input, { target: { files: [file] } });

    const errMsg = await screen.findByText(/Disallowed XML entity declaration/i);
    expect(errMsg).toBeDefined();

    fireEvent.click(screen.getByText('Dismiss'));
    expect(screen.queryByText(/Disallowed XML entity declaration/i)).toBeNull();
    globalThis.fetch = origFetch;
  });

  it('keeps chat in sidebar and sets error when DELETE /delete returns non-OK', async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn().mockImplementation((url) => {
      if (String(url).includes('/delete')) {
        return Promise.resolve({
          ok: false,
          status: 500,
          text: async () => JSON.stringify({ detail: 'Server delete failed' })
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ chats: [] })
      });
    });

    const setChats = vi.fn();
    const setError = vi.fn();
    render(
      <SpreadsheetAnalyticsSideBar
        chats={[{ chat_id: 'chat-1', title: 'q3_sales.xlsx', status: 'completed' }]}
        chatId="chat-1"
        setChats={setChats}
        setChatId={vi.fn()}
        setMessages={vi.fn()}
        onDrop={vi.fn()}
        setError={setError}
      />
    );

    const deleteBtn = screen.getByTitle(/Delete dataset/i);
    fireEvent.click(deleteBtn);

    await vi.waitFor(() => {
      expect(setError).toHaveBeenCalledWith('Server delete failed');
    });
    expect(setChats).not.toHaveBeenCalledWith(expect.any(Function));
    globalThis.fetch = origFetch;
  });

  it('resets draft question and open panel when switching chatId', () => {
    const secondChat = { ...sampleChat, chat_id: 'chat-2', title: 'q4_sales.xlsx' };
    const { rerender } = render(
      <SpreadsheetAnalyticsWorkspace
        {...baseProps}
        chatId="chat-1"
        chats={[sampleChat, secondChat]}
      />
    );

    const input = screen.getByPlaceholderText(/Ask any calculation/i);
    fireEvent.change(input, { target: { value: 'draft question for chat 1' } });
    expect(input.value).toBe('draft question for chat 1');

    fireEvent.click(screen.getByTitle(/Scenario Manager/i));
    expect(screen.getByText('SCENARIO MANAGER')).toBeDefined();

    rerender(
      <SpreadsheetAnalyticsWorkspace
        {...baseProps}
        chatId="chat-2"
        chats={[sampleChat, secondChat]}
      />
    );

    expect(screen.getByPlaceholderText(/Ask any calculation/i).value).toBe('');
    expect(screen.queryByText('SCENARIO MANAGER')).toBeNull();
  });
});
