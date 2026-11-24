import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { GoogleLogin } from '@react-oauth/google';
import { useAuth } from '../context/AuthContext';
import { ROUTES } from '../routes';

const HAS_GOOGLE_CLIENT_ID = Boolean(import.meta.env.VITE_GOOGLE_CLIENT_ID);

export default function AuthModal() {
  const { authModal, closeAuthModal, signIn, signUp, signInWithGoogle, signInWithGoogleIdToken } = useAuth();
  const navigate = useNavigate();

  const [isSignUp, setIsSignUp] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [confirmationNotice, setConfirmationNotice] = useState(false);

  if (!authModal.isOpen) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      if (isSignUp) {
        const res = await signUp(email, password);
        // If Supabase has email confirmation enabled
        if (res.user && !res.session) {
          setConfirmationNotice(true);
          setLoading(false);
          return;
        }
      } else {
        await signIn(email, password);
      }

      // Successful auth -> forward to target route if requested, otherwise stay on front page
      closeAuthModal();
      if (authModal.targetRoute) {
        navigate(authModal.targetRoute);
      }
    } catch (err) {
      setError(err.message || 'Authentication failed. Please check your credentials.');
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleSignIn = async () => {
    setError('');
    try {
      await signInWithGoogle();
    } catch (err) {
      setError(err.message || 'Google sign-in failed. Please try again.');
    }
  };

  const handleGoogleSuccess = async (credentialResponse) => {
    setError('');
    setLoading(true);
    try {
      if (!credentialResponse?.credential) {
        throw new Error('No credential received from Google.');
      }
      await signInWithGoogleIdToken(credentialResponse.credential);
      // Successful auth -> forward to target route if requested, otherwise stay on front page
      closeAuthModal();
      if (authModal.targetRoute) {
        navigate(authModal.targetRoute);
      }
    } catch (err) {
      setError(err.message || 'Google sign-in failed. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleError = () => {
    setError('Google sign-in was cancelled or failed.');
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-md animate-in fade-in duration-200">
      <div 
        className="relative w-full max-w-md bg-[#121824] border border-[#27374D] rounded-2xl p-7 shadow-[0_25px_60px_rgba(0,0,0,0.85)] text-[#DDE6ED]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Close Button */}
        <button
          onClick={closeAuthModal}
          className="absolute top-5 right-5 text-[#9DB2BF] hover:text-[#DDE6ED] transition-colors text-lg cursor-pointer bg-transparent border-0"
          aria-label="Close"
        >
          ✕
        </button>

        {/* Brand Header */}
        <div className="text-center mb-6">
          <div className="inline-flex items-center gap-2 mb-2">
            <span className="font-sans text-2xl font-bold tracking-tight text-[#DDE6ED]">Docent</span>
            <span className="w-2 h-2 bg-[#9DB2BF] rounded-full mt-1 shadow-[0_0_8px_#9DB2BF]"></span>
          </div>

          {/* Contextual Target Banner if coming from a workspace card */}
          {authModal.message ? (
            <div className="mt-2 py-1 px-3 rounded-full bg-[#27374D]/60 border border-[#526D82]/50 text-xs font-mono text-[#9DB2BF] inline-block max-w-full truncate">
              {authModal.message}
            </div>
          ) : (
            <p className="text-xs text-[#9DB2BF] font-mono mt-1">
              Sign in to access your workspaces & documents
            </p>
          )}
        </div>

        {/* Confirmation message for new email accounts */}
        {confirmationNotice ? (
          <div className="text-center py-6">
            <div className="w-12 h-12 mx-auto rounded-full bg-[#27374D] border border-[#526D82] flex items-center justify-center text-xl mb-4">
              ✉️
            </div>
            <h3 className="text-base font-bold text-[#DDE6ED] mb-2">Check your email</h3>
            <p className="text-xs text-[#9DB2BF] leading-relaxed mb-6">
              We sent a confirmation link to <span className="text-[#DDE6ED] font-mono">{email}</span>. Click the link to complete your sign-up.
            </p>
            <button
              onClick={closeAuthModal}
              className="w-full bg-[#27374D] hover:bg-[#526D82] text-[#DDE6ED] py-2.5 rounded-lg text-xs font-bold font-sans transition-all cursor-pointer"
            >
              Done
            </button>
          </div>
        ) : (
          <>
            {/* Google OAuth Button */}
            {HAS_GOOGLE_CLIENT_ID ? (
              <div className="w-full flex justify-center mb-5 overflow-hidden rounded-xl">
                <GoogleLogin
                  onSuccess={handleGoogleSuccess}
                  onError={handleGoogleError}
                  theme="filled_black"
                  shape="pill"
                  size="large"
                  width="380"
                  text="continue_with"
                />
              </div>
            ) : (
              <button
                onClick={handleGoogleSignIn}
                type="button"
                className="w-full flex items-center justify-center gap-3 py-2.5 px-4 bg-[#0B0E14] hover:bg-[#1a2232] border border-[#27374D] hover:border-[#526D82] rounded-xl text-xs font-medium text-[#DDE6ED] transition-all duration-200 cursor-pointer mb-5 shadow-sm"
              >
                <svg className="w-4 h-4" viewBox="0 0 24 24">
                  <path fill="#EA4335" d="M12 5c1.6 0 3 .6 4.1 1.6l3.1-3.1C17.3 1.7 14.8 1 12 1 7.4 1 3.5 3.6 1.6 7.4l3.7 2.9C6.2 7.4 8.9 5 12 5z" />
                  <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.6h6.5c-.3 1.5-1.1 2.8-2.4 3.7l3.7 2.9c2.2-2 3.7-5 3.7-8.9z" />
                  <path fill="#FBBC05" d="M5.3 14.7c-.2-.7-.4-1.5-.4-2.7s.1-2 .4-2.7L1.6 6.4C.6 8.3 0 10.1 0 12s.6 3.7 1.6 5.6l3.7-2.9z" />
                  <path fill="#34A853" d="M12 23c3.2 0 6-1.1 8-3l-3.7-2.9c-1.1.7-2.5 1.2-4.3 1.2-3.1 0-5.8-2.4-6.7-5.3L1.6 16C3.5 19.8 7.4 23 12 23z" />
                </svg>
                Continue with Google
              </button>
            )}

            {/* Divider */}
            <div className="flex items-center gap-3 mb-5">
              <div className="flex-1 h-[1px] bg-[#27374D]"></div>
              <span className="text-[10px] uppercase font-mono text-[#9DB2BF]/80 tracking-wider">or with email</span>
              <div className="flex-1 h-[1px] bg-[#27374D]"></div>
            </div>

            {/* Tab Switcher: Sign In vs Sign Up */}
            <div className="flex bg-[#0B0E14] p-1 rounded-xl border border-[#27374D]/80 mb-5">
              <button
                type="button"
                onClick={() => { setIsSignUp(false); setError(''); }}
                className={`flex-1 py-1.5 text-xs font-medium rounded-lg transition-all cursor-pointer ${
                  !isSignUp
                    ? 'bg-[#27374D] text-[#DDE6ED] shadow-sm font-semibold'
                    : 'text-[#9DB2BF] hover:text-[#DDE6ED]'
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() => { setIsSignUp(true); setError(''); }}
                className={`flex-1 py-1.5 text-xs font-medium rounded-lg transition-all cursor-pointer ${
                  isSignUp
                    ? 'bg-[#27374D] text-[#DDE6ED] shadow-sm font-semibold'
                    : 'text-[#9DB2BF] hover:text-[#DDE6ED]'
                }`}
              >
                Create Account
              </button>
            </div>

            {/* Error Banner */}
            {error && (
              <div className="mb-4 p-3 rounded-lg bg-red-950/40 border border-red-800/60 text-red-200 text-xs font-sans leading-relaxed">
                {error}
              </div>
            )}

            {/* Form */}
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-[11px] font-mono uppercase tracking-wider text-[#9DB2BF] mb-1.5">
                  Email Address
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@company.com"
                  className="w-full bg-[#0B0E14] border border-[#27374D] focus:border-[#526D82] focus:ring-1 focus:ring-[#526D82] rounded-xl px-3.5 py-2.5 text-xs text-[#DDE6ED] placeholder-[#526D82] outline-none transition-all font-sans"
                />
              </div>

              <div>
                <label className="block text-[11px] font-mono uppercase tracking-wider text-[#9DB2BF] mb-1.5">
                  Password
                </label>
                <input
                  type="password"
                  required
                  minLength={6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full bg-[#0B0E14] border border-[#27374D] focus:border-[#526D82] focus:ring-1 focus:ring-[#526D82] rounded-xl px-3.5 py-2.5 text-xs text-[#DDE6ED] placeholder-[#526D82] outline-none transition-all font-sans"
                />
              </div>

              <button
                type="submit"
                disabled={loading}
                className="w-full bg-[#27374D] hover:bg-[#526D82] text-[#DDE6ED] border border-[#526D82]/60 hover:border-[#9DB2BF] py-3 rounded-xl text-xs font-bold tracking-wide font-sans transition-all duration-200 cursor-pointer shadow-md disabled:opacity-50 mt-2"
              >
                {loading ? 'Please wait...' : isSignUp ? 'Create Free Account' : 'Sign In'}
              </button>
            </form>

            {/* Privacy & Zero-Training Trust Notice */}
            <div className="pt-3 text-center space-y-1.5 border-t border-[#27374D]/40 mt-5">
              <div className="flex items-center justify-center gap-1.5 text-[11px] text-[#9DB2BF]">
                <svg className="w-3.5 h-3.5 text-[#526D82] shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect>
                  <path d="M7 11V7a5 5 0 0 1 10 0v4"></path>
                </svg>
                <span>Your documents & chats are encrypted and never used to train AI</span>
              </div>
              <p className="text-[10px] text-[#526D82] leading-normal font-sans">
                By continuing, you agree to Docent's Terms of Service and Privacy Policy.
              </p>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
