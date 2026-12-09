import { useState, useRef, useEffect } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { AntigravityMark } from './WelcomePanel'
import {
  askStream,
  checkHealth,
  endVivaSession,
  evaluateVivaAnswer,
  getVivaQuestion,
  retrieveSources,
} from '../utils/api'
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

function InfoCircleIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="16" x2="12" y2="12" />
      <line x1="12" y1="8" x2="12.01" y2="8" />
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

const CHAT_STORAGE_KEY = 'viva_chat_messages'

export default function ChatPanel({
  width,
  onDragStart,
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

  // Ask AI messages (persisted in localStorage so reloads don't wipe chats)
  const [messages, setMessages] = useState(() => {
    try {
      const saved = localStorage.getItem(CHAT_STORAGE_KEY)
      return saved ? JSON.parse(saved) : []
    } catch {
      return []
    }
  })
  const [isGenerating, setIsGenerating] = useState(false)

  // Viva Mode state
  const [currentQuestion, setCurrentQuestion] = useState(null)
  const [vivaEvaluation, setVivaEvaluation] = useState(null)
  const [vivaStats, setVivaStats] = useState({ count: 0, totalScore: 0 })
  const [vivaLoading, setVivaLoading] = useState(false)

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

  useEffect(() => {
    try {
      localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(messages))
    } catch {
      // ignore storage quota errors
    }
  }, [messages])

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      textareaRef.current.style.height = Math.min(textareaRef.current.scrollHeight, 150) + 'px'
    }
  }, [inputValue])

  useEffect(() => {
    bodyEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, currentQuestion, vivaEvaluation])

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setModelMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  // Reset viva state when a new project session starts
  useEffect(() => {
    setCurrentQuestion(null)
    setVivaEvaluation(null)
    setVivaStats({ count: 0, totalScore: 0 })
  }, [sessionInfo?.session_id])

  const showNotice = (msg) => {
    setStatusNotice(msg)
    setTimeout(() => setStatusNotice(''), 2800)
  }

  const handleFetchNextQuestion = async () => {
    if (!sessionInfo?.collection_name) {
      showNotice('Open a project folder first to start Viva Mode.')
      return
    }
    setVivaLoading(true)
    setVivaEvaluation(null)
    try {
      const q = await getVivaQuestion({
        sessionId: sessionInfo.session_id,
        collectionName: sessionInfo.collection_name,
      })
      setCurrentQuestion(q)
    } catch (err) {
      showNotice(err.message)
    } finally {
      setVivaLoading(false)
    }
  }

  const handleEndViva = async () => {
    if (!sessionInfo?.session_id) return
    setVivaLoading(true)
    try {
      const ended = await endVivaSession(sessionInfo.session_id)
      if (onSessionReport) onSessionReport(ended)
      showNotice('Viva session ended. Report opened.')
    } catch (err) {
      showNotice(err.message)
    } finally {
      setVivaLoading(false)
    }
  }

  const handleSend = async () => {
    const trimmed = inputValue.trim()
    if (!trimmed || isGenerating || vivaLoading) return

    if (mode === 'viva') {
      if (!currentQuestion) {
        showNotice('Click "Next Question" to generate a viva question first.')
        return
      }
      setInputValue('')
      setVivaLoading(true)
      try {
        const res = await evaluateVivaAnswer({
          questionId: currentQuestion.question_id,
          sessionId: sessionInfo?.session_id,
          studentAnswer: trimmed,
        })
        setVivaEvaluation({ ...res, student_answer: trimmed })
        setVivaStats((prev) => ({
          count: prev.count + 1,
          totalScore: prev.totalScore + (res.score || 0),
        }))
      } catch (err) {
        showNotice(err.message)
      } finally {
        setVivaLoading(false)
      }
      return
    }

    // Ask AI streaming RAG mode
    if (!sessionInfo?.collection_name) {
      showNotice('Open a project folder first so AI can read your code.')
      return
    }

    const userMsg = { id: Date.now(), role: 'user', text: trimmed }
    const botId = Date.now() + 1
    const botMsg = { id: botId, role: 'assistant', text: '', sources: [] }

    setMessages((prev) => [...prev, userMsg, botMsg])
    setInputValue('')
    setIsGenerating(true)

    try {
      const [sources] = await Promise.all([
        retrieveSources({
          question: trimmed,
          collectionName: sessionInfo.collection_name,
          sessionId: sessionInfo.session_id,
          topK: 5,
        }).catch(() => []),
        askStream({
          question: trimmed,
          collectionName: sessionInfo.collection_name,
          sessionId: sessionInfo.session_id,
          onToken: (partial) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === botId ? { ...m, text: partial } : m))
            )
          },
        }),
      ])

      if (sources.length > 0) {
        setMessages((prev) =>
          prev.map((m) => (m.id === botId ? { ...m, sources } : m))
        )
      }
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) => (m.id === botId ? { ...m, text: `Error: ${err.message}` } : m))
      )
    } finally {
      setIsGenerating(false)
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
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
                  ? `Connected to ${backendStatus.llm}`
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
              setMessages([])
              localStorage.removeItem(CHAT_STORAGE_KEY)
              setCurrentQuestion(null)
              setVivaEvaluation(null)
            }}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
              <line x1="12" y1="5" x2="12" y2="19"/>
              <line x1="5" y1="12" x2="19" y2="12"/>
            </svg>
          </button>
        </div>
      </div>

      {/* Mode & Indexing Status Bar */}
      {(indexingState.loading || sessionInfo || indexingState.error) && (
        <div className="chat-status-strip">
          {indexingState.loading ? (
            <span className="index-badge loading">Indexing project with Tree-sitter…</span>
          ) : indexingState.error ? (
            <span className="index-badge error">{indexingState.error}</span>
          ) : sessionInfo ? (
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
                  onClick={() => {
                    setMode('viva')
                    if (!currentQuestion && !vivaLoading) handleFetchNextQuestion()
                  }}
                >
                  Viva Mode
                </button>
              </div>
              <span className="index-meta">
                {sessionInfo.index_summary?.total_files ?? 0}f · {sessionInfo.index_summary?.chunks_indexed ?? 0}c
              </span>
            </div>
          ) : null}
        </div>
      )}

      {/* Main body */}
      {mode === 'viva' && sessionInfo ? (
        /* ── Viva Mode Body ── */
        <div className="chat-body chat-body-scroll">
          <div className="viva-container">
            <div className="viva-score-bar">
              <span>Score: <strong>{avgScore}/10</strong> ({vivaStats.count} answered)</span>
              <button
                type="button"
                className="viva-end-btn"
                onClick={handleEndViva}
                disabled={vivaLoading}
              >
                End Viva
              </button>
            </div>

            {vivaLoading && !currentQuestion ? (
              <div className="viva-loading-box">Generating viva question from your code…</div>
            ) : currentQuestion ? (
              <div className="viva-question-card">
                <div className="viva-q-badge">
                  {currentQuestion.chunk?.file_path} · {currentQuestion.chunk?.name}
                </div>
                <p className="viva-q-text">{currentQuestion.question}</p>
              </div>
            ) : (
              <button type="button" className="viva-start-btn" onClick={handleFetchNextQuestion}>
                Generate First Question
              </button>
            )}

            {vivaEvaluation && (
              <div className="viva-eval-card">
                <div className="viva-eval-head">
                  <span className="viva-eval-score">{vivaEvaluation.score}/10</span>
                  <span className={`viva-eval-verdict ${vivaEvaluation.score >= 7 ? 'good' : vivaEvaluation.score >= 4 ? 'mid' : 'low'}`}>
                    {vivaEvaluation.verdict}
                  </span>
                </div>
                <p className="viva-eval-feedback">{vivaEvaluation.feedback}</p>
                {vivaEvaluation.ideal_answer && (
                  <p className="viva-eval-ideal">
                    <strong>Ideal:</strong> {vivaEvaluation.ideal_answer}
                  </p>
                )}
                <button
                  type="button"
                  className="viva-next-btn"
                  onClick={handleFetchNextQuestion}
                  disabled={vivaLoading}
                >
                  {vivaLoading ? 'Loading…' : 'Next Question →'}
                </button>
              </div>
            )}
            <div ref={bodyEndRef} />
          </div>
        </div>
      ) : (
        /* ── Ask AI Body ── */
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
                        {msg.text ? (
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.text}</ReactMarkdown>
                        ) : (
                          <span className="thinking-dots">{isGenerating ? 'Thinking…' : ''}</span>
                        )}
                      </div>
                      <CollapsibleSources sources={msg.sources} />
                    </>
                  )}
                </div>
              ))}
              <div ref={bodyEndRef} />
            </div>
          )}
        </div>
      )}

      {/* Input area — Image 1 exact style */}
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
                    showNotice('Local Ollama: qwen3:8b + nomic-embed-text active.')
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
              placeholder={
                mode === 'viva'
                  ? 'Type your viva answer here…'
                  : 'Ask anything, @ to mention, / for actions'
              }
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              onFocus={() => setInputFocused(true)}
              onBlur={() => setInputFocused(false)}
              onKeyDown={handleKeyDown}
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
                className={`circle-send-btn ${inputValue.trim() && !isGenerating && !vivaLoading ? 'active' : ''}`}
                onClick={handleSend}
                disabled={!inputValue.trim() || isGenerating || vivaLoading}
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
    </div>
  )
}
