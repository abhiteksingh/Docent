import { describe, it, expect, vi, beforeAll } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import InterviewSimulatorSideBar from '../InterviewSimulatorSideBar';
import InterviewSimulatorWorkspace from '../InterviewSimulatorWorkspace';
import CitationDrawer from '../../../components/CitationDrawer';

beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn();
  globalThis.fetch = vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({ chats: [] }),
  });
});

describe('Interview Simulator Component Tests', () => {
  const sampleSidebarProps = {
    chats: [{ chat_id: 'chat-1', title: 'Senior_Resume', status: 'completed' }],
    chatId: 'chat-1',
    setChats: vi.fn(),
    setChatId: vi.fn(),
    setMessages: vi.fn(),
    onNavigateHome: vi.fn(),
    onDrop: vi.fn(),
  };

  it('renders InterviewSimulatorSideBar correctly with new role button and candidate list', () => {
    render(<InterviewSimulatorSideBar {...sampleSidebarProps} />);
    expect(screen.getByText('Job Simulation')).toBeDefined();
    expect(screen.getByText('+ New Role')).toBeDefined();
    expect(screen.getAllByText(/Senior_Resume/i).length).toBeGreaterThan(0);
  });

  it('renders InterviewSimulatorWorkspace skeleton during isProcessing', () => {
    const activeChat = {
      chat_id: 'chat-1',
      title: 'Candidate',
      status: 'processing',
      analysis_results_json: null,
    };

    render(
      <InterviewSimulatorWorkspace
        chats={[activeChat]}
        chatId="chat-1"
        messages={[]}
        setChatId={vi.fn()}
        setMessages={vi.fn()}
        setChats={vi.fn()}
        onNavigateHome={vi.fn()}
        workspaceType="interview-simulator"
      />
    );

    expect(screen.getByText(/Reading & Indexing Document.../i)).toBeDefined();
  });

  it('renders ATS Checklist, seniority tier, and opens CV analysis drawer', () => {
    const analysisPayload = {
      audit_status: 'ok',
      seniority_tier: 'Senior',
      ats_checklist: {
        score: 85,
        missing_sections: ['Publications'],
        missing_contact: false,
        non_linear_warning: false,
        encoding_warning: false,
        sections: [
          { section: 'Contact Information', present: true },
          { section: 'Work Experience', present: true },
          { section: 'Education', present: true },
          { section: 'Technical Skills', present: true },
          { section: 'Projects / Publications', present: false },
        ],
      },
      cv_analysis: {
        strengths: ['Strong backend background in Python and FastAPI.'],
        gaps: [{ label: 'Cloud Deployment', severity: 'CRITICAL', rationale: 'Needs AWS experience.' }],
        vague_claims: ['Handled scaling.'],
      },
      star_targets: [
        {
          id: 1,
          topic: 'System Architecture',
          target_situation: 'Design high-throughput distributed pipeline.',
          coaching_tip: 'Focus on latency tradeoffs.',
        },
      ],
      star_feedback: [],
      consistency_flags: [],
      scores_history: [
        {
          round: 1,
          communication_clarity: 85,
          technical_depth: 90,
          star_completeness: 80,
          confidence_ratio: 95,
        },
      ],
    };

    const activeChat = {
      chat_id: 'chat-1',
      title: 'Candidate',
      status: 'completed',
      analysis_results_json: JSON.stringify(analysisPayload),
    };

    render(
      <InterviewSimulatorWorkspace
        chats={[activeChat]}
        chatId="chat-1"
        messages={[]}
        setChatId={vi.fn()}
        setMessages={vi.fn()}
        setChats={vi.fn()}
        onNavigateHome={vi.fn()}
        workspaceType="interview-simulator"
      />
    );

    // Verify ATS Structure Score, Seniority Badge, and Missing Section in Sidebar
    expect(screen.getByText(/85\/100/)).toBeDefined();
    expect(screen.getByText('Senior')).toBeDefined();
    expect(screen.getByText(/Missing: Publications/i)).toBeDefined();

    // Click the CV Analysis tool button to open drawer
    const cvToolBtn = screen.getByTitle(/CV Analysis & Gaps/i);
    fireEvent.click(cvToolBtn);

    // Verify Drawer opens with strengths and gaps
    expect(screen.getByText(/CV DECK ANALYSIS & GAPS/i)).toBeDefined();
    expect(screen.getByText(/Strong backend background in Python and FastAPI./i)).toBeDefined();
    expect(screen.getByText(/Cloud Deployment/i)).toBeDefined();
  });

  it('renders CitationDrawer with snippet fallback when citation has no text field', () => {
    const citation = {
      page: 2,
      snippet: 'Quantifiable metric: boosted performance by 45%.',
    };

    render(
      <CitationDrawer
        isOpen={true}
        onClose={vi.fn()}
        citation={citation}
      />
    );

    expect(screen.getByText(/Page 2/i)).toBeDefined();
    expect(screen.getByText(/boosted performance by 45%/i)).toBeDefined();
  });
});
