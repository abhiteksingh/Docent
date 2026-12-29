import { Routes, Route, Navigate, useNavigate, useLocation } from 'react-router-dom'
import { useState, useEffect } from 'react'

import GeneralWorkspace from "./workspaces/general/GeneralWorkspace"
import ContractAuditorWorkspace from "./workspaces/contract-auditor/ContractAuditorWorkspace"
import SpacedLearningWorkspace from "./workspaces/spaced-learning/SpacedLearningWorkspace"
import SpreadsheetAnalyticsWorkspace from "./workspaces/spreadsheet-analytics/SpreadsheetAnalyticsWorkspace"
import InterviewSimulatorWorkspace from "./workspaces/interview-simulator/InterviewSimulatorWorkspace"
import { GoogleOAuthProvider } from '@react-oauth/google'
import LandingPage from "./components/LandingPage"
import AuthModal from "./components/AuthModal"
import LegalPage from "./components/LegalPage"
import { AuthProvider, useAuth } from "./context/AuthContext"
import { ROUTES } from "./routes"
import API_BASE, { authFetch, fetchChatStatuses } from "./api"

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID;

function AppContent({ onNavigate, onSignOut }) {
  const [messages, setMessages] = useState([])
  const [chatId, setChatId] = useState("")
  const [chats, setChats] = useState([])

  const location = useLocation()

  const [prevPath, setPrevPath] = useState(location.pathname)
  if (location.pathname !== prevPath) {
    setPrevPath(location.pathname)
    setChatId("")
    setMessages([])
    setChats([])
  }

  const currentRoute = Object.values(ROUTES).find(r => r.path === location.pathname)
  const workspaceType = currentRoute.name
  const selectedStatus = chats.find(chat => chat.chat_id === chatId)?.status
  const processingIds = chats.filter(chat => chat.status === "processing").map(chat => chat.chat_id).sort().join(",")

  useEffect(() => {
    if (!chatId || !workspaceType) return
    let cancelled = false
    let timer
    let delay = 2000
    async function loadSelectedChat() {
      try {
        const response = await authFetch(`${API_BASE}/chats/${encodeURIComponent(chatId)}?workspace_type=${encodeURIComponent(workspaceType)}`)
        if (!response.ok) throw new Error("Chat detail request failed")
        const data = await response.json()
        if (data.chat.status !== selectedStatus) throw new Error("Chat status changed during detail request")
        if (!cancelled) setChats(previous => previous.map(chat => (
          chat.chat_id === chatId && chat.status === selectedStatus && data.chat.status === selectedStatus
            ? { ...chat, analysis_results_json: data.chat.analysis_results_json }
            : chat
        )))
      } catch (error) {
        if (!cancelled) {
          console.error("Chat detail error:", error)
          timer = setTimeout(loadSelectedChat, delay)
          delay = Math.min(delay * 2, 30000)
        }
      }
    }
    loadSelectedChat()
    return () => { cancelled = true; clearTimeout(timer) }
  }, [chatId, workspaceType, selectedStatus])

  useEffect(() => {
    if (!processingIds || !workspaceType) return
    let cancelled = false
    let timer
    let delay = 2000

    async function poll() {
      try {
        const response = await fetchChatStatuses(workspaceType, processingIds.split(','))
        if (!response.ok) throw new Error("Status request failed")
        const data = await response.json()
        if (cancelled) return
        setChats(previous => previous.map(chat => {
          const update = data.chats.find(item => item.chat_id === chat.chat_id)
          return update ? { ...chat, ...update } : chat
        }))
        delay = 2000
      } catch (error) {
        if (cancelled) return
        console.error("Polling error:", error)
        delay = Math.min(delay * 2, 30000)
      }
      if (!cancelled) timer = setTimeout(poll, delay)
    }

    timer = setTimeout(poll, delay)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [processingIds, workspaceType])

  const workspaceProps = {
    chatId,
    setChatId,
    messages,
    setMessages,
    chats,
    setChats,
    onNavigateHome: () => onNavigate(ROUTES.LANDING),
    onNavigate,
    onSignOut,
  }

  return (
    <Routes>
      <Route path={ROUTES.CHAT.path} element={<GeneralWorkspace {...workspaceProps} />} />
      <Route path={ROUTES.AUDITOR.path} element={<ContractAuditorWorkspace {...workspaceProps} />} />
      <Route path={ROUTES.LEARNING.path} element={<SpacedLearningWorkspace {...workspaceProps} />} />
      <Route path={ROUTES.ANALYTICS.path} element={<SpreadsheetAnalyticsWorkspace {...workspaceProps} />} />
      <Route path={ROUTES.SIMULATOR.path} element={<InterviewSimulatorWorkspace {...workspaceProps} />} />
    </Routes>
  );
}

function AuthenticatedApp() {
  const { user, loading, signOut } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const isWorkspace = Object.values(ROUTES).some(route => route.path === location.pathname && route.path !== ROUTES.LANDING.path);
  const onNavigate = (route) => navigate(route.path);
  const onSignOut = async () => {
    try {
      await signOut();
      onNavigate(ROUTES.LANDING);
    } catch {
      window.alert('Could not sign out. Please try again.');
    }
  };
  let page = <LandingPage onNavigate={onNavigate} onSignOut={onSignOut} />;
  if (isWorkspace && user && !loading) page = <AppContent key={user.id} onNavigate={onNavigate} onSignOut={onSignOut} />;
  else if (isWorkspace) page = loading ? <p className="dawn waiting" role="status">Opening your workspace…</p> : <Navigate to={ROUTES.LANDING.path} replace />;
  return <><AuthModal />{page}</>;
}

function App() {
  const { pathname } = useLocation();
  if (pathname === '/terms' || pathname === '/privacy') return <LegalPage page={pathname.slice(1)} />;
  const content = <AuthProvider><AuthenticatedApp /></AuthProvider>;
  return GOOGLE_CLIENT_ID ? <GoogleOAuthProvider clientId={GOOGLE_CLIENT_ID}>{content}</GoogleOAuthProvider> : content;
}

export default App;
