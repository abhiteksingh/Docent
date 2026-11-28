import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import AuthModal from '../AuthModal';

const mockCloseAuthModal = vi.fn();
const mockSignIn = vi.fn();
const mockSignUp = vi.fn();
const mockNavigate = vi.fn();

vi.mock('@react-oauth/google', () => ({
  GoogleLogin: () => <button>Google Login Mock</button>,
}));

vi.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
}));

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    authModal: { isOpen: true, targetRoute: null },
    closeAuthModal: mockCloseAuthModal,
    signIn: mockSignIn,
    signUp: mockSignUp,
    signInWithGoogle: vi.fn(),
    signInWithGoogleIdToken: vi.fn(),
  }),
}));

describe('AuthModal form reset and email confirmation removal tests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('resets email and password when switching between Sign In and Create Account tabs', () => {
    render(<AuthModal />);

    const emailInput = screen.getByPlaceholderText('name@company.com');
    const passwordInput = screen.getByPlaceholderText('••••••••');
    const signInTab = screen.getAllByRole('button', { name: 'Sign In' })[0];
    const createAccountTab = screen.getByRole('button', { name: 'Create Account' });

    // Initial state: empty
    expect(emailInput.value).toBe('');
    expect(passwordInput.value).toBe('');

    // Type credentials in Sign In mode
    fireEvent.change(emailInput, { target: { value: 'user@example.com' } });
    fireEvent.change(passwordInput, { target: { value: 'secret123' } });
    expect(emailInput.value).toBe('user@example.com');
    expect(passwordInput.value).toBe('secret123');

    // Switch to Create Account -> inputs must reset to empty
    fireEvent.click(createAccountTab);
    expect(emailInput.value).toBe('');
    expect(passwordInput.value).toBe('');

    // Type credentials in Create Account mode
    fireEvent.change(emailInput, { target: { value: 'newuser@example.com' } });
    fireEvent.change(passwordInput, { target: { value: 'password456' } });
    expect(emailInput.value).toBe('newuser@example.com');
    expect(passwordInput.value).toBe('password456');

    // Switch back to Sign In -> inputs must reset to empty
    fireEvent.click(signInTab);
    expect(emailInput.value).toBe('');
    expect(passwordInput.value).toBe('');
  });

  it('resets fields and calls closeAuthModal when close button is clicked', () => {
    render(<AuthModal />);

    const emailInput = screen.getByPlaceholderText('name@company.com');
    const passwordInput = screen.getByPlaceholderText('••••••••');
    const closeBtn = screen.getByRole('button', { name: 'Close' });

    fireEvent.change(emailInput, { target: { value: 'temp@example.com' } });
    fireEvent.change(passwordInput, { target: { value: 'mypassword' } });

    fireEvent.click(closeBtn);
    expect(mockCloseAuthModal).toHaveBeenCalledTimes(1);
    expect(emailInput.value).toBe('');
    expect(passwordInput.value).toBe('');
  });

  it('does not display any email confirmation notice screen', () => {
    render(<AuthModal />);
    expect(screen.queryByText(/Check your email/i)).toBeNull();
    expect(screen.queryByText(/We sent a confirmation link/i)).toBeNull();
  });

  it('displays Welcome to Docent dialog on successful sign-up and enters Docent on click', async () => {
    mockSignUp.mockResolvedValueOnce({
      user: { id: 'user-1', identities: [{ id: 'ident-1' }] },
      session: { access_token: 'valid-token' },
    });

    render(<AuthModal />);

    // Switch to Create Account
    const createAccountTab = screen.getByRole('button', { name: 'Create Account' });
    fireEvent.click(createAccountTab);

    const emailInput = screen.getByPlaceholderText('name@company.com');
    const passwordInput = screen.getByPlaceholderText('••••••••');
    const submitBtn = screen.getByRole('button', { name: 'Create Free Account' });

    fireEvent.change(emailInput, { target: { value: 'fresh@example.com' } });
    fireEvent.change(passwordInput, { target: { value: 'securepass123' } });

    fireEvent.click(submitBtn);

    // Expect Welcome dialog to appear
    expect(await screen.findByText('Welcome to Docent!')).toBeDefined();
    expect(screen.getByText(/Your account has been created successfully. You are now signed in./i)).toBeDefined();

    const enterBtn = screen.getByRole('button', { name: /Enter Docent/i });
    fireEvent.click(enterBtn);
    expect(mockCloseAuthModal).toHaveBeenCalled();
  });

  it('detects duplicate email and displays clear error banner', async () => {
    // When Supabase email enumeration protection is ON, it returns user with empty identities
    mockSignUp.mockResolvedValueOnce({
      user: { id: 'user-obfuscated', identities: [] },
      session: null,
    });

    render(<AuthModal />);

    // Switch to Create Account
    const createAccountTab = screen.getByRole('button', { name: 'Create Account' });
    fireEvent.click(createAccountTab);

    const emailInput = screen.getByPlaceholderText('name@company.com');
    const passwordInput = screen.getByPlaceholderText('••••••••');
    const submitBtn = screen.getByRole('button', { name: 'Create Free Account' });

    fireEvent.change(emailInput, { target: { value: 'duplicate@example.com' } });
    fireEvent.change(passwordInput, { target: { value: 'securepass123' } });

    fireEvent.click(submitBtn);

    // Expect duplicate error banner
    expect(await screen.findByText(/An account with this email already exists/i)).toBeDefined();
    expect(screen.queryByText('Welcome to Docent!')).toBeNull();
  });
});
