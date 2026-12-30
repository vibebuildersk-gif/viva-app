const API_BASE = 'http://127.0.0.1:8000'

export async function checkHealth() {
  const res = await fetch(`${API_BASE}/health`)
  if (!res.ok) throw new Error(`Health check failed (${res.status})`)
  return res.json()
}

export async function startSessionWithFiles(projectName, files) {
  const res = await fetch(`${API_BASE}/session/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      project_name: projectName,
      files,
      re_index: true,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to start session (${res.status})`)
  }
  return res.json()
}

export async function askStream({ question, collectionName, sessionId, onToken }) {
  const res = await fetch(`${API_BASE}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question,
      collection_name: collectionName,
      session_id: sessionId,
      top_k: 5,
      stream: true,
    }),
  })

  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Ask failed (${res.status})`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let fullText = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    const chunk = decoder.decode(value, { stream: true })
    fullText += chunk
    if (onToken) onToken(fullText)
  }

  return fullText
}

export async function askOnce({ question, collectionName, sessionId }) {
  const res = await fetch(`${API_BASE}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question,
      collection_name: collectionName,
      session_id: sessionId,
      top_k: 3,
      stream: false,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Ask failed (${res.status})`)
  }
  return res.json()
}

export async function retrieveSources({ question, collectionName, sessionId, topK = 5 }) {
  const res = await fetch(`${API_BASE}/retrieve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question,
      collection_name: collectionName,
      session_id: sessionId,
      top_k: topK,
      stream: false,
    }),
  })
  if (!res.ok) return []
  const data = await res.json().catch(() => ({}))
  return data.chunks || []
}

export async function cloneRepository(repoUrl) {
  const res = await fetch(`${API_BASE}/clone`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ repo_url: repoUrl }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Clone failed (${res.status})`)
  }
  return res.json()
}

export async function startSessionWithPath(projectPath) {
  const res = await fetch(`${API_BASE}/session/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      project_path: projectPath,
      re_index: true,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to start session (${res.status})`)
  }
  return res.json()
}

export async function fetchWorkspaceTree(path) {
  const res = await fetch(`${API_BASE}/workspace/tree?path=${encodeURIComponent(path)}`)
  if (!res.ok) throw new Error('Failed to load workspace tree')
  return res.json()
}

export async function fetchWorkspaceChildren(path) {
  const res = await fetch(`${API_BASE}/workspace/children?path=${encodeURIComponent(path)}`)
  if (!res.ok) throw new Error('Failed to load folder')
  const data = await res.json()
  return data.children || []
}

export async function fetchWorkspaceFile(path) {
  const res = await fetch(`${API_BASE}/workspace/file?path=${encodeURIComponent(path)}`)
  if (!res.ok) throw new Error('Failed to read file')
  const data = await res.json()
  return {
    kind: data.kind || 'text',
    content: data.content ?? '',
    dataUrl: data.dataUrl || null,
    size: data.size ?? null,
  }
}

export async function fetchProviders(probe = false) {
  const res = await fetch(`${API_BASE}/providers?probe=${probe ? 'true' : 'false'}`)
  if (!res.ok) throw new Error(`Failed to fetch providers (${res.status})`)
  return res.json()
}

export async function startVivaExam({
  sessionId,
  collectionName,
  projectPath,
  difficulty = 'Medium',
  numQuestions = 10,
  provider,
}) {
  const res = await fetch(`${API_BASE}/viva/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: sessionId || null,
      collection_name: collectionName || null,
      project_path: projectPath || null,
      difficulty,
      num_questions: numQuestions,
      provider: provider || null,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to start Viva (${res.status})`)
  }
  return res.json()
}

export async function startRevivaExam({ sourceSessionId, difficulty, provider }) {
  const res = await fetch(`${API_BASE}/viva/reviva/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      source_session_id: sourceSessionId,
      difficulty: difficulty || null,
      provider: provider || null,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to start Re-Viva (${res.status})`)
  }
  return res.json()
}

export async function transcribeSpeech({ audioBlob, language = 'unknown' }) {
  const formData = new FormData()
  const cleanType = (audioBlob?.type || 'audio/wav').split(';')[0].trim()
  const ext = cleanType === 'audio/ogg' ? 'ogg' : cleanType === 'audio/mp3' || cleanType === 'audio/mpeg' ? 'mp3' : 'wav'
  formData.append('file', audioBlob, `viva_answer.${ext}`)
  formData.append('language', language)

  const res = await fetch(`${API_BASE}/speech/transcribe`, {
    method: 'POST',
    body: formData,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Speech transcription failed (${res.status})`)
  }
  return res.json()
}

export async function getVivaQuestion({ sessionId, collectionName, difficulty, provider }) {
  const params = new URLSearchParams()
  if (sessionId) params.set('session_id', sessionId)
  if (collectionName) params.set('collection_name', collectionName)
  if (difficulty) params.set('difficulty', difficulty)
  if (provider) params.set('provider', provider)

  const res = await fetch(`${API_BASE}/viva/question?${params.toString()}`)
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to generate question (${res.status})`)
  }
  return res.json()
}

/**
 * @typedef {'easy' | 'medium' | 'hard'} DifficultyLevel
 *
 * @typedef {Object} EvaluationInput
 * @property {string} question
 * @property {string} studentAnswer
 * @property {string[]} expectedConcepts
 * @property {string=} projectContext
 * @property {DifficultyLevel} difficulty
 *
 * @typedef {Object} CriterionEvaluation
 * @property {number} score
 * @property {string} feedback
 *
 * @typedef {Object} EvaluationCriteria
 * @property {CriterionEvaluation} technicalCorrectness
 * @property {CriterionEvaluation} relevance
 * @property {CriterionEvaluation} conceptualUnderstanding
 * @property {CriterionEvaluation} reasoning
 * @property {CriterionEvaluation} completeness
 *
 * @typedef {Object} EvaluationOutput
 * @property {number} overallScore
 * @property {EvaluationCriteria} criteria
 * @property {string[]} strengths
 * @property {string[]} mistakes
 * @property {string[]} missingConcepts
 * @property {string[]} improvementSuggestions
 */

export async function getEvaluationRubric() {
  const res = await fetch(`${API_BASE}/evaluation/rubric`)
  if (!res.ok) {
    throw new Error(`Failed to fetch evaluation rubric (${res.status})`)
  }
  return res.json()
}

export async function evaluateVivaAnswer({
  questionId,
  sessionId,
  studentAnswer,
  question,
  filePath,
  symbolName,
  provider,
  expectedConcepts,
  projectContext,
  difficulty,
}) {
  const payload = {
    question_id: questionId,
    session_id: sessionId,
    student_answer: studentAnswer,
    provider: provider || null,
  }
  if (question) payload.question = question
  if (filePath) payload.file_path = filePath
  if (symbolName) payload.symbol_name = symbolName
  if (expectedConcepts !== undefined) payload.expected_concepts = expectedConcepts
  if (projectContext !== undefined) payload.project_context = projectContext
  if (difficulty !== undefined) payload.difficulty = difficulty

  const res = await fetch(`${API_BASE}/viva/evaluate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to evaluate answer (${res.status})`)
  }
  return res.json()
}

export async function endVivaSession(sessionId) {
  const res = await fetch(`${API_BASE}/session/${encodeURIComponent(sessionId)}/end`, {
    method: 'POST',
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to end session (${res.status})`)
  }
  return res.json()
}

export async function fetchPerformanceHistory(projectPath) {
  const params = new URLSearchParams()
  if (projectPath) params.set('project_path', projectPath)
  const qs = params.toString()
  const res = await fetch(`${API_BASE}/performance/history${qs ? `?${qs}` : ''}`)
  if (!res.ok) {
    throw new Error(`Failed to load performance history (${res.status})`)
  }
  return res.json()
}

export async function fetchSessionReport(sessionId) {
  const res = await fetch(`${API_BASE}/session/${encodeURIComponent(sessionId)}`)
  if (!res.ok) {
    throw new Error(`Failed to load session report (${res.status})`)
  }
  return res.json()
}

export async function fetchKnowledgeGaps(sessionId) {
  const res = await fetch(`${API_BASE}/session/${encodeURIComponent(sessionId)}/gaps`)
  if (!res.ok) {
    throw new Error(`Failed to load knowledge gaps (${res.status})`)
  }
  return res.json()
}

export async function fetchKnowledgeBase({ collectionName, sessionId, projectPath } = {}) {
  const params = new URLSearchParams()
  if (collectionName) params.set('collection_name', collectionName)
  if (sessionId) params.set('session_id', sessionId)
  if (projectPath) params.set('project_path', projectPath)
  const qs = params.toString()
  const res = await fetch(`${API_BASE}/knowledge-base${qs ? `?${qs}` : ''}`)
  if (!res.ok) {
    throw new Error(`Failed to load knowledge base (${res.status})`)
  }
  return res.json()
}
