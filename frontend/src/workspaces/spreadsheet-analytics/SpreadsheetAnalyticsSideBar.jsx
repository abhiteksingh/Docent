import { useEffect } from 'react';
import API_BASE, { authFetch, parseErrorDetail } from '../../api';

const capitalizeTitle = (str = "") => {
  if (!str) return "Dataset";
  return str.charAt(0).toUpperCase() + str.slice(1);
};

function SpreadsheetAnalyticsSideBar({
  chats,
  chatId,
  setChats,
  setChatId,
  setMessages,
  onDrop,
  setError = null
}) {
  useEffect(() => {
    async function fetchChats() {
      try {
        const response = await authFetch(`${API_BASE}/chats?workspace_type=spreadsheet-analytics`);
        if (response.ok) {
          const data = await response.json();
          setChats(data.chats);
        }
      } catch (error) {
        console.error(error);
      }
    }
    fetchChats();
  }, [setChats]);

  const handleChatSelect = async (selectedId) => {
    try {
      setChatId(selectedId);
      const response = await authFetch(`${API_BASE}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: selectedId })
      });
      if (response.ok) {
        const data = await response.json();
        setMessages(data.messages);
      }
    } catch (error) {
      console.error(error);
    }
  };

  const handleNewChat = () => {
    setChatId("");
    setMessages([]);
  };

  const handleDelete = async (chatIdToDelete, e) => {
    e.stopPropagation();
    try {
      const response = await authFetch(`${API_BASE}/delete`, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chatIdToDelete })
      });
      if (!response.ok) {
        const msg = await parseErrorDetail(response, "Failed to delete chat.");
        if (setError) setError(msg);
        return;
      }
      setChats(prev => prev.filter(chat => chat.chat_id !== chatIdToDelete));
      if (chatId === chatIdToDelete) {
        setChatId("");
        setMessages([]);
      }
    } catch (error) {
      console.error(error);
      if (setError) setError(error?.message || "Failed to delete chat.");
    }
  };

  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0];
    if (file) {
      onDrop([file]);
    }
  };

  const activeChat = chats.find(c => c.chat_id === chatId);

  return (
    <div className="h-screen w-[280px] bg-[#1A1B1F] border-r border-[#2A2A2A] p-6 flex flex-col justify-between shrink-0 z-20 font-mono text-[11px] text-[#E3E3E3] select-none">
      <div className="flex-1 flex flex-col gap-6 overflow-hidden">
        
        <div className="mb-2 flex items-center justify-between border-b border-[#2A2A2A] pb-4 select-none gap-2">
          <div className="min-w-0 flex-1 select-none">
            <span className="font-extrabold text-sm tracking-tight text-white font-body select-none truncate block">
              Data Analytics
            </span>
          </div>
          <button 
            onClick={handleNewChat} 
            className="text-[10px] bg-[#3ECF8E]/20 border border-[#3ECF8E]/40 hover:bg-[#3ECF8E]/30 text-[#3ECF8E] px-2.5 py-1 rounded-lg font-body font-medium transition cursor-pointer shrink-0 select-none"
          >
            + New Sheet
          </button>
        </div>

        {/* Upload row */}
        <div className="flex flex-col gap-3">
          <h3 className="text-[10px] font-bold text-[#8A8A8A] tracking-wider uppercase">Active Datasets</h3>
          {activeChat ? (
            <div className="bg-[#0D0E10] border border-[#2A2A2A] p-3 rounded-lg flex items-center justify-between group">
              <span className="truncate text-white text-[10px] font-mono" title={capitalizeTitle(activeChat.title)}>
                {capitalizeTitle(activeChat.title)}
              </span>
            </div>
          ) : (
            <label className="border border-dashed border-[#2A2A2A] hover:border-[#3ECF8E]/40 rounded-lg p-5 text-center text-[#8A8A8A] cursor-pointer block">
              <span>DRAG DATASET HERE OR CLICK</span>
              <input type="file" accept=".pdf,.docx,.doc,.pptx,.ppt,.xlsx,.xls,.csv,.txt,.md" onChange={handleFileUpload} className="hidden" />
            </label>
          )}
        </div>

        {/* Dataset History list */}
        <div className="flex-grow flex flex-col min-h-0 pt-2 border-t border-[#2A2A2A]">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-[10px] font-bold text-[#8A8A8A] tracking-wider uppercase">
              DATASET HISTORY
            </h3>
          </div>
          <div className="flex-1 overflow-y-auto space-y-1.5 pr-1" style={{ scrollbarWidth: 'thin' }}>
            {chats?.map((c) => (
              <div 
                key={c.chat_id}
                onClick={() => handleChatSelect(c.chat_id)}
                className={`p-2 rounded-lg border flex items-center justify-between cursor-pointer transition select-none group text-left ${
                  chatId === c.chat_id 
                    ? 'bg-[#3ECF8E]/10 border-[#3ECF8E]/40 text-white font-bold' 
                    : 'bg-[#0D0E10] border-[#222] text-[#8A8A8A] hover:bg-[#16171A] hover:text-white'
                }`}
              >
                <div className="flex items-center min-w-0 flex-1">
                  <span className="truncate text-[10px] font-mono" title={capitalizeTitle(c.title)}>
                    {capitalizeTitle(c.title)}
                  </span>
                </div>
                <button 
                  onClick={(e) => handleDelete(c.chat_id, e)}
                  className="opacity-0 group-hover:opacity-100 p-1 text-[#8A8A8A] hover:text-red-400 rounded transition cursor-pointer shrink-0"
                  title="Delete dataset"
                >
                  <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="3 6 5 6 21 6"></polyline>
                    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                  </svg>
                </button>
              </div>
            ))}
          </div>
        </div>

      </div>
    </div>
  );
}

export default SpreadsheetAnalyticsSideBar;
