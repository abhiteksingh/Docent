import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { GoogleLogin } from '@react-oauth/google';
import { useAuth } from '../context/AuthContext';
import { authErrorMessage } from '../api';
import Popup from './Popup';

const HAS_GOOGLE_CLIENT_ID = Boolean(import.meta.env.VITE_GOOGLE_CLIENT_ID);

export default function AuthModal() {
  const { authModal, closeAuthModal, signIn, signUp, signInWithGoogle, signInWithGoogleIdToken } = useAuth();
  const navigate = useNavigate();

  const [isSignUp, setIsSignUp] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [welcomeNotice, setWelcomeNotice] = useState(false);

  if (!authModal.isOpen) return null;

  const resetForm = () => {
    setEmail('');
    setPassword('');
    setError('');
    setWelcomeNotice(false);
  };

  const handleTabSwitch = (signUpMode) => {
    if (isSignUp !== signUpMode) {
      setIsSignUp(signUpMode);
      resetForm();
    }
  };

  const handleClose = () => {
    resetForm();
    setIsSignUp(false);
    closeAuthModal();
  };

  const handleEnterDocent = () => {
    resetForm();
    closeAuthModal();
    if (authModal.targetRoute) {
      navigate(authModal.targetRoute);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      if (isSignUp) {
        const res = await signUp(email, password);
        if (res?.user && (!res.user.identities || res.user.identities.length === 0)) {
          setError('An account with this email already exists. Please sign in instead.');
          return;
        }
        if (!res?.session) {
          setError('Sign-in could not be completed. Please try signing in or contact support.');
          return;
        }
        setWelcomeNotice(true);
        return;
      } else {
        await signIn(email, password);
      }

      resetForm();
      closeAuthModal();
      if (authModal.targetRoute) {
        navigate(authModal.targetRoute);
      }
    } catch (err) {
      setError(authErrorMessage(err, 'Authentication failed. Please try again.'));
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleSignIn = async () => {
    setError('');
    try {
      await signInWithGoogle();
    } catch (err) {
      setError(authErrorMessage(err, 'Google sign-in failed. Please try again.'));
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
      resetForm();
      closeAuthModal();
      if (authModal.targetRoute) {
        navigate(authModal.targetRoute);
      }
    } catch (err) {
      setError(authErrorMessage(err, 'Google sign-in failed. Please try again.'));
    } finally {
      setLoading(false);
    }
  };

  const handleGoogleError = () => {
    setError('Google sign-in was cancelled or failed.');
  };

  return (
    <Popup label="Sign in to Docent" onClose={handleClose}>
      <button type="button" className="cross" onClick={handleClose} aria-label="Close">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
      </button>
      {welcomeNotice ? (
        <>
          <h2>Welcome to Docent!</h2>
          <p>Your account has been created successfully. You are now signed in.</p>
          <div className="end"><button type="button" className="main" onClick={handleEnterDocent}>Enter Docent</button></div>
        </>
      ) : (
        <>
          <h2>{isSignUp ? 'Create your account' : 'Sign in to Docent'}</h2>
          {HAS_GOOGLE_CLIENT_ID ? (
            <GoogleLogin
              onSuccess={handleGoogleSuccess}
              onError={handleGoogleError}
              theme="outline"
              shape="pill"
              size="large"
              width={String(Math.min(392, window.innerWidth - 76))}
              text="continue_with"
            />
          ) : (
            <button type="button" className="google" onClick={handleGoogleSignIn}>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path fill="#EA4335" d="M12 5c1.6 0 3 .6 4.1 1.6l3.1-3.1C17.3 1.7 14.8 1 12 1 7.4 1 3.5 3.6 1.6 7.4l3.7 2.9C6.2 7.4 8.9 5 12 5z" />
                <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.6h6.5c-.3 1.5-1.1 2.8-2.4 3.7l3.7 2.9c2.2-2 3.7-5 3.7-8.9z" />
                <path fill="#FBBC05" d="M5.3 14.7c-.2-.7-.4-1.5-.4-2.7s.1-2 .4-2.7L1.6 6.4C.6 8.3 0 10.1 0 12s.6 3.7 1.6 5.6l3.7-2.9z" />
                <path fill="#34A853" d="M12 23c3.2 0 6-1.1 8-3l-3.7-2.9c-1.1.7-2.5 1.2-4.3 1.2-3.1 0-5.8-2.4-6.7-5.3L1.6 16C3.5 19.8 7.4 23 12 23z" />
              </svg>
              Continue with Google
            </button>
          )}
          <p className="or">or use your email</p>
          <div className="choice">
            <button type="button" aria-pressed={!isSignUp} onClick={() => handleTabSwitch(false)}>Sign In</button>
            <button type="button" aria-pressed={isSignUp} onClick={() => handleTabSwitch(true)}>Create Account</button>
          </div>
          {error && <p className="wrong" role="alert">{error}</p>}
          <form onSubmit={handleSubmit}>
            <label>Email Address
              <input type="email" required autoComplete="email" placeholder="name@company.com"
                value={email} onChange={(e) => setEmail(e.target.value)} />
            </label>
            <label>Password
              <input type="password" required minLength={6} autoComplete={isSignUp ? 'new-password' : 'current-password'} placeholder="••••••••"
                value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <button type="submit" className="main wide" disabled={loading}>
              {loading ? 'Please wait…' : isSignUp ? 'Create Free Account' : 'Sign In'}
            </button>
          </form>
          <p className="terms">By continuing, you agree to Docent’s <a href="/terms" target="_blank">Terms of Service</a> and <a href="/privacy" target="_blank">Privacy Policy</a>.</p>
        </>
      )}
    </Popup>
  );
}
