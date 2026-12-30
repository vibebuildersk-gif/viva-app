import { useState, useRef, useEffect } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { AntigravityMark } from './WelcomePanel'
import {
  askOnce,
  checkHealth,
  endVivaSession,
  evaluateVivaAnswer,
  fetchProviders,
  startVivaExam,
  transcribeSpeech,
} from '../utils/api'
import { convertBlobToWav } from '../utils/audioRecorder'
import './ChatPanel.css'

const INCLUDED_MODELS = [
  { id: 'gemini-4-hydrogen', name: 'Gemini 4 Hydrogen', tier: 'High', badge: 'New', hasInfo: true },
  { id: 'gemini-3-8-flash', name: 'Gemini 3.8 Flash', tier: 'Medium', badge: 'Leaving Soon', hasInfo: true, hasChevron: true },
  { id: 'claude-sonnet-4-6', name: 'Claude Sonnet 4.6 (Thinking)', badge: 'Notice', hasInfo: true },
  { id: 'claude-opus-4-6', name: 'Claude Opus 4.6 (Thinking)', badge: 'Notice', hasInfo: true },
  { id: 'gpt-oss-120b', name: 'GPT-OSS 120B (Medium)', badge: 'Notice', hasInfo: true },
]

const PAID_MODELS = [
  { id: 'gemini-4-carbon', name: 'Gemini 4 Carbon', badge: 'Paid Pro' },
  { id: 'gemini-4-argon', name: 'Gemini 4 Argon', badge: 'Paid Pro' },
  { id: 'gemini-4-neon', name: 'Gemini 4 Neon', badge: 'Paid Pro' },
]

const DIFFICULTIES = ['Easy', 'Medium', 'Hard']
const QUESTION_PRESETS = [
  { id: '10', label: '10', value: 10 },
  { id: '20', label: '20', value: 20 },
  { id: 'custom', label: 'Custom', value: null },
]
// Friendly non-technical mode names (hide Ollama, Qwen, Gemini, LLM, ChatGPT, DeepSeek from Viva UI)
const EXAMINER_MODES = {
  ollama: {
    name: 'Standard Mode',
    readyDesc: 'Runs offline on your computer',
    offDesc: 'Currently offline',
    shortLabel: 'Standard',
  },
  gemini: {
    name: 'Fast Mode',
    readyDesc: 'Quick response & evaluation',
    offDesc: 'Currently unavailable',
    shortLabel: 'Fast',
  },
}
const SPEECH_LANGUAGES = [
  { code: 'unknown', label: 'Auto-Detect' },
  { code: 'en-IN', label: 'English' },
  { code: 'hi-IN', label: 'Hindi' },
  { code: 'kn-IN', label: 'Kannada' },
]

function InfoCircleIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="16" x2="12" y2="12" />
      <line x1="12" y1="8" x2="12.01" y2="8" />
    </svg>
  )
}

function MicIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
      <line x1="12" y1="19" x2="12" y2="23" />
      <line x1="8" y1="23" x2="16" y2="23" />
    </svg>
  )
}

function CollapsibleSources({ sources }) {
  const [open, setOpen] = useState(false)
  if (!sources || sources.length === 0) return null

  return (
    <div className="msg-sources">
      <button
        type="button"
        className="msg-sources-toggle"
        onClick={() => setOpen((v) => !v)}
      >
        <svg
          width="11"
          height="11"
          viewBox="0 0 16 16"
          fill="none"
          className={`sources-chevron ${open ? 'open' : ''}`}
        >
          <path d="M6 4l4 4-4 4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span>{sources.length} project {sources.length === 1 ? 'source' : 'sources'} referenced</span>
      </button>

      {open && (
        <div className="msg-sources-pills">
          {sources.map((s, idx) => (
            <span
              key={idx}
              className="source-pill"
              title={`${s.file_path} · ${s.chunk_type}: ${s.name} (lines ${s.start_line}-${s.end_line})`}
            >
              {s.file_path}:{s.start_line}-{s.end_line}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

const CHAT_STORAGE_PREFIX = 'viva_chat_messages__'

const CASUAL_RE =
  /^\s*(hi+|hey+|hello+|yo+|hola|sup|good\s+(morning|afternoon|evening)|how\s+are\s+you|what'?s\s+up|thanks?|thank\s+you|ok+|okay|cool|nice|who\s+are\s+you|what\s+can\s+you\s+do|help)\s*[!?.]*\s*$/i

function loadProjectMessages(projectKey) {
  try {
    const saved = localStorage.getItem(`${CHAT_STORAGE_PREFIX}${projectKey}`)
    return saved ? JSON.parse(saved) : []
  } catch {
    return []
  }
}

export default function ChatPanel({
  width,
  onDragStart,
  projectKey = 'no_project',
  sessionInfo,
  indexingState,
  onSessionReport,
}) {
  const [backendStatus, setBackendStatus] = useState({ checked: false, online: false, llm: '' })

  const [mode, setMode] = useState('ask') // 'ask' | 'viva'
  const [inputValue, setInputValue] = useState('')
  const [inputFocused, setInputFocused] = useState(false)
  const [selectedModel, setSelectedModel] = useState(INCLUDED_MODELS[2])
  const [modelMenuOpen, setModelMenuOpen] = useState(false)
  const [statusNotice, setStatusNotice] = useState('')

  // Ask AI messages (isolated per project in localStorage)
  const [messages, setMessages] = useState(() => loadProjectMessages(projectKey))
  const [isGenerating, setIsGenerating] = useState(false)

  // Viva Mode Configuration & Modes
  const [providersInfo, setProvidersInfo] = useState({ providers: [], speech: null, default_provider: 'ollama' })
  const [probingProviders, setProbingProviders] = useState(false)
  const [selectedProvider, setSelectedProvider] = useState('gemini')
  const [difficulty, setDifficulty] = useState('Medium')
  const [questionMode, setQuestionMode] = useState('10') // '10' | '20' | 'custom'
  const [customCountInput, setCustomCountInput] = useState('15')
  const customInputRef = useRef(null)

  const parsedCustom = parseInt(customCountInput, 10)
  const numQuestions =
    questionMode === '10'
      ? 10
      : questionMode === '20'
      ? 20
      : Number.isFinite(parsedCustom)
      ? Math.max(1, Math.min(40, parsedCustom))
      : 0

  // Viva Exam Session State
  const [vivaExam, setVivaExam] = useState(null) // { session_id, questions, provider_used, model_used, fallback_from, fallback_reason }
  const [questionIndex, setQuestionIndex] = useState(0)
  const [vivaAnswer, setVivaAnswer] = useState('')
  const [vivaEvaluation, setVivaEvaluation] = useState(null)
  const [vivaHistory, setVivaHistory] = useState([])
  const [vivaStats, setVivaStats] = useState({ count: 0, totalScore: 0 })
  const [vivaLoading, setVivaLoading] = useState(false)
  const [endingViva, setEndingViva] = useState(false)
  const [vivaError, setVivaError] = useState('')

  // Voice Input State (Sarvam AI STT + Browser Web Speech fallback)
  const [speechLang, setSpeechLang] = useState('unknown')
  const [isRecording, setIsRecording] = useState(false)
  const [isTranscribing, setIsTranscribing] = useState(false)
  const [voiceStatus, setVoiceStatus] = useState('')
  const mediaRecorderRef = useRef(null)
  const audioChunksRef = useRef([])
  const browserRecRef = useRef(null)

  const textareaRef = useRef(null)
  const dropdownRef = useRef(null)
  const bodyEndRef = useRef(null)

  useEffect(() => {
    let active = true
    checkHealth()
      .then((data) => {
        if (!active) return
        const llmName = data?.ollama?.target_llm?.name || 'qwen3:8b'
        setBackendStatus({
          checked: true,
          online: data?.status === 'online',
          llm: llmName,
        })
      })
      .catch(() => {
        if (!active) return
        setBackendStatus({ checked: true, online: false, llm: '' })
      })
    return () => {
      active = false
    }
  }, [])

  // Load AI provider status when opening Viva Mode
  const loadProviders = async (probe = false) => {
    setProbingProviders(true)
    try {
      const info = await fetchProviders(probe)
      setProvidersInfo(info)
      const availableIds = (info.providers || [])
        .filter((p) => p.id === 'ollama' || p.id === 'gemini')
        .filter((p) => p.available)
        .map((p) => p.id)
      if (availableIds.length > 0 && !availableIds.includes(selectedProvider)) {
        setSelectedProvider(availableIds.includes('gemini') ? 'gemini' : availableIds[0])
      }
    } catch {
      // Backend offline
    } finally {
      setProbingProviders(false)
    }
  }

  useEffect(() => {
    if (mode === 'viva') {
      loadProviders(false)
    }
  }, [mode])

  // Switch chat history whenever the active project changes
  useEffect(() => {
    setMessages(loadProjectMessages(projectKey))
    setIsGenerating(false)
    setMode('ask')
  }, [projectKey])

  useEffect(() => {
    try {
      localStorage.setItem(`${CHAT_STORAGE_PREFIX}${projectKey}`, JSON.stringify(messages))
    } catch {
      // ignore storage quota errors
    }
  }, [messages, projectKey])

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      textareaRef.current.style.height = Math.min(textareaRef.current.scrollHeight, 150) + 'px'
    }
  }, [inputValue])

  useEffect(() => {
    bodyEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, vivaExam, questionIndex, vivaEvaluation])

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setModelMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  // Reset viva session when switching project
  useEffect(() => {
    setVivaExam(null)
    setQuestionIndex(0)
    setVivaAnswer('')
    setVivaEvaluation(null)
    setVivaHistory([])
    setVivaStats({ count: 0, totalScore: 0 })
    setVivaError('')
  }, [sessionInfo?.session_id])

  const showNotice = (msg) => {
    setStatusNotice(msg)
    setTimeout(() => setStatusNotice(''), 3200)
  }

  // ── Ask AI Mode Handler (Preserved unchanged) ──
  const handleSendAskAI = async () => {
    const trimmed = inputValue.trim()
    if (!trimmed || isGenerating) return

    const isCasual = CASUAL_RE.test(trimmed)
    if (!isCasual && !sessionInfo?.collection_name) {
      if (indexingState?.loading) {
        showNotice('Still indexing your project — please wait a few seconds.')
      } else {
        showNotice('Open a project folder first so AI can read your code.')
      }
      return
    }

    const userMsg = { id: Date.now(), role: 'user', text: trimmed }
    const botId = Date.now() + 1
    const botMsg = { id: botId, role: 'assistant', text: '', sources: [], loading: true }

    setMessages((prev) => [...prev, userMsg, botMsg])
    setInputValue('')
    setIsGenerating(true)

    try {
      const data = await askOnce({
        question: trimmed,
        collectionName: sessionInfo?.collection_name || null,
        sessionId: sessionInfo?.session_id || null,
      })

      const normalizedSources = (data.sources || []).map((s) => {
        const [startLine, endLine] = String(s.lines || '1-1').split('-')
        return {
          ...s,
          start_line: startLine,
          end_line: endLine,
        }
      })

      setMessages((prev) =>
        prev.map((m) =>
          m.id === botId
            ? { ...m, text: data.answer || '', sources: normalizedSources, loading: false }
            : m
        )
      )
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === botId ? { ...m, text: `Error: ${err.message}`, loading: false } : m
        )
      )
    } finally {
      setIsGenerating(false)
    }
  }

  const handleKeyDownAskAI = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSendAskAI()
    }
  }

  // ── Viva Mode Handlers ──
  const handleStartViva = async () => {
    if (!sessionInfo?.collection_name) {
      setVivaError('Open or clone a project folder first before starting Viva Mode.')
      return
    }
    if (questionMode === 'custom' && (!Number.isFinite(parsedCustom) || parsedCustom < 1 || parsedCustom > 40)) {
      setVivaError('Please enter a valid number of questions between 1 and 40.')
      return
    }
    setVivaLoading(true)
    setVivaError('')
    setVivaEvaluation(null)
    setVivaHistory([])
    setVivaAnswer('')
    setVivaStats({ count: 0, totalScore: 0 })
    setQuestionIndex(0)

    try {
      const exam = await startVivaExam({
        sessionId: sessionInfo.session_id,
        collectionName: sessionInfo.collection_name,
        projectPath: sessionInfo.project_path,
        difficulty,
        numQuestions,
        provider: selectedProvider,
      })
      setVivaExam(exam)
      if (exam.fallback_from) {
        const switchedLabel = EXAMINER_MODES[exam.provider_used]?.name || 'Backup Mode'
        showNotice(`Primary mode was busy; switched to ${switchedLabel}.`)
      }
    } catch (err) {
      setVivaError(err.message)
    } finally {
      setVivaLoading(false)
    }
  }

  const currentVivaQuestion = vivaExam?.questions?.[questionIndex] || null

  const handleSubmitVivaAnswer = async () => {
    const trimmed = vivaAnswer.trim()
    if (!trimmed || !currentVivaQuestion || vivaLoading) return
    setVivaLoading(true)
    setVivaError('')
    try {
      const res = await evaluateVivaAnswer({
        questionId: currentVivaQuestion.question_id,
        sessionId: vivaExam.session_id,
        studentAnswer: trimmed,
        question: currentVivaQuestion.question,
        filePath: (currentVivaQuestion.reference_files || []).join(', '),
        symbolName: currentVivaQuestion.topic || '',
        provider: vivaExam.provider_used || selectedProvider,
      })
      const evaluated = { ...res, student_answer: trimmed }
      setVivaEvaluation(evaluated)
      setVivaHistory((prev) => [
        ...prev,
        {
          question_id: currentVivaQuestion.question_id,
          question: currentVivaQuestion.question,
          category: currentVivaQuestion.category,
          topic: currentVivaQuestion.topic,
          difficulty: vivaExam.difficulty,
          student_answer: trimmed,
          score: res.score ?? 0,
          verdict: res.verdict ?? '',
          criteria: res.criteria ?? {},
          feedback: res.feedback ?? '',
          ideal_answer: res.ideal_answer ?? '',
        },
      ])
      setVivaStats((prev) => ({
        count: prev.count + 1,
        totalScore: prev.totalScore + (res.score || 0),
      }))
    } catch (err) {
      setVivaError(err.message)
    } finally {
      setVivaLoading(false)
    }
  }

  const handleNextVivaQuestion = () => {
    if (!vivaExam) return
    if (questionIndex + 1 < vivaExam.questions.length) {
      setQuestionIndex((i) => i + 1)
      setVivaEvaluation(null)
      setVivaAnswer('')
      setVoiceStatus('')
      setVivaError('')
    } else {
      handleEndViva()
    }
  }

  const buildFallbackReport = (sid) => {
    const qa = vivaHistory
    const total = vivaExam?.questions?.length || qa.length
    const answered = qa.length
    const avg = answered > 0 ? Number((qa.reduce((s, item) => s + (item.score || 0), 0) / answered).toFixed(2)) : 0
    const correct = qa.filter((item) => (item.score ?? 0) >= 7 || item.verdict === 'Correct').length
    const strong = [...new Set(qa.filter((i) => (i.score ?? 0) >= 7).map((i) => `${i.topic} (${i.category})`))]
    const weak = [...new Set(qa.filter((i) => (i.score ?? 0) < 7).map((i) => `${i.topic} (${i.category})`))]
    const suggestions = weak.length > 0
      ? [
          `Spend extra time reviewing: ${weak.slice(0, 3).join(', ')}.`,
          'Practice explaining how each project feature works step by step in simple words.',
        ]
      : [
          'Good job! Keep practicing how the frontend, backend, and storage work together.',
        ]
    return {
      session_id: sid || 'viva-summary',
      project_path: sessionInfo?.project_path || 'Current Project',
      qa_history: qa,
      average_score: avg,
      report: {
        total_questions: total,
        answered_questions: answered,
        correct_answers: correct,
        average_score: avg,
        difficulty: vivaExam?.difficulty || difficulty,
        strong_topics: strong,
        weak_topics: weak,
        suggestions,
        recommendation:
          avg >= 7
            ? 'You understand your project well and explained most features clearly.'
            : 'You know the basics of your project. Practicing the weak areas below will boost your score.',
      },
    }
  }

  const handleEndViva = async () => {
    const sid = vivaExam?.session_id || sessionInfo?.session_id
    if (!sid || endingViva) return
    setVivaLoading(true)
    setEndingViva(true)
    setVivaError('')
    try {
      const ended = await endVivaSession(sid)
      setVivaExam(null)
      setVivaEvaluation(null)
      setVivaAnswer('')
      if (onSessionReport) onSessionReport(ended)
    } catch (err) {
      // Fallback: still generate the summary report from evaluated Q&A history if backend session expired
      if (vivaHistory.length > 0 && onSessionReport) {
        const localEnded = buildFallbackReport(sid)
        setVivaExam(null)
        setVivaEvaluation(null)
        setVivaAnswer('')
        onSessionReport(localEnded)
      } else {
        setVivaError(err.message)
      }
    } finally {
      setVivaLoading(false)
      setEndingViva(false)
    }
  }

  // ── Voice Input (Sarvam AI STT primary + Browser Web Speech fallback) ──
  const startBrowserSpeechFallback = () => {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!SpeechRec) {
      setVoiceStatus('Voice recognition unavailable in this browser.')
      return
    }
    const rec = new SpeechRec()
    rec.lang = speechLang === 'unknown' ? 'en-IN' : speechLang
    rec.interimResults = false
    rec.continuous = true

    rec.onresult = (event) => {
      let transcript = ''
      for (let i = event.resultIndex; i < event.results.length; i++) {
        transcript += event.results[i][0].transcript + ' '
      }
      const clean = transcript.trim()
      if (clean) {
        setVivaAnswer((prev) => (prev ? `${prev} ${clean}` : clean))
      }
    }
    rec.onerror = (ev) => {
      setVoiceStatus(`Speech error: ${ev.error}`)
      setIsRecording(false)
    }
    rec.onend = () => {
      setIsRecording(false)
    }
    browserRecRef.current = rec
    rec.start()
    setIsRecording(true)
    setVoiceStatus('Listening (Browser Speech)… click mic to stop')
  }

  const handleToggleMic = async () => {
    if (isTranscribing) return

    // Stop recording if already active
    if (isRecording) {
      if (browserRecRef.current) {
        browserRecRef.current.stop()
        browserRecRef.current = null
        setIsRecording(false)
        setVoiceStatus('Transcription ready — edit before submitting.')
        return
      }
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
        mediaRecorderRef.current.stop()
      }
      return
    }

    setVoiceStatus('')
    const useSarvam = providersInfo?.speech?.available !== false

    if (useSarvam && navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined') {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
        const mimeType = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : ''
        const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream)
        audioChunksRef.current = []

        recorder.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) {
            audioChunksRef.current.push(e.data)
          }
        }

        recorder.onstop = async () => {
          stream.getTracks().forEach((t) => t.stop())
          setIsRecording(false)
          const blob = new Blob(audioChunksRef.current, { type: recorder.mimeType || 'audio/webm' })
          if (blob.size < 200) {
            setVoiceStatus('Recording too short — try speaking clearly.')
            return
          }
          setIsTranscribing(true)
          setVoiceStatus('Converting audio & transcribing with Sarvam AI…')
          try {
            const wavBlob = await convertBlobToWav(blob)
            const res = await transcribeSpeech({ audioBlob: wavBlob, language: speechLang })
            if (res.transcript) {
              setVivaAnswer((prev) => (prev ? `${prev} ${res.transcript}` : res.transcript))
              setVoiceStatus(`Transcribed (${res.language_code}) — edit if needed, then click Submit.`)
            } else {
              setVoiceStatus('No speech detected. Try speaking closer to the microphone.')
            }
          } catch (err) {
            setVoiceStatus(`Sarvam STT error: ${err.message}`)
          } finally {
            setIsTranscribing(false)
          }
        }

        mediaRecorderRef.current = recorder
        recorder.start()
        setIsRecording(true)
        setVoiceStatus('Recording… click mic to stop and transcribe.')
      } catch (err) {
        if (err?.name === 'NotAllowedError' || err?.name === 'PermissionDeniedError') {
          setVoiceStatus('Microphone permission denied. Allow mic access in browser settings.')
        } else {
          startBrowserSpeechFallback()
        }
      }
    } else {
      startBrowserSpeechFallback()
    }
  }

  const displayModelLabel = selectedModel.tier
    ? `${selectedModel.name} (${selectedModel.tier})`
    : selectedModel.name

  const avgScore =
    vivaStats.count > 0 ? (vivaStats.totalScore / vivaStats.count).toFixed(1) : '0.0'

  return (
    <div className="chat-panel" style={{ width }}>
      <div className="chat-resize-handle" onMouseDown={onDragStart} title="Drag to resize" />

      {/* Toolbar */}
      <div className="chat-toolbar">
        <div className="chat-toolbar-title-wrap">
          <span className="chat-toolbar-label">Antigravity</span>
          {backendStatus.checked && (
            <span
              className={`backend-dot ${backendStatus.online ? 'online' : 'offline'}`}
              title={
                backendStatus.online
                  ? 'Backend connected'
                  : 'Backend offline (run uvicorn on port 8000)'
              }
            />
          )}
        </div>
        <div className="chat-toolbar-actions">
          <button className="chat-tool-icon" title="More options">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
              <circle cx="12" cy="5" r="1.6"/>
              <circle cx="12" cy="12" r="1.6"/>
              <circle cx="12" cy="19" r="1.6"/>
            </svg>
          </button>
          <button
            className="chat-tool-icon plus-icon"
            title="New conversation"
            onClick={() => {
              if (mode === 'ask') {
                setMessages([])
                localStorage.removeItem(`${CHAT_STORAGE_PREFIX}${projectKey}`)
              } else {
                setVivaExam(null)
                setVivaEvaluation(null)
                setVivaAnswer('')
              }
            }}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
              <line x1="12" y1="5" x2="12" y2="19"/>
              <line x1="5" y1="12" x2="19" y2="12"/>
            </svg>
          </button>
        </div>
      </div>

      {/* Mode & Indexing Status Strip */}
      <div className="chat-status-strip">
        {indexingState.loading ? (
          <span className="index-badge loading">Indexing project with Tree-sitter…</span>
        ) : indexingState.error ? (
          <span className="index-badge error">{indexingState.error}</span>
        ) : (
          <div className="session-controls-row">
            <div className="mode-tabs">
              <button
                type="button"
                className={`mode-tab ${mode === 'ask' ? 'active' : ''}`}
                onClick={() => setMode('ask')}
              >
                Ask AI
              </button>
              <button
                type="button"
                className={`mode-tab ${mode === 'viva' ? 'active' : ''}`}
                onClick={() => setMode('viva')}
              >
                Viva Mode
              </button>
            </div>
            {sessionInfo && (
              <span className="index-meta">
                {sessionInfo.index_summary?.total_files ?? 0}f · {sessionInfo.index_summary?.chunks_indexed ?? 0}c
              </span>
            )}
          </div>
        )}
      </div>

      {/* ── Main Panel Body ── */}
      {mode === 'viva' ? (
        <div className="chat-body chat-body-scroll">
          {!sessionInfo ? (
            <div className="viva-empty-state">
              <AntigravityMark size={56} className="chat-bg-logo" />
              <p className="viva-empty-title">No Project Indexed</p>
              <p className="viva-empty-sub">
                Open or clone a project folder first so Viva Mode can analyze your features, tech stack, and architecture.
              </p>
            </div>
          ) : !vivaExam ? (
            /* ── Viva Configuration Screen ── */
            <div className="viva-config-screen">
              <div className="viva-config-header">
                <h3 className="viva-config-title">Configure Project Viva</h3>
                <p className="viva-config-sub">
                  Questions focus on your project&apos;s features, workflows, design choices, and architecture.
                </p>
              </div>

              {/* Viva Session Mode (no ChatGPT / DeepSeek / technical model names) */}
              <div className="config-group">
                <div className="config-label-row">
                  <label className="config-label">Mode</label>
                  <button
                    type="button"
                    className="probe-btn"
                    onClick={() => loadProviders(true)}
                    disabled={probingProviders}
                  >
                    {probingProviders ? 'Checking…' : 'Check Status'}
                  </button>
                </div>

                <div className="provider-list">
                  {(providersInfo.providers || [])
                    .filter((p) => p.id === 'ollama' || p.id === 'gemini')
                    .map((p) => {
                      const isSelected = selectedProvider === p.id
                      const meta = EXAMINER_MODES[p.id] || {
                        name: 'Standard Mode',
                        readyDesc: 'Ready for viva',
                        offDesc: 'Currently unavailable',
                      }
                      const badgeText = p.available
                        ? 'Ready'
                        : p.status === 'rate_limited'
                        ? 'Busy'
                        : 'Offline'
                      return (
                        <button
                          key={p.id}
                          type="button"
                          className={`provider-card ${isSelected ? 'selected' : ''} ${!p.available ? 'unavailable' : ''}`}
                          onClick={() => setSelectedProvider(p.id)}
                        >
                          <div className="provider-card-top">
                            <span className="provider-name">{meta.name}</span>
                            <span className={`provider-badge ${p.status}`}>
                              {badgeText}
                            </span>
                          </div>
                          <span className="provider-reason">
                            {p.available ? meta.readyDesc : meta.offDesc}
                          </span>
                        </button>
                      )
                    })}
                </div>
              </div>

              {/* Difficulty Selector (Sky blue when selected) */}
              <div className="config-group">
                <label className="config-label">Difficulty</label>
                <div className="pill-group">
                  {DIFFICULTIES.map((d) => (
                    <button
                      key={d}
                      type="button"
                      className={`config-pill ${difficulty === d ? 'active' : ''}`}
                      onClick={() => setDifficulty(d)}
                    >
                      {d}
                    </button>
                  ))}
                </div>
              </div>

              {/* Number of Questions (10, 20, Custom) */}
              <div className="config-group">
                <label className="config-label">Number of Questions</label>
                <div className="pill-group">
                  {QUESTION_PRESETS.map((preset) => {
                    const active = questionMode === preset.id
                    return (
                      <button
                        key={preset.id}
                        type="button"
                        className={`config-pill ${active ? 'active' : ''}`}
                        onClick={() => {
                          setQuestionMode(preset.id)
                          if (preset.id === 'custom') {
                            setTimeout(() => customInputRef.current?.focus(), 0)
                          }
                        }}
                      >
                        {preset.label}
                      </button>
                    )
                  })}
                </div>

                {questionMode === 'custom' && (
                  <div className="custom-count-row">
                    <input
                      ref={customInputRef}
                      type="number"
                      min={1}
                      max={40}
                      className="custom-count-input"
                      placeholder="Enter number (e.g. 15)"
                      value={customCountInput}
                      onChange={(e) => setCustomCountInput(e.target.value)}
                    />
                    <span className="custom-count-hint">
                      {numQuestions > 0 ? `${numQuestions} questions` : '1–40'}
                    </span>
                  </div>
                )}
              </div>

              <div className="viva-dist-hint">
                Distribution: 50% Features · 30% Implementation · 10% Tech · 10% Architecture
              </div>

              {vivaError && <div className="viva-error-banner">{vivaError}</div>}

              <button
                type="button"
                className="start-viva-btn"
                onClick={handleStartViva}
                disabled={vivaLoading}
              >
                {vivaLoading
                  ? `Generating ${numQuestions || ''} project questions…`
                  : 'Start Viva'}
              </button>
            </div>
          ) : (
            /* ── Active Viva Session Interface ── */
            <div className="viva-container">
              <div className="viva-score-bar">
                <div className="viva-progress-info">
                  <span className="viva-q-counter">
                    Q {questionIndex + 1} / {vivaExam.questions.length}
                  </span>
                  <span className="viva-live-score">
                    Score: <strong>{avgScore}/10</strong>
                  </span>
                </div>
                <button
                  type="button"
                  className="viva-end-btn"
                  onClick={handleEndViva}
                  disabled={vivaLoading || endingViva}
                >
                  {endingViva ? 'Generating…' : 'End Viva'}
                </button>
              </div>

              <div className="viva-meta-strip">
                <span className="viva-tag">{vivaExam.difficulty}</span>
                {currentVivaQuestion?.category && (
                  <span className="viva-tag cat">{currentVivaQuestion.category}</span>
                )}
                <span className="viva-provider-tag">
                  {EXAMINER_MODES[vivaExam.provider_used]?.shortLabel || 'Standard'}
                </span>
              </div>

              {currentVivaQuestion && (
                <div className="viva-question-card">
                  <div className="viva-q-badge">
                    {currentVivaQuestion.topic}
                    {currentVivaQuestion.reference_files?.length > 0 && (
                      <span className="viva-q-refs">
                        {' · '}
                        {currentVivaQuestion.reference_files.slice(0, 2).join(', ')}
                      </span>
                    )}
                  </div>
                  <p className="viva-q-text">{currentVivaQuestion.question}</p>
                </div>
              )}

              {/* Answer Input + Voice Recording */}
              <div className="viva-answer-box">
                <textarea
                  className="viva-answer-textarea"
                  placeholder="Type your answer or click the microphone to speak (English / Hindi / Kannada)…"
                  value={vivaAnswer}
                  onChange={(e) => setVivaAnswer(e.target.value)}
                  rows={4}
                  disabled={vivaLoading || isTranscribing}
                />

                <div className="viva-voice-bar">
                  <select
                    className="speech-lang-select"
                    value={speechLang}
                    onChange={(e) => setSpeechLang(e.target.value)}
                    disabled={isRecording || isTranscribing}
                    title="Speech recognition language (Sarvam AI)"
                  >
                    {SPEECH_LANGUAGES.map((l) => (
                      <option key={l.code} value={l.code}>
                        {l.label}
                      </option>
                    ))}
                  </select>

                  <button
                    type="button"
                    className={`mic-btn ${isRecording ? 'recording' : ''}`}
                    onClick={handleToggleMic}
                    disabled={isTranscribing || vivaLoading}
                    title={isRecording ? 'Stop recording' : 'Record answer with microphone'}
                  >
                    <MicIcon />
                    <span>{isRecording ? 'Stop' : isTranscribing ? 'Transcribing…' : 'Speak'}</span>
                  </button>

                  <button
                    type="button"
                    className="viva-submit-btn"
                    onClick={handleSubmitVivaAnswer}
                    disabled={!vivaAnswer.trim() || vivaLoading || isRecording || isTranscribing}
                  >
                    {vivaLoading ? 'Grading…' : 'Submit Answer'}
                  </button>
                </div>

                {voiceStatus && <div className="voice-status-text">{voiceStatus}</div>}
              </div>

              {vivaError && <div className="viva-error-banner">{vivaError}</div>}

              {vivaEvaluation && (
                <div className="viva-eval-card">
                  <div className="viva-eval-head">
                    <span className="viva-eval-score">{vivaEvaluation.score}/10</span>
                    <span className={`viva-eval-verdict ${vivaEvaluation.score >= 7 ? 'good' : vivaEvaluation.score >= 4 ? 'mid' : 'low'}`}>
                      {vivaEvaluation.verdict}
                    </span>
                  </div>

                  {vivaEvaluation.criteria && (
                    <div className="viva-criteria-grid">
                      <div className="crit-chip">Correctness: <strong>{vivaEvaluation.criteria.correctness}</strong></div>
                      <div className="crit-chip">Understanding: <strong>{vivaEvaluation.criteria.understanding}</strong></div>
                      <div className="crit-chip">Relevance: <strong>{vivaEvaluation.criteria.relevance}</strong></div>
                      <div className="crit-chip">Completeness: <strong>{vivaEvaluation.criteria.completeness}</strong></div>
                    </div>
                  )}

                  <p className="viva-eval-feedback">{vivaEvaluation.feedback}</p>
                  {vivaEvaluation.ideal_answer && (
                    <p className="viva-eval-ideal">
                      <strong>Key Points:</strong> {vivaEvaluation.ideal_answer}
                    </p>
                  )}

                  <button
                    type="button"
                    className="viva-next-btn"
                    onClick={handleNextVivaQuestion}
                    disabled={vivaLoading || endingViva}
                  >
                    {endingViva
                      ? 'Generating Report…'
                      : questionIndex + 1 < vivaExam.questions.length
                      ? 'Next Question →'
                      : 'Finish & View Report →'}
                  </button>
                </div>
              )}
              <div ref={bodyEndRef} />
            </div>
          )}
        </div>
      ) : (
        /* ── Ask AI Body (Preserved completely) ── */
        <div className={`chat-body ${messages.length > 0 ? 'chat-body-scroll' : ''}`}>
          {messages.length === 0 ? (
            <div className="chat-welcome-logged">
              <AntigravityMark size={92} className="chat-bg-logo" />
              <div className="chat-welcome-text">
                <p className="chat-welcome-line1">Welcome back, swayam.</p>
                <p className="chat-welcome-line2">Where should we pick up?</p>
              </div>
            </div>
          ) : (
            <div className="chat-messages">
              {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={msg.role === 'user' ? 'chat-msg-user' : 'chat-msg-assistant'}
                >
                  {msg.role === 'user' ? (
                    msg.text
                  ) : (
                    <>
                      <div className="md-body">
                        {msg.loading ? (
                          <span className="thinking-indicator">
                            <span className="thinking-spinner" />
                            <span>Thinking…</span>
                          </span>
                        ) : (
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.text}</ReactMarkdown>
                        )}
                      </div>
                      {!msg.loading && <CollapsibleSources sources={msg.sources} />}
                    </>
                  )}
                </div>
              ))}
              <div ref={bodyEndRef} />
            </div>
          )}
        </div>
      )}

      {/* Ask AI Bottom Input Box — Image 1 exact style (shown in Ask AI mode) */}
      {mode === 'ask' && (
        <div className="chat-input-area">
          {statusNotice && <div className="model-toast">{statusNotice}</div>}

          <div className={`chat-input-box ${inputFocused ? 'focused' : ''}`} ref={dropdownRef}>
            {modelMenuOpen && (
              <div className="model-popup">
                <div className="model-popup-header">Model</div>

                <div className="model-popup-list">
                  {INCLUDED_MODELS.map((model) => {
                    const isSelected = model.id === selectedModel.id
                    return (
                      <button
                        key={model.id}
                        type="button"
                        className={`model-popup-row ${isSelected ? 'selected' : ''}`}
                        onClick={() => {
                          setSelectedModel(model)
                          setModelMenuOpen(false)
                        }}
                      >
                        <div className="model-row-left">
                          <span className="model-row-name">{model.name}</span>
                          {model.tier && <span className="model-row-tier">{model.tier}</span>}
                          {model.badge && (
                            <span className="model-row-pill">
                              <span>{model.badge}</span>
                              {model.hasInfo && <InfoCircleIcon />}
                            </span>
                          )}
                        </div>
                        <div className="model-row-right">
                          {isSelected ? (
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                              <polyline points="20 6 9 17 4 12" />
                            </svg>
                          ) : model.hasChevron ? (
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#808080" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                              <path d="m9 18 6-6-6-6" />
                            </svg>
                          ) : null}
                        </div>
                      </button>
                    )
                  })}
                </div>

                <div className="model-popup-divider" />

                <div className="model-paid-caption">
                  Available on paid Google AI Pro and Ultra plans. Not included with your current plan.
                </div>

                <div className="model-popup-list">
                  {PAID_MODELS.map((model) => (
                    <div
                      key={model.id}
                      className="model-popup-row disabled"
                      onClick={() => showNotice(`${model.name} requires Google AI Pro / Ultra.`)}
                    >
                      <div className="model-row-left">
                        <span className="model-row-name muted">{model.name}</span>
                        <span className="model-row-pill muted">
                          <span>{model.badge}</span>
                        </span>
                      </div>
                    </div>
                  ))}
                </div>

                <button
                  type="button"
                  className="model-upgrade-btn"
                  onClick={() => {
                    setModelMenuOpen(false)
                    showNotice('Google AI Pro & Ultra plans coming soon.')
                  }}
                >
                  <span>Upgrade for access</span>
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                    <polyline points="15 3 21 3 21 9" />
                    <line x1="10" y1="14" x2="21" y2="3" />
                  </svg>
                </button>

                <div className="model-popup-divider" />

                <button
                  type="button"
                  className="model-usage-btn"
                  onClick={() => {
                    setModelMenuOpen(false)
                    showNotice('Project assistant connected and active.')
                  }}
                >
                  <div className="model-usage-left">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M12 14l4-4" />
                      <path d="M3.34 19a10 10 0 1 1 17.32 0" />
                    </svg>
                    <span>View Usage</span>
                  </div>
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#808080" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="m9 18 6-6-6-6" />
                  </svg>
                </button>
              </div>
            )}

            <textarea
              ref={textareaRef}
              className="chat-textarea"
              placeholder="Ask anything, @ to mention, / for actions"
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              onFocus={() => setInputFocused(true)}
              onBlur={() => setInputFocused(false)}
              onKeyDown={handleKeyDownAskAI}
              rows={1}
            />

            <div className="chat-input-footer">
              <div className="input-footer-left">
                <button className="input-plus-btn" title="Add context" type="button">
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round">
                    <line x1="12" y1="5" x2="12" y2="19"/>
                    <line x1="5" y1="12" x2="19" y2="12"/>
                  </svg>
                </button>

                <button
                  className="model-picker-btn"
                  onClick={() => setModelMenuOpen((v) => !v)}
                  type="button"
                >
                  <span className="model-picker-text">{displayModelLabel}</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
                    <path d="m6 9 6 6 6-6"/>
                  </svg>
                </button>
              </div>

              <button
                className={`circle-send-btn ${inputValue.trim() && !isGenerating ? 'active' : ''}`}
                onClick={handleSendAskAI}
                disabled={!inputValue.trim() || isGenerating}
                title="Send"
                type="button"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M5 12h14"/>
                  <path d="m13 6 6 6-6 6"/>
                </svg>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
