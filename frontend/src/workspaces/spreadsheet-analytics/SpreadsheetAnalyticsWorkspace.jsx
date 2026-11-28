import { useState, useEffect, useRef } from 'react';
import { useDropzone } from 'react-dropzone';
import UploadZone from '../../components/UploadZone';
import MessageList from '../../components/MessageList';
import SpreadsheetAnalyticsSideBar from './SpreadsheetAnalyticsSideBar';
import CitationDrawer from '../../components/CitationDrawer';
import API_BASE, { authFetch, parseErrorDetail, formatDropRejectionError } from '../../api';
import { streamChat } from '../../stream';

function SpreadsheetAnalyticsWorkspace({ chatId, setChatId, messages, setMessages, chats, setChats, onNavigateHome }) {
  const [question, setQuestion] = useState("");
  const [uploading, setUploading] = useState(false);
  const [chatLoading, setChatLoading] = useState(false);
  const [error, setError] = useState(null);
  const [selectedCitation, setSelectedCitation] = useState(null);
  const [contextChip, setContextChip] = useState(null);

  // Honest Dataset Analytics Model State
  const [targetMetric, setTargetMetric] = useState("");
  const [baselineTotal, setBaselineTotal] = useState(0.0);
  const [scalingPercent, setScalingPercent] = useState(0); // -50 to +50
  const [correlations, setCorrelations] = useState({});
  const [distribution, setDistribution] = useState({ bins: [], min: 0.0, max: 0.0 });
  const [trend, setTrend] = useState([]);
  const [trendType, setTrendType] = useState("row_order");
  const [trendLabel, setTrendLabel] = useState("");
  const [outliers, setOutliers] = useState([]);
  const [totalOutliersCount, setTotalOutliersCount] = useState(0);
  const [variables, setVariables] = useState([]);
  const [forecast, setForecast] = useState({});
  const [outcomeMetric, setOutcomeMetric] = useState(0.0);

  // Canvas visual rendering mode: "trend" | "distribution"
  const [canvasMode, setCanvasMode] = useState("trend");

  // Utility drawer states
  const [pinnedScenarios, setPinnedScenarios] = useState([
    { id: 1, name: "Baseline Scenario", outcome: 0, scalingPercent: 0 }
  ]);
  const [assumptionLog, setAssumptionLog] = useState([
    { time: "00:00", event: "Dataset initialized & parameters loaded." }
  ]);

  const [activePanel, setActivePanel] = useState(null); // null | "canvas" | "tornado" | "scenarios" | "assumptions"
  const [toastMessage, setToastMessage] = useState(null);
  const [pinModalOpen, setPinModalOpen] = useState(false);
  const [pinScenarioName, setPinScenarioName] = useState("");

  const showToast = (msg) => {
    setToastMessage(msg);
    setTimeout(() => setToastMessage(null), 2400);
  };

  const canvasRef = useRef(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const currentChat = chats.find(c => c.chat_id === chatId);
  const isProcessing = currentChat?.status === "processing";
  const isFailed = currentChat?.status === "failed";

  // Scaled total calculated dynamically in real-time: sum(Y) * alpha
  const effectiveBaseline = baselineTotal || outcomeMetric || 0.0;
  const scaledTotal = effectiveBaseline * (1 + (scalingPercent || 0) / 100);
  const netVariance = scaledTotal - effectiveBaseline;

  // Load dataset parameters on chat change
  const [prevChatId, setPrevChatId] = useState(chatId);
  const [prevAnalysisJson, setPrevAnalysisJson] = useState(undefined);

  if (chatId !== prevChatId) {
    setPrevChatId(chatId);
    setQuestion("");
    setError(null);
    setSelectedCitation(null);
    setContextChip(null);
    setActivePanel(null);
    setScalingPercent(0);
    setPinModalOpen(false);
    setPinScenarioName("");
    setCanvasMode("trend");
  }

  const analysisJson = currentChat?.analysis_results_json || null;
  if (analysisJson !== prevAnalysisJson) {
    setPrevAnalysisJson(analysisJson);
    if (chatId && analysisJson) {
      try {
        const parsed = JSON.parse(analysisJson);
        const baseVal = parsed.baseline_total !== undefined
          ? parsed.baseline_total
          : (parsed.outcome_metric !== undefined ? parsed.outcome_metric : 0.0);
        setBaselineTotal(baseVal);
        setPinnedScenarios([
          { id: 1, name: "Baseline Scenario", outcome: baseVal, scalingPercent: 0, targetMetric: parsed.target_metric || "Primary Metric" }
        ]);
        if (parsed.correlations) setCorrelations(parsed.correlations);
        if (parsed.distribution) setDistribution(parsed.distribution);
        if (parsed.trend) setTrend(parsed.trend);
        if (parsed.trend_type) setTrendType(parsed.trend_type);
        if (parsed.trend_label) setTrendLabel(parsed.trend_label);
        if (parsed.outliers) setOutliers(parsed.outliers);
        setTotalOutliersCount(parsed.total_outliers || 0);
        if (parsed.variables) setVariables(parsed.variables);
        if (parsed.forecast) setForecast(parsed.forecast);
        if (parsed.outcome_metric !== undefined) setOutcomeMetric(parsed.outcome_metric);
        if (parsed.assumption_log && parsed.assumption_log.length > 0) {
          setAssumptionLog(parsed.assumption_log);
        }
      } catch (e) {
        console.error("Failed to parse sheet analytics metrics:", e);
      }
    } else {
      setTargetMetric("");
      setBaselineTotal(0.0);
      setScalingPercent(0);
      setPinnedScenarios([{ id: 1, name: "Baseline Scenario", outcome: 0, scalingPercent: 0 }]);
      setCorrelations({});
      setDistribution({ bins: [], min: 0.0, max: 0.0 });
      setTrend([]);
      setTrendType("row_order");
      setTrendLabel("");
      setOutliers([]);
      setTotalOutliersCount(0);
      setVariables([]);
      setForecast({});
      setOutcomeMetric(0.0);
      setAssumptionLog([]);
    }
  }

  // Canvas 2D Data Rendering
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    const width = canvas.width = canvas.clientWidth;
    const height = canvas.height = canvas.clientHeight;

    // Background and dark grid lines
    ctx.fillStyle = '#0D0E10';
    ctx.fillRect(0, 0, width, height);

    ctx.strokeStyle = 'rgba(255, 255, 255, 0.03)';
    ctx.lineWidth = 1;
    for (let x = 0; x < width; x += 40) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, height); ctx.stroke();
    }
    for (let y = 0; y < height; y += 40) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke();
    }

    if (canvasMode === "trend") {
      // 1. Trend Mode: Renders real points from trend or forecast.historical_points
      const points = (trend && trend.length > 0) 
        ? trend 
        : (forecast.historical_points && forecast.historical_points.length > 0)
          ? forecast.historical_points
          : [];

      if (points.length > 0) {
        const yVals = points.map(p => Number(p.y));
        let minY = Math.min(...yVals);
        let maxY = Math.max(...yVals);
        if (minY === maxY) {
          minY -= 1.0;
          maxY += 1.0;
        }

        const maxStr = maxY >= 1000 ? maxY.toLocaleString(undefined, {maximumFractionDigits: 0}) : maxY.toFixed(1);
        const minStr = minY >= 1000 ? minY.toLocaleString(undefined, {maximumFractionDigits: 0}) : minY.toFixed(1);

        ctx.font = '9px "JetBrains Mono", monospace';
        const maxLabelW = Math.max(ctx.measureText(maxStr).width, ctx.measureText(minStr).width);
        const padLeft = Math.max(56, Math.ceil(maxLabelW) + 16);
        const padRight = 20;
        const padTop = 32;
        const padBottom = 28;
        const plotWidth = width - padLeft - padRight;
        const plotHeight = height - padTop - padBottom;

        const mapX = (idx) => padLeft + (idx / Math.max(1, points.length - 1)) * plotWidth;
        const mapY = (val) => padTop + plotHeight - ((val - minY) / (maxY - minY)) * plotHeight;

        // Area gradient beneath trend line
        const grad = ctx.createLinearGradient(0, padTop, 0, height - padBottom);
        grad.addColorStop(0, 'rgba(62, 207, 142, 0.22)');
        grad.addColorStop(1, 'rgba(62, 207, 142, 0.0)');

        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.moveTo(mapX(0), height - padBottom);
        points.forEach((p, idx) => {
          ctx.lineTo(mapX(idx), mapY(p.y));
        });
        ctx.lineTo(mapX(points.length - 1), height - padBottom);
        ctx.closePath();
        ctx.fill();

        // Stroke line
        ctx.strokeStyle = '#3ECF8E';
        ctx.lineWidth = 2.0;
        ctx.beginPath();
        points.forEach((p, idx) => {
          const x = mapX(idx);
          const y = mapY(p.y);
          if (idx === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
        ctx.stroke();

        // Dots on points if reasonably sized
        if (points.length <= 40) {
          ctx.fillStyle = '#3ECF8E';
          points.forEach((p, idx) => {
            ctx.beginPath();
            ctx.arc(mapX(idx), mapY(p.y), 2.5, 0, Math.PI * 2);
            ctx.fill();
          });
        }

        // Min/Max numeric labels
        ctx.fillStyle = '#8A8A8A';
        ctx.font = '9px "JetBrains Mono", monospace';
        ctx.fillText(maxStr, 8, padTop + 8);
        ctx.fillText(minStr, 8, height - padBottom);

        // Header Title (clean, concise, non-overflowing)
        ctx.fillStyle = '#9A9A9A';
        ctx.font = '9px "Inter", sans-serif';
        let cleanTitle;
        const hasValidMetric = targetMetric && targetMetric !== "PRIMARY METRIC" && targetMetric !== "Primary Column";
        const lowerLabel = (trendLabel || "").toLowerCase();

        if (lowerLabel.includes("month")) {
          cleanTitle = hasValidMetric ? `${targetMetric} Trend (Monthly)` : "Monthly Trend";
        } else if (lowerLabel.includes("date") || lowerLabel.includes("day") || trendType === "date") {
          cleanTitle = hasValidMetric ? `${targetMetric} Trend (Timeline)` : "Timeline Trend";
        } else if (hasValidMetric) {
          cleanTitle = `${targetMetric} Trend`;
        } else {
          cleanTitle = "Sequence Trend";
        }
        ctx.fillText(cleanTitle, 10, 16);

        // X-axis honest labels (start and end with precise text measurement)
        if (points.length >= 2) {
          const startLbl = String(points[0].label || points[0].x);
          const endLbl = String(points[points.length - 1].label || points[points.length - 1].x);
          ctx.fillStyle = '#8A8A8A';
          ctx.font = '8px "JetBrains Mono", monospace';
          ctx.fillText(startLbl, padLeft, height - 10);
          const endW = ctx.measureText(endLbl).width;
          ctx.fillText(endLbl, width - padRight - endW, height - 10);
        }
      } else {
        ctx.fillStyle = '#6A6A6A';
        ctx.font = '10px "Inter", sans-serif';
        ctx.fillText("No numeric trend sequence available for this dataset.", 20, height / 2);
      }

    } else if (canvasMode === "distribution") {
      // 2. Distribution Mode: Renders real frequency histogram bins
      const bins = distribution && distribution.bins && distribution.bins.length > 0 ? distribution.bins : [];

      if (bins.length > 0) {
        const counts = bins.map(b => b.count);
        const maxCount = Math.max(...counts, 1);

        const padLeft = 35;
        const padRight = 20;
        const padTop = 32;
        const padBottom = 28;
        const plotWidth = width - padLeft - padRight;
        const plotHeight = height - padTop - padBottom;
        const barWidth = plotWidth / bins.length;

        bins.forEach((b, idx) => {
          const barHeight = (b.count / maxCount) * plotHeight;
          const x = padLeft + idx * barWidth;
          const y = padTop + plotHeight - barHeight;

          // Fill bar with emerald green
          ctx.fillStyle = 'rgba(62, 207, 142, 0.75)';
          ctx.fillRect(x + 1.5, y, Math.max(2, barWidth - 3), barHeight);

          // Top edge accent
          ctx.fillStyle = '#3ECF8E';
          ctx.fillRect(x + 1.5, y, Math.max(2, barWidth - 3), 1.5);
        });

        // Min & Max range labels with precise measurement
        ctx.fillStyle = '#8A8A8A';
        ctx.font = '9px "JetBrains Mono", monospace';
        const minVal = distribution.min !== undefined ? distribution.min : bins[0].bin_start;
        const maxVal = distribution.max !== undefined ? distribution.max : bins[bins.length - 1].bin_end;
        const minStr = minVal >= 1000 ? minVal.toLocaleString(undefined, {maximumFractionDigits: 0}) : Number(minVal).toFixed(1);
        const maxStr = maxVal >= 1000 ? maxVal.toLocaleString(undefined, {maximumFractionDigits: 0}) : Number(maxVal).toFixed(1);
        ctx.fillText(minStr, padLeft, height - 10);
        const maxW = ctx.measureText(maxStr).width;
        ctx.fillText(maxStr, width - padRight - maxW, height - 10);

        // Header Title & Peak Badge (measured so they NEVER collide)
        ctx.fillStyle = '#9A9A9A';
        ctx.font = '9px "Inter", sans-serif';
        const peakText = `Peak: ${maxCount} rows`;
        const peakW = ctx.measureText(peakText).width;
        ctx.fillText(peakText, width - padRight - peakW, 16);

        const maxTitleW = width - padRight - peakW - 24;
        const hasValidMetric = targetMetric && targetMetric !== "PRIMARY METRIC" && targetMetric !== "Primary Column";
        let distTitle = hasValidMetric ? `${targetMetric} Distribution` : "Frequency Distribution";
        if (ctx.measureText(distTitle).width > maxTitleW) {
          while (distTitle.length > 10 && ctx.measureText(distTitle + "…").width > maxTitleW) {
            distTitle = distTitle.slice(0, -1);
          }
          distTitle += "…";
        }
        ctx.fillText(distTitle, 10, 16);
      } else {
        ctx.fillStyle = '#6A6A6A';
        ctx.font = '10px "Inter", sans-serif';
        ctx.fillText("No frequency distribution histogram available for this dataset.", 20, height / 2);
      }
    }
  }, [canvasMode, trend, distribution, forecast, targetMetric, activePanel, trendLabel, trendType]);

  const onDrop = async (acceptedFiles) => {
    if (!acceptedFiles || acceptedFiles.length === 0) return;
    setUploading(true);
    setError(null);

    try {
      const formData = new FormData();
      acceptedFiles.forEach((file) => {
        formData.append("files", file);
      });

      const response = await authFetch(`${API_BASE}/upload?workspace_type=spreadsheet-analytics`, {
        method: "POST",
        body: formData,
        timeoutMs: 120000
      });

      if (!response.ok) {
        throw new Error(await parseErrorDetail(response, "Parse failed."));
      }
      const data = await response.json();

      setChatId(data.chat_id);
      setMessages([]);
      setChats(prev => [{ chat_id: data.chat_id, title: data.title, status: data.status, workspace_type: "spreadsheet-analytics" }, ...prev]);
    } catch (err) {
      setError(err.message || "Parse failed.");
    } finally {
      setUploading(false);
    }
  };

  const { getRootProps, getInputProps } = useDropzone({
    onDrop,
    onDropRejected: (rejections) => setError(formatDropRejectionError(rejections)),
    maxSize: 20 * 1024 * 1024,
    accept: { 
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
      "application/vnd.ms-excel": [".xls"],
      "text/csv": [".csv"],
      "application/pdf": [".pdf"],
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [".docx"],
      "application/msword": [".doc"],
      "application/vnd.openxmlformats-officedocument.presentationml.presentation": [".pptx"],
      "application/vnd.ms-powerpoint": [".ppt"],
      "text/plain": [".txt", ".md"]
    }
  });

  const executeSpreadsheetChat = async (questionToSend, pageFilter = null) => {
    if (!questionToSend || chatLoading || isProcessing) return;
    setChatLoading(true);

    setMessages(prev => [
      ...prev,
      { role: "user", content: questionToSend },
      { role: "assistant", content: "", citations: [] }
    ]);

    await streamChat({
      chatId,
      question: questionToSend,
      page: pageFilter,
      workspaceType: "spreadsheet-analytics",
      onToken: (token) => {
        if (!isMountedRef.current) return;
        setMessages(prev => {
          const updated = [...prev];
          const lastIdx = updated.length - 1;
          if (lastIdx >= 0 && updated[lastIdx].role === "assistant") {
            updated[lastIdx] = {
              ...updated[lastIdx],
              content: updated[lastIdx].content + token
            };
          }
          return updated;
        });
      },
      onCitations: (citations) => {
        if (!isMountedRef.current) return;
        setMessages(prev => {
          const updated = [...prev];
          const lastIdx = updated.length - 1;
          if (lastIdx >= 0 && updated[lastIdx].role === "assistant") {
            updated[lastIdx] = {
              ...updated[lastIdx],
              citations,
              sources: citations.map(c => c.filename)
            };
          }
          return updated;
        });
      },
      onAnalysis: (data) => {
        if (!isMountedRef.current) return;
        if (data.target_metric) setTargetMetric(data.target_metric);
        if (data.baseline_total !== undefined) setBaselineTotal(data.baseline_total);
        if (data.correlations) setCorrelations(data.correlations);
        if (data.distribution) setDistribution(data.distribution);
        if (data.trend) setTrend(data.trend);
        if (data.trend_type) setTrendType(data.trend_type);
        if (data.trend_label) setTrendLabel(data.trend_label);
        if (data.variables && data.variables.length > 0) setVariables(data.variables);
        if (data.outliers) setOutliers(data.outliers);
        if (data.forecast) setForecast(data.forecast);
        if (data.outcome_metric !== undefined) setOutcomeMetric(data.outcome_metric);
        if (data.assumption_log) setAssumptionLog(data.assumption_log);
      },
      onError: (err) => {
        if (!isMountedRef.current) return;
        console.error("Spreadsheet analytics streaming error:", err);
        let readableError = typeof err === "string" ? err : (err?.message || "An unexpected error occurred during processing.");
        const lowerErr = readableError.toLowerCase();
        if (lowerErr.includes("failed to fetch") || lowerErr.includes("networkerror") || lowerErr.includes("load failed")) {
          readableError = "Connection error: Unable to reach the server. Please verify the backend is running.";
        }
        setMessages(prev => {
          const updated = [...prev];
          const lastIdx = updated.length - 1;
          if (lastIdx >= 0 && updated[lastIdx].role === "assistant") {
            const existing = updated[lastIdx].content || "";
            const newContent = existing.trim()
              ? `${existing.trim()}\n\n⚠️ Error: ${readableError}`
              : `Error: ${readableError}`;
            updated[lastIdx] = {
              ...updated[lastIdx],
              content: newContent,
              status: "error"
            };
          }
          return updated;
        });
      },
      onDone: () => {
        if (!isMountedRef.current) return;
        setMessages(prev => {
          const updated = [...prev];
          const lastIdx = updated.length - 1;
          if (lastIdx >= 0 && updated[lastIdx].role === "assistant") {
            const cur = updated[lastIdx];
            if (!cur.content || !cur.content.trim()) {
              updated[lastIdx] = {
                ...cur,
                content: "I could not generate an answer for this query. Please check your data or try rephrasing.",
                status: "error"
              };
            }
          }
          return updated;
        });
        setChatLoading(false);
      }
    });
  };

  const handleChatSubmit = async (e) => {
    if (e) e.preventDefault();
    if (!question.trim() || chatLoading || isProcessing) return;

    const questionToSend = question.trim();
    setQuestion("");
    const pageFilter = contextChip ? contextChip.page : null;
    setContextChip(null);

    await executeSpreadsheetChat(questionToSend, pageFilter);
  };

  const handlePromptClick = async (promptText) => {
    if (!promptText || chatLoading || isProcessing) return;
    setQuestion("");
    setContextChip(null);
    await executeSpreadsheetChat(promptText);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  };

  const handleDrop = (e) => {
    e.preventDefault();
    try {
      const data = JSON.parse(e.dataTransfer.getData("application/json"));
      if (data && data.page) setContextChip(data);
    } catch (err) {
      console.error(err);
    }
  };

  const handleScalingChange = (newPercent) => {
    setScalingPercent(newPercent);
    const timeStr = new Date().toTimeString().slice(0, 5);
    const sign = newPercent >= 0 ? "+" : "";
    const calc = (baselineTotal || outcomeMetric || 0.0) * (1 + newPercent / 100);
    setAssumptionLog(prev => [
      { 
        time: timeStr, 
        event: `Target scaled by ${sign}${newPercent}% -> $${calc.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}` 
      },
      ...prev.slice(0, 15)
    ]);
  };

  const handleVariableChange = (varName, newVal) => {
    setVariables(prev => prev.map(v => {
      if (v.name === varName) {
        return { ...v, value: newVal };
      }
      return v;
    }));
  };

  const formatCurrencyOrNumber = (num) => {
    if (num === null || num === undefined || isNaN(num)) return "$0.00";
    const absFormatted = Math.abs(num).toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
    return num < 0 ? `-$${absFormatted}` : `$${absFormatted}`;
  };

  const handleDeleteScenario = (idToDelete) => {
    setPinnedScenarios(prev => prev.filter(s => s.id !== idToDelete));
    showToast("🗑️ Removed scenario snapshot");
  };

  const handleOpenPinModal = () => {
    setPinScenarioName(`Scenario #${pinnedScenarios.length + 1}`);
    setPinModalOpen(true);
  };

  const handleSaveScenario = (e) => {
    if (e) e.preventDefault();
    const finalName = pinScenarioName.trim() || `Scenario #${pinnedScenarios.length + 1}`;
    setPinnedScenarios(prev => [
      ...prev,
      { id: Date.now(), name: finalName, outcome: scaledTotal, scalingPercent, targetMetric }
    ]);
    setPinModalOpen(false);
    showToast(`📌 Saved scenario snapshot: "${finalName}"`);
  };

  // Drivers for target metric from Pearson correlation matrix
  const activeDrivers = (correlations && targetMetric && correlations[targetMetric])
    ? correlations[targetMetric]
    : (correlations && Object.values(correlations)[0]) || [];

  return (
    <div className="h-full bg-[#141517] text-[#E3E3E3] flex overflow-hidden font-sans select-text">
      
      <SpreadsheetAnalyticsSideBar
        chats={chats}
        chatId={chatId}
        setChats={setChats}
        setChatId={setChatId}
        setMessages={setMessages}
        onNavigateHome={onNavigateHome}
        onDrop={onDrop}
        setError={setError}
        variables={variables}
        targetMetric={targetMetric}
        baselineTotal={baselineTotal}
        scalingPercent={scalingPercent}
        onScalingChange={handleScalingChange}
        scaledTotal={scaledTotal}
        outcomeMetric={scaledTotal}
        onVariableChange={handleVariableChange}
      />

      <div className="flex-1 flex overflow-hidden bg-[#0D0E10]">
        
        {/* Right slide-in Utility Toolstrip */}
        <div className="w-14 bg-[#141517] border-r border-[#2A2A2A] flex flex-col items-center py-4 gap-6 shrink-0 select-none">
          <button
            disabled={!chatId}
            onClick={() => chatId && setActivePanel(activePanel === "canvas" ? null : "canvas")}
            className={`p-2.5 rounded-xl transition-colors relative select-none ${
              !chatId 
                ? "opacity-25 cursor-not-allowed text-zinc-600" 
                : activePanel === "canvas" 
                  ? "bg-[#3ECF8E]/20 text-[#3ECF8E] cursor-pointer" 
                  : "text-zinc-400 hover:text-white cursor-pointer"
            }`}
            title={chatId ? "Simulation Canvas (Trend & Distribution)" : "Upload or select a spreadsheet to view canvas"}
          >
            📈
          </button>
          <button
            disabled={!chatId}
            onClick={() => chatId && setActivePanel(activePanel === "tornado" ? null : "tornado")}
            className={`p-2.5 rounded-xl transition-colors select-none ${
              !chatId 
                ? "opacity-25 cursor-not-allowed text-zinc-600" 
                : activePanel === "tornado" 
                  ? "bg-[#3ECF8E]/20 text-[#3ECF8E] cursor-pointer" 
                  : "text-zinc-400 hover:text-white cursor-pointer"
            }`}
            title={chatId ? "Key Drivers & Correlations" : "Upload or select a spreadsheet to view key drivers"}
          >
            ⚡
          </button>
          <button
            disabled={!chatId}
            onClick={() => chatId && setActivePanel(activePanel === "scenarios" ? null : "scenarios")}
            className={`p-2.5 rounded-xl transition-colors select-none ${
              !chatId 
                ? "opacity-25 cursor-not-allowed text-zinc-600" 
                : activePanel === "scenarios" 
                  ? "bg-[#3ECF8E]/20 text-[#3ECF8E] cursor-pointer" 
                  : "text-zinc-400 hover:text-white cursor-pointer"
            }`}
            title={chatId ? "Scenario Manager" : "Upload or select a spreadsheet to view scenarios"}
          >
            📑
          </button>
          <button
            disabled={!chatId}
            onClick={() => chatId && setActivePanel(activePanel === "assumptions" ? null : "assumptions")}
            className={`p-2.5 rounded-xl transition-colors select-none ${
              !chatId 
                ? "opacity-25 cursor-not-allowed text-zinc-600" 
                : activePanel === "assumptions" 
                  ? "bg-[#3ECF8E]/20 text-[#3ECF8E] cursor-pointer" 
                  : "text-zinc-400 hover:text-white cursor-pointer"
            }`}
            title={chatId ? "Assumption History & Formulas" : "Upload or select a spreadsheet to view assumption history"}
          >
            📜
          </button>
        </div>

        {chatId && (
          <div 
            className={`border-r border-[#2A2A2A] bg-[#1A1B1F] h-full min-h-0 flex flex-col overflow-hidden shrink-0 select-none text-left transition-all duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] ${
              activePanel ? "w-[360px] opacity-100 p-6" : "w-0 opacity-0 p-0 border-r-0 pointer-events-none"
            }`}
          >
          {activePanel && (
            <div className="w-[312px] h-full min-h-0 flex-grow flex flex-col gap-4 overflow-hidden text-xs font-mono">
              
              {/* Panel 1: Simulation Canvas */}
              {activePanel === "canvas" && (
                <div className="flex-grow flex flex-col gap-4 overflow-y-auto pr-1 pb-6 animate-fade-in" style={{ scrollbarWidth: 'thin' }}>
                  <div className="flex items-center justify-between border-b border-[#2A2A2A] pb-3 shrink-0">
                    <span className="font-bold text-[#3ECF8E] tracking-widest text-[9px] uppercase flex items-center gap-1">
                      <span>DATASET VISUALIZATION CANVAS</span>
                    </span>
                    <button onClick={() => setActivePanel(null)} className="text-zinc-400 hover:text-white cursor-pointer text-xs font-sans">✕</button>
                  </div>

                  <div className="space-y-3">
                    <div className="flex gap-2 select-none font-mono text-[9px] font-bold items-center">
                      {[
                        { id: "trend", label: "Trend Line" },
                        { id: "distribution", label: "Distribution Histogram" }
                      ].map((item) => (
                        <button 
                          key={item.id}
                          onClick={() => setCanvasMode(item.id)}
                          className={`px-2.5 py-1 rounded-lg border uppercase transition cursor-pointer text-[8px] ${
                            canvasMode === item.id 
                              ? "bg-[#3ECF8E] border-[#3ECF8E] text-black font-bold" 
                              : "bg-[#1A1B1F] border-[#2A2A2A] text-zinc-400 hover:text-white"
                          }`}
                        >
                          {item.label}
                        </button>
                      ))}
                    </div>

                    <div className="h-44 bg-[#0A0A0B] border border-[#2A2A2A] rounded-xl overflow-hidden shadow-inner relative">
                      <canvas ref={canvasRef} className="w-full h-full" />
                    </div>
                    {canvasMode === "distribution" && distribution?.clipped_above_count > 0 && (
                      <p className="text-[9px] text-amber-400/90 font-mono">
                        {distribution.clipped_above_count} value{distribution.clipped_above_count === 1 ? "" : "s"} above range hidden (IQR upper fence: {Number(distribution.upper_fence).toLocaleString(undefined, { maximumFractionDigits: 2 })})
                      </p>
                    )}

                    {/* IQR Outlier Anomalies Display (Clean & Refined) */}
                    {outliers.length > 0 && (() => {
                      const totalOutliers = totalOutliersCount > 0
                        ? totalOutliersCount
                        : Object.values(
                            outliers.reduce((acc, o) => {
                              const key = o.column || "_default";
                              acc[key] = Math.max(acc[key] || 0, o.total_outliers || 1);
                              return acc;
                            }, {})
                          ).reduce((sum, n) => sum + n, 0);
                      return (
                      <div className="space-y-2 pt-2 border-t border-[#2A2A2A]">
                        <h5 className="text-[9px] font-bold text-[#FF8C42] tracking-wider uppercase flex items-center justify-between">
                          <span>ROW OUTLIER ANOMALIES (Showing {outliers.length} of {totalOutliers})</span>
                          <span className="text-[8px] text-zinc-500 font-mono">IQR Method</span>
                        </h5>
                        <div className="space-y-1.5">
                          {outliers.map((out, idx) => {
                            const valFormatted = typeof out.value === 'number' 
                              ? out.value.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})
                              : out.value;

                            let upperLimit = out.upper_bound;
                            if (upperLimit === undefined && out.description) {
                              const match = out.description.match(/bounds \[.*?,\s*([-\d,.]+)/);
                              if (match) upperLimit = parseFloat(match[1].replace(/,/g, ''));
                            }

                            const exceedsBy = (upperLimit !== undefined && typeof out.value === 'number' && out.value > upperLimit)
                              ? (out.value - upperLimit)
                              : null;

                            return (
                              <div key={idx} className="p-2.5 bg-[#0D0E10] border border-[#2A2A2A] hover:border-red-500/30 rounded-xl text-left transition space-y-1">
                                <div className="flex justify-between items-center">
                                  <div className="flex items-center gap-1.5 min-w-0">
                                    <span className="w-1.5 h-1.5 rounded-full bg-red-400 shrink-0" />
                                    <span className="text-zinc-200 font-bold font-mono text-[10px] truncate">
                                      Row {out.row}{out.column ? ` • ${out.column}` : ""}
                                    </span>
                                  </div>
                                  <span className="text-red-400 font-mono font-bold text-[10px] bg-red-950/40 border border-red-500/20 px-2 py-0.5 rounded">
                                    {valFormatted}
                                  </span>
                                </div>
                                <div className="text-[9px] font-mono text-zinc-400 flex items-center justify-between pt-0.5">
                                  {upperLimit !== undefined ? (
                                    <span>Expected Upper Limit: <strong className="text-zinc-300 font-normal">{upperLimit.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}</strong></span>
                                  ) : (
                                    <span className="[overflow-wrap:anywhere]">"{out.description || 'Value deviates from IQR bounds'}"</span>
                                  )}
                                  {exceedsBy !== null && (
                                    <span className="text-red-400 font-bold font-sans text-[8px]">
                                      +{exceedsBy.toLocaleString(undefined, {maximumFractionDigits: 0})} over bound
                                    </span>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                      );
                    })()}
                  </div>
                </div>
              )}

              {/* Panel 2: Key Drivers & Correlations */}
              {activePanel === "tornado" && (
                <div className="flex-grow flex flex-col gap-4 overflow-y-auto pr-1 pb-6 animate-fade-in" style={{ scrollbarWidth: 'thin' }}>
                  <div className="flex items-center justify-between border-b border-[#2A2A2A] pb-3 shrink-0">
                    <span className="font-bold text-[#3ECF8E] tracking-widest text-[9px] uppercase flex items-center gap-1.5">
                      <span>⚡</span>
                      <span>KEY DRIVERS & CORRELATIONS</span>
                    </span>
                    <button onClick={() => setActivePanel(null)} className="text-zinc-400 hover:text-white cursor-pointer text-xs font-sans">✕</button>
                  </div>

                  <div className="space-y-3">
                    <p className="text-[9px] text-zinc-400 font-sans leading-relaxed">
                      Statistical Pearson correlation (<span className="font-mono text-zinc-300">r</span>) with <strong className="text-white">{targetMetric || "Target Metric"}</strong>. Identifies positive drivers (emerald) and inverse drivers (coral):
                    </p>
                    
                    {activeDrivers.length > 0 ? (() => {
                      const realDrivers = activeDrivers.filter(item => Math.abs(item.r) <= 0.98);
                      const derivedColumns = activeDrivers.filter(item => Math.abs(item.r) > 0.98);

                      const renderDriverCard = (item, idx, isDerived = false) => {
                        const isNone = Math.abs(item.r) < 0.05;
                        const dirLabel = isNone ? "NONE" : (item.r >= 0 ? "Positive" : "Inverse");
                        const badgeClass = isNone
                          ? "bg-zinc-800/80 text-zinc-400 border border-zinc-700"
                          : item.r >= 0
                          ? "bg-[#3ECF8E]/15 text-[#3ECF8E] border border-[#3ECF8E]/30"
                          : "bg-[#FF8C42]/15 text-[#FF8C42] border border-[#FF8C42]/30";
                        const valClass = isNone ? "text-zinc-400" : (item.r >= 0 ? "text-[#3ECF8E]" : "text-[#FF8C42]");
                        const barClass = isNone ? "bg-zinc-600" : (item.r >= 0 ? "bg-[#3ECF8E]" : "bg-[#FF8C42]");
                        const hasSpearman = item.spearman_r !== undefined && item.spearman_r !== null;
                        const hasOutlierSkew = hasSpearman && Math.abs(item.r - item.spearman_r) > 0.3;

                        return (
                          <div key={idx} className="space-y-1.5 bg-[#121315] p-2.5 rounded-xl border border-[#2A2A2A]">
                            <div className="flex justify-between items-center text-[10px] gap-1">
                              <div className="flex items-center gap-1.5 min-w-0 flex-wrap">
                                <span className="text-zinc-200 font-bold truncate max-w-[130px]" title={item.column}>
                                  {item.column}
                                </span>
                                {isDerived && (
                                  <span
                                    className="text-[8px] bg-blue-950/60 text-blue-400 border border-blue-500/30 px-1.5 py-0.2 rounded font-sans font-medium shrink-0"
                                    title="Statistical correlation |r| > 0.98 indicates this is likely a directly calculated or derived column."
                                  >
                                    Calculated Column
                                  </span>
                                )}
                                {hasOutlierSkew && (
                                  <span
                                    className="text-[8px] bg-amber-950/60 text-amber-400 border border-amber-500/30 px-1.5 py-0.2 rounded font-sans font-medium shrink-0"
                                    title="Pearson and Spearman differ by more than 0.30, indicating extreme-value skew."
                                  >
                                    Outlier Skew
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-1.5 font-mono shrink-0">
                                <span className={`text-[8px] font-bold uppercase px-1.5 py-0.5 rounded ${badgeClass}`}>
                                  {dirLabel}
                                </span>
                                <span className={`font-bold ${valClass}`}>
                                  {item.r > 0 ? `+${item.r.toFixed(2)}` : item.r.toFixed(2)}
                                </span>
                              </div>
                            </div>
                            {hasSpearman && (
                              <div className="flex justify-between items-center text-[9px] font-mono text-zinc-400">
                                <span>Pearson r: {item.r.toFixed(3)}</span>
                                <span>Spearman ρ: {item.spearman_r.toFixed(3)}</span>
                              </div>
                            )}
                            <div className="h-1.5 w-full bg-[#0D0E10] rounded overflow-hidden relative border border-[#2A2A2A]">
                              <div
                                style={{ width: `${Math.min(100, Math.max(6, Math.abs(item.r) * 100))}%` }}
                                className={`h-full rounded ${barClass}`}
                              />
                            </div>
                          </div>
                        );
                      };

                      return (
                        <div className="space-y-3 text-left font-sans">
                          {realDrivers.length > 0 && (
                            <div className="space-y-2">
                              {realDrivers.map((item, idx) => renderDriverCard(item, idx, false))}
                            </div>
                          )}
                          {derivedColumns.length > 0 && (
                            <div className="space-y-2 pt-2 border-t border-[#2A2A2A]">
                              <span className="text-[9px] font-bold text-blue-400 tracking-wider uppercase block">
                                DERIVED / CALCULATED COLUMNS
                              </span>
                              {derivedColumns.map((item, idx) => renderDriverCard(item, idx, true))}
                            </div>
                          )}
                        </div>
                      );
                    })() : (
                      <div className="p-4 bg-[#0D0E10] border border-[#2A2A2A] rounded-xl text-center text-zinc-500 font-sans text-[10px] leading-relaxed">
                        No multi-column correlations detected for {targetMetric || "this dataset"}. Upload a dataset with at least two continuous numeric columns with variance to view driver rankings.
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Panel 3: Scenario Manager (Primary Simulation & Parameter Hub) */}
              {activePanel === "scenarios" && (
                <div className="flex-grow flex flex-col gap-4 overflow-y-auto pr-1 animate-fade-in" style={{ scrollbarWidth: 'thin' }}>
                  <div className="flex items-center justify-between border-b border-[#2A2A2A] pb-3 shrink-0">
                    <span className="font-bold text-[#3ECF8E] tracking-widest text-[9px] uppercase flex items-center gap-1.5">
                      <span>📑</span>
                      <span>SCENARIO MANAGER</span>
                    </span>
                    <button onClick={() => setActivePanel(null)} className="text-zinc-400 hover:text-white cursor-pointer text-xs font-sans">✕</button>
                  </div>

                  {/* 1. Live Simulation Parameters */}
                  <div className="space-y-3 p-3 bg-[#0D0E10] border border-[#2A2A2A] rounded-xl text-left">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-bold text-[#3ECF8E] tracking-wider uppercase">
                        TARGET SCALING (±50%)
                      </span>
                      {scalingPercent !== 0 && (
                        <button
                          onClick={() => handleScalingChange(0)}
                          className="text-[9px] text-zinc-400 hover:text-white underline cursor-pointer"
                          title="Reset to 0% (1.0x baseline)"
                        >
                          Reset
                        </button>
                      )}
                    </div>

                    {/* Target Metric & Baseline Box */}
                    <div className="bg-[#141517] border border-[#2A2A2A] p-2.5 rounded-lg space-y-1.5 text-left">
                      <div className="flex justify-between items-center text-[10px]">
                        <span className="text-[#8A8A8A]">Target Metric</span>
                        <span className="text-white font-bold truncate max-w-[130px]" title={targetMetric || "Primary Column"}>
                          {targetMetric || "Primary Column"}
                        </span>
                      </div>
                      <div className="flex justify-between items-center text-[10px]">
                        <span className="text-[#8A8A8A]">Baseline Total</span>
                        <span className="text-zinc-300 font-mono">
                          {formatCurrencyOrNumber(effectiveBaseline)}
                        </span>
                      </div>
                      <div className="flex justify-between items-center text-[10px] pt-1.5 border-t border-[#2A2A2A]">
                        <span className="text-[#3ECF8E] font-bold">Scaled Total</span>
                        <span className="text-[#3ECF8E] font-mono font-bold text-[12px]">
                          {formatCurrencyOrNumber(scaledTotal)}
                        </span>
                      </div>
                    </div>

                    {/* Interactive Slider */}
                    <div className="space-y-1.5 text-left font-sans">
                      <div className="flex justify-between font-mono text-[10px]">
                        <span className="text-[#8A8A8A]">What-If Factor</span>
                        <span className={`font-bold ${scalingPercent > 0 ? "text-[#3ECF8E]" : scalingPercent < 0 ? "text-[#FF8C42]" : "text-white"}`}>
                          {scalingPercent > 0 ? `+${scalingPercent}%` : `${scalingPercent}%`} ({(1 + scalingPercent / 100).toFixed(2)}x)
                        </span>
                      </div>
                      <input 
                        type="range" 
                        min={-50} 
                        max={50} 
                        step={1} 
                        value={scalingPercent} 
                        onChange={(e) => handleScalingChange(parseFloat(e.target.value))}
                        className="w-full accent-[#3ECF8E] cursor-pointer"
                      />
                      <div className="flex justify-between text-[8px] text-[#6A6A6A] font-mono">
                        <span>-50% (0.5x)</span>
                        <span>0% (1.0x)</span>
                        <span>+50% (1.5x)</span>
                      </div>
                      <p className="text-[9px] text-zinc-400 font-sans leading-snug pt-0.5">
                        Note: Only the target metric scales; other columns stay unchanged.
                      </p>
                    </div>

                    {/* Variance readout */}
                    {scalingPercent !== 0 && (
                      <div className="text-[9px] font-mono p-2 rounded bg-[#141517] border border-[#2A2A2A] flex justify-between items-center text-left">
                        <span className="text-[#8A8A8A]">Net Shift:</span>
                        <span className={`font-bold ${netVariance >= 0 ? "text-[#3ECF8E]" : "text-[#FF8C42]"}`}>
                          {netVariance >= 0 ? "+" : ""}{formatCurrencyOrNumber(netVariance)}
                        </span>
                      </div>
                    )}
                  </div>

                  {/* 2. Column Profiles Summary */}
                  {variables && variables.length > 0 && (
                    <div className="p-3 bg-[#0D0E10] border border-[#2A2A2A] rounded-xl space-y-2 text-left">
                      <span className="text-[9px] font-bold text-[#8A8A8A] tracking-wider uppercase block">
                        COLUMN PROFILES ({variables.length})
                      </span>
                      <div className="space-y-1 max-h-28 overflow-y-auto pr-1" style={{ scrollbarWidth: 'thin' }}>
                        {variables.map((v, idx) => (
                          <div key={idx} className="flex justify-between items-center text-[9px] font-mono text-[#8A8A8A] bg-[#141517] px-2 py-1 rounded">
                            <span className="truncate max-w-[130px] text-zinc-300" title={v.name}>{v.name}</span>
                            <span className="text-zinc-400">
                              avg: {(v.value !== undefined ? Number(v.value) : Number(v.mean || 0)).toFixed(1)}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* 3. Pinned Scenarios Section */}
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between">
                      <h5 className="text-[9px] font-bold text-[#8A8A8A] tracking-wider uppercase flex items-center gap-1.5">
                        <span>SAVED SCENARIOS ({pinnedScenarios.length})</span>
                      </h5>
                      <button 
                        onClick={handleOpenPinModal}
                        className="text-[8px] bg-[#3ECF8E]/20 text-[#3ECF8E] hover:bg-[#3ECF8E]/30 border border-[#3ECF8E]/40 px-2 py-0.5 rounded font-bold uppercase cursor-pointer"
                      >
                        + Pin Snapshot
                      </button>
                    </div>

                    {pinModalOpen && (
                      <form onSubmit={handleSaveScenario} className="p-3 bg-[#0D0E10] border border-[#3ECF8E]/40 rounded-xl space-y-2.5 animate-fade-in shadow-lg">
                        <div className="flex justify-between items-center text-[10px] font-bold text-white">
                          <span className="text-[#3ECF8E]">Save Scenario Snapshot</span>
                          <span className="text-[#3ECF8E] font-mono">${Number(scaledTotal || 0).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}</span>
                        </div>
                        <input 
                          type="text"
                          autoFocus
                          value={pinScenarioName}
                          onChange={(e) => setPinScenarioName(e.target.value)}
                          placeholder="e.g. Q4 Optimistic Target"
                          className="w-full bg-[#1A1B1F] border border-[#2A2A2A] focus:border-[#3ECF8E]/60 rounded-lg p-2 text-xs text-white outline-none font-sans"
                        />
                        <div className="flex justify-end gap-2 pt-1">
                          <button 
                            type="button" 
                            onClick={() => setPinModalOpen(false)}
                            className="px-2.5 py-1 text-[9px] text-zinc-400 hover:text-white rounded border border-[#2A2A2A] cursor-pointer"
                          >
                            Cancel
                          </button>
                          <button 
                            type="submit" 
                            className="px-3 py-1 text-[9px] font-bold bg-[#3ECF8E] hover:bg-[#4EFE9E] text-black rounded cursor-pointer transition"
                          >
                            Save Snapshot
                          </button>
                        </div>
                      </form>
                    )}

                    {/* Pinned Scenario Cards Styled like Outlier Anomalies */}
                    <div className="space-y-1.5">
                      {pinnedScenarios.map(s => {
                        const isCurrentActive = s.scalingPercent === scalingPercent;

                        return (
                          <div 
                            key={s.id} 
                            className={`p-2.5 bg-[#0D0E10] border rounded-xl text-left transition space-y-1 ${
                              isCurrentActive 
                                ? 'border-[#3ECF8E]/50 shadow-sm' 
                                : 'border-[#2A2A2A] hover:border-[#3ECF8E]/30'
                            }`}
                          >
                            <div className="flex justify-between items-center">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                                  (s.scalingPercent || 0) >= 0 ? "bg-[#3ECF8E]" : "bg-[#FF8C42]"
                                }`} />
                                <span className="text-zinc-200 font-bold font-mono text-[10px] truncate" title={s.name}>
                                  {s.name}
                                </span>
                              </div>
                              <span className={`font-mono font-bold text-[10px] px-2 py-0.5 rounded border ${
                                (s.scalingPercent || 0) >= 0
                                  ? "text-[#3ECF8E] bg-[#3ECF8E]/10 border-[#3ECF8E]/30"
                                  : "text-[#FF8C42] bg-[#FF8C42]/10 border-[#FF8C42]/30"
                              }`}>
                                ${Number(s.outcome || 0).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}
                              </span>
                            </div>

                            <div className="text-[9px] font-mono text-zinc-400 flex items-center justify-between pt-0.5">
                              <span>
                                Scale: <strong className="text-zinc-300 font-normal">
                                  {s.scalingPercent !== undefined ? (s.scalingPercent >= 0 ? `+${s.scalingPercent}%` : `${s.scalingPercent}%`) : "0%"}
                                </strong> ({((1 + (s.scalingPercent || 0) / 100)).toFixed(2)}x)
                              </span>
                              {s.id !== 1 && (
                                <button
                                  onClick={() => handleDeleteScenario(s.id)}
                                  className="text-zinc-500 hover:text-red-400 cursor-pointer text-[10px]"
                                  title="Delete scenario snapshot"
                                >
                                  ✕
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    {/* Snapshot Variance Comparison */}
                    {pinnedScenarios.length >= 2 && (() => {
                      const s1 = pinnedScenarios[pinnedScenarios.length - 2];
                      const s2 = pinnedScenarios[pinnedScenarios.length - 1];
                      const diff = Math.abs(s2.outcome - s1.outcome);
                      return (
                        <div className="bg-[#0A0A0B] border border-[#2A2A2A] p-2.5 rounded-xl text-left text-zinc-400 mt-2 font-sans text-[9px] leading-relaxed">
                          <p className="text-[#3ECF8E] font-bold uppercase">Snapshot Variance:</p>
                          <p>Comparing: <strong className="text-white">{s1.name}</strong> vs <strong className="text-white">{s2.name}</strong></p>
                          <p>Total Variance: <strong className="text-[#3ECF8E] font-mono">${diff.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})}</strong></p>
                        </div>
                      );
                    })()}
                  </div>
                </div>
              )}

              {/* Panel 4: Assumption History & Formulas */}
              {activePanel === "assumptions" && (
                <div className="flex-grow flex flex-col gap-4 overflow-y-auto pr-1 animate-fade-in" style={{ scrollbarWidth: 'thin' }}>
                  <div className="flex items-center justify-between border-b border-[#2A2A2A] pb-3 shrink-0">
                    <span className="font-bold text-[#3ECF8E] tracking-widest text-[9px] uppercase flex items-center gap-1">
                      <span>ASSUMPTION LOG & FORMULAS</span>
                    </span>
                    <button onClick={() => setActivePanel(null)} className="text-zinc-400 hover:text-white cursor-pointer text-xs font-sans">✕</button>
                  </div>

                  <div className="space-y-4">
                    <div className="space-y-2">
                      <h5 className="text-[9px] font-bold text-[#8A8A8A] tracking-wider uppercase">MODIFICATION LOG</h5>
                      <div className="space-y-1.5 max-h-44 overflow-y-auto" style={{ scrollbarWidth: 'thin' }}>
                        {assumptionLog.map((log, idx) => (
                          <div key={idx} className="flex justify-between gap-2 text-[#8A8A8A] text-[9px] leading-relaxed">
                            <span className="text-[#3ECF8E] shrink-0">[{log.time}]</span>
                            <span className="truncate flex-1 text-left">{log.event}</span>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="space-y-2 pt-3 border-t border-[#2A2A2A]">
                      <h5 className="text-[9px] font-bold text-[#8A8A8A] tracking-wider uppercase">MATHEMATICAL TRANSPARENCY</h5>
                      <div className="bg-[#0D0E10] border border-[#2A2A2A] p-3 rounded-xl text-left text-zinc-400 space-y-2 font-mono">
                        <div>
                          <p className="text-[#3ECF8E] font-bold text-[9px]">1. Target Scaling Equation:</p>
                          <p className="text-[8px] bg-[#222327] p-1.5 rounded mt-0.5 text-white">Scaled Total = Baseline Total * (1 + Scaling Factor)</p>
                        </div>
                        <div>
                          <p className="text-[#3ECF8E] font-bold text-[9px]">2. Driver Correlation (Pearson r):</p>
                          <p className="text-[8px] bg-[#222327] p-1.5 rounded mt-0.5 text-white">r = Cov(Target, Feature) / (Std(Target) * Std(Feature))</p>
                        </div>
                        <div>
                          <p className="text-[#3ECF8E] font-bold text-[9px]">3. Outlier IQR Bounds:</p>
                          <p className="text-[8px] bg-[#222327] p-1.5 rounded mt-0.5 text-white">[Q1 - 1.5 * IQR, Q3 + 1.5 * IQR]</p>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
        )}

        <div className="flex-grow flex flex-col h-full overflow-hidden">
          <div className="h-16 border-b border-[#2A2A2A] px-6 flex items-center justify-between bg-[#1A1B1F] shrink-0 select-none">
            <span className="font-semibold text-[#3ECF8E] text-xs font-mono tracking-wider">
              📊 SPREADSHEET ANALYTICS WORKSPACE {currentChat ? `// ${currentChat.title}` : ""}
            </span>
            <button onClick={onNavigateHome} className="text-xs font-body font-medium text-zinc-500 hover:text-white transition-colors cursor-pointer select-none">Go Home</button>
          </div>

          <div className="flex-1 flex flex-col h-full overflow-hidden p-6 max-w-none w-full px-8 justify-center">
            {error && (
              <div className="mb-4 p-4 bg-red-950/20 border border-red-500/20 text-red-200 rounded-[20px] flex items-center justify-between backdrop-blur-xl animate-fade-in shadow-lg shrink-0">
                <div className="flex items-center gap-3 min-w-0">
                  <span className="text-lg select-none">⚠️</span>
                  <p className="text-xs font-medium [overflow-wrap:anywhere]">{error}</p>
                </div>
                <button onClick={() => setError(null)} className="text-red-400 hover:text-red-200 text-xs font-semibold cursor-pointer shrink-0 ml-3">Dismiss</button>
              </div>
            )}

            {!chatId && (
              <div className="flex-1 flex flex-col items-center justify-center">
                <UploadZone uploading={uploading} getInputProps={getInputProps} getRootProps={getRootProps} />
              </div>
            )}

            {chatId && (
              <>
                <div className="flex-1 overflow-y-auto mb-4" style={{ scrollbarWidth: 'thin' }}>
                  <MessageList
                    messages={messages}
                    chatLoading={chatLoading}
                    isProcessing={isProcessing}
                    isFailed={isFailed}
                    onSelectCitation={(cit) => setSelectedCitation(cit)}
                  />
                </div>

                <div className="flex flex-col gap-2 shrink-0">
                  <div className="flex flex-wrap items-center gap-1.5 select-none font-sans">
                    {[
                      { icon: "📈", text: "Identify numeric trends & outlier anomalies" },
                      { icon: "⚡", text: "Rank key drivers & correlations with primary metric" },
                      { icon: "📊", text: "Summarize distribution metrics & continuous columns" },
                      { icon: "🧮", text: "Calculate total sum and averages across categories" }
                    ].map((action, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => handlePromptClick(action.text)}
                        disabled={chatLoading || isProcessing}
                        className="text-[9px] bg-[#141517] hover:bg-[#3ECF8E]/15 text-zinc-400 hover:text-[#3ECF8E] border border-[#2A2A2A] hover:border-[#3ECF8E]/40 px-2.5 py-1 rounded-full transition cursor-pointer flex items-center gap-1.5 disabled:opacity-50 font-medium"
                      >
                        <span>{action.icon}</span>
                        <span>{action.text}</span>
                      </button>
                    ))}
                  </div>

                  <form 
                    onSubmit={handleChatSubmit}
                    onDragOver={handleDragOver}
                    onDrop={handleDrop}
                    className="bg-[#1A1B1F] border border-[#2A2A2A] rounded-xl p-2.5 flex items-center gap-3 focus-within:border-[#3ECF8E]/40 shadow-sm"
                  >
                    {contextChip && (
                      <div className="flex items-center gap-1.5 bg-[#3ECF8E]/10 border border-[#3ECF8E]/25 text-[#3ECF8E] font-mono text-[9px] font-bold px-3 py-1.5 rounded-full shrink-0 select-none">
                        <span>[Scope: p.{contextChip.page}]</span>
                        <button type="button" onClick={() => setContextChip(null)} className="hover:text-red-400 cursor-pointer ml-1">✕</button>
                      </div>
                    )}

                    <input
                      type="text"
                      value={question}
                      onChange={(e) => setQuestion(e.target.value)}
                      onDragOver={handleDragOver}
                      onDrop={handleDrop}
                      disabled={chatLoading || isProcessing}
                      placeholder="Ask any calculation, sum, average, or data question..."
                      className="flex-1 bg-transparent text-xs text-white placeholder-zinc-600 outline-none min-w-0 font-sans"
                    />

                    <button
                      type="submit"
                      disabled={!question.trim() || chatLoading || isProcessing}
                      className="bg-[#3ECF8E] hover:bg-[#4EFE9E] disabled:opacity-40 text-black px-5 py-2 rounded-full text-xs font-semibold cursor-pointer shrink-0 font-sans transition"
                    >
                      Calculate
                    </button>
                  </form>
                </div>
              </>
            )}

          </div>
        </div>
      </div>

      {/* Unified Slide-in Reference Drawer */}
      <CitationDrawer
        isOpen={Boolean(selectedCitation)}
        onClose={() => setSelectedCitation(null)}
        citation={selectedCitation}
        isLight={false}
        accentColor="#3ECF8E"
      />

      {/* Floating Toast Notification */}
      {toastMessage && (
        <div className="fixed bottom-24 right-8 bg-[#18191C] border border-[#3ECF8E]/40 text-white px-4 py-2.5 rounded-xl text-xs shadow-2xl animate-fade-in z-50 flex items-center gap-2 font-sans font-medium backdrop-blur-md">
          <span>{toastMessage}</span>
        </div>
      )}

    </div>
  );
}

export default SpreadsheetAnalyticsWorkspace;
