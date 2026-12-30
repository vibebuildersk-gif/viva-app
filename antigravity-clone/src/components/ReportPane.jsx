import './ReportPane.css'

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function getPreparationMeta(pct) {
  if (pct >= 75) {
    return {
      label: 'Well Prepared',
      color: '#22c55e',
      track: 'rgba(34, 197, 94, 0.16)',
      desc: 'Great job! You understand your project features and how things work.',
    }
  }
  if (pct >= 50) {
    return {
      label: 'Moderately Prepared',
      color: '#38bdf8',
      track: 'rgba(56, 189, 248, 0.18)',
      desc: 'Good start! Practicing the weak areas below will make your viva stronger.',
    }
  }
  return {
    label: 'Needs More Practice',
    color: '#f59e0b',
    track: 'rgba(245, 158, 11, 0.18)',
    desc: 'Focus on the improvement tips below before your final viva.',
  }
}

function computeCriteriaAverages(qaHistory) {
  const keys = [
    { key: 'correctness', label: 'Correctness' },
    { key: 'understanding', label: 'Understanding' },
    { key: 'relevance', label: 'Relevance' },
    { key: 'completeness', label: 'Completeness' },
  ]
  if (!qaHistory || qaHistory.length === 0) return []
  return keys.map(({ key, label }) => {
    const vals = qaHistory
      .map((q) => q?.criteria?.[key])
      .filter((v) => typeof v === 'number' && !Number.isNaN(v))
    const avg = vals.length > 0 ? vals.reduce((a, b) => a + b, 0) / vals.length : 0
    return {
      key,
      label,
      score: Number(avg.toFixed(1)),
      pct: Math.round((avg / 10) * 100),
    }
  })
}

export default function ReportPane({ sessionReport, onClose }) {
  if (!sessionReport) return null

  const { session_id, project_path, report, qa_history = [] } = sessionReport
  const avg = Number((report?.average_score ?? 0).toFixed ? report.average_score : Number(report?.average_score ?? 0))
  const total = report?.total_questions ?? qa_history.length ?? 0
  const answered = report?.answered_questions ?? qa_history.length ?? 0
  const correct =
    report?.correct_answers ??
    qa_history.filter((q) => (q.score ?? 0) >= 7 || q.verdict === 'Correct').length
  const strong = report?.strong_topics ?? []
  const weak = report?.weak_topics ?? []
  const suggestions = report?.suggestions ?? []
  const difficulty = report?.difficulty ?? 'Medium'

  const readinessPct = Math.max(0, Math.min(100, Math.round((avg / 10) * 100)))
  const prepMeta = getPreparationMeta(readinessPct)
  const recommendation = report?.recommendation || prepMeta.desc

  const criteriaStats = computeCriteriaAverages(qa_history)
  const weakSkills = criteriaStats.filter((c) => c.score < 7).sort((a, b) => a.score - b.score)

  // Combine backend suggestions + lowest criteria guidance for clear "Where to Improve"
  const improvementPoints = [...suggestions]
  if (weakSkills.length > 0) {
    const weakest = weakSkills[0]
    improvementPoints.unshift(
      `Your lowest area was ${weakest.label} (${weakest.score}/10). Try explaining your steps more clearly.`
    )
  }

  // SVG Donut Gauge math
  const radius = 58
  const circumference = 2 * Math.PI * radius
  const dashOffset = circumference - (readinessPct / 100) * circumference

  const projectTitle = (project_path || 'Project').split(/[\\/]/).filter(Boolean).pop() || 'Project'

  const handleDownloadReport = () => {
    const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Viva Report - ${escapeHtml(projectTitle)}</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f8fafc; color: #0f172a; margin: 0; padding: 32px; line-height: 1.55; }
    .wrap { max-width: 820px; margin: 0 auto; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 28px 32px; }
    .top { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #e2e8f0; padding-bottom: 18px; gap: 20px; flex-wrap: wrap; }
    h1 { margin: 0 0 4px; font-size: 22px; }
    .meta { color: #475569; font-size: 13px; margin: 0; }
    .circle-box { display: flex; align-items: center; gap: 18px; background: #f1f5f9; border-radius: 12px; padding: 16px 20px; margin: 20px 0; }
    .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 20px; }
    .card { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px; }
    .card small { color: #64748b; display: block; font-size: 12px; }
    .card strong { font-size: 20px; }
    .section { border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px 18px; margin-bottom: 16px; }
    .section h2 { margin: 0 0 10px; font-size: 15px; color: #0f172a; }
    .qa { border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px 14px; margin-bottom: 10px; background: #f8fafc; }
    .qa-head { display: flex; justify-content: space-between; font-size: 12px; color: #475569; margin-bottom: 6px; font-weight: 600; }
    ul { margin: 0; padding-left: 20px; }
    li { margin-bottom: 6px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>Viva Preparation Report</h1>
        <p class="meta">Project: <strong>${escapeHtml(project_path)}</strong> · Difficulty: ${escapeHtml(difficulty)} · Session: ${escapeHtml(session_id)}</p>
      </div>
    </div>

    <div class="circle-box">
      <svg width="130" height="130" viewBox="0 0 140 140">
        <circle cx="70" cy="70" r="58" fill="none" stroke="#e2e8f0" stroke-width="12" />
        <circle cx="70" cy="70" r="58" fill="none" stroke="${prepMeta.color}" stroke-width="12"
          stroke-linecap="round" stroke-dasharray="${circumference}" stroke-dashoffset="${dashOffset}"
          transform="rotate(-90 70 70)" />
        <text x="70" y="66" text-anchor="middle" font-size="24" font-weight="700" fill="#0f172a">${readinessPct}%</text>
        <text x="70" y="86" text-anchor="middle" font-size="12" fill="#475569">${avg}/10 Score</text>
      </svg>
      <div>
        <h2 style="margin:0 0 6px;font-size:18px;">${escapeHtml(prepMeta.label)} (${readinessPct}% Prepared)</h2>
        <p style="margin:0;color:#334155;">${escapeHtml(recommendation)}</p>
      </div>
    </div>

    <div class="grid">
      <div class="card"><small>Questions Answered</small><strong>${answered}${total > answered ? ` / ${total}` : ''}</strong></div>
      <div class="card"><small>Correct Answers</small><strong>${correct}</strong></div>
      <div class="card"><small>Strong Topics</small><strong>${strong.length}</strong></div>
      <div class="card"><small>Weak Topics</small><strong>${weak.length}</strong></div>
    </div>

    <div class="section">
      <h2>Where to Improve</h2>
      <ul>
        ${improvementPoints.map((p) => `<li>${escapeHtml(p)}</li>`).join('')}
      </ul>
    </div>

    ${qa_history.length > 0 ? `
    <div class="section">
      <h2>Question &amp; Answer Breakdown</h2>
      ${qa_history.map((item, idx) => `
        <div class="qa">
          <div class="qa-head">
            <span>Q${idx + 1}: ${escapeHtml(item.topic || 'Project Question')}</span>
            <span>${item.score}/10 · ${escapeHtml(item.verdict)}</span>
          </div>
          <p><strong>Question:</strong> ${escapeHtml(item.question)}</p>
          <p><strong>Your Answer:</strong> ${escapeHtml(item.student_answer)}</p>
          <p><strong>Feedback:</strong> ${escapeHtml(item.feedback)}</p>
          ${item.ideal_answer ? `<p><strong>Sample Answer:</strong> ${escapeHtml(item.ideal_answer)}</p>` : ''}
        </div>
      `).join('')}
    </div>` : ''}
  </div>
</body>
</html>`

    const blob = new Blob([html], { type: 'text/html;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `Viva_Report_${projectTitle.replace(/[^a-zA-Z0-9_-]/g, '_')}_${session_id}.html`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <div className="report-pane">
      <div className="report-topbar">
        <div className="report-tab-active">
          <span>Viva Summary Report</span>
          <button className="report-close-btn" onClick={onClose} title="Close Report">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>

        <div className="report-topbar-actions">
          <button type="button" className="report-action-btn" onClick={() => window.print()}>
            Print / Save PDF
          </button>
          <button type="button" className="report-action-btn primary" onClick={handleDownloadReport}>
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="7 10 12 15 17 10" />
              <line x1="12" y1="15" x2="12" y2="3" />
            </svg>
            <span>Download Report</span>
          </button>
        </div>
      </div>

      <div className="report-scroll">
        <div className="report-container">
          <div className="report-header">
            <div>
              <h1 className="report-title">Viva Preparation Report</h1>
              <p className="report-meta">
                Project: <span>{project_path}</span> · Difficulty: <span>{difficulty}</span>
                {' · '}Session: <code>{session_id}</code>
              </p>
            </div>
          </div>

          {/* Circular Readiness Gauge + Skill Graph */}
          <div className="report-readiness-card">
            <div className="readiness-circle-wrap">
              <svg className="readiness-svg" width="144" height="144" viewBox="0 0 140 140">
                <circle
                  cx="70"
                  cy="70"
                  r={radius}
                  fill="none"
                  stroke="#2a2d33"
                  strokeWidth="12"
                />
                <circle
                  cx="70"
                  cy="70"
                  r={radius}
                  fill="none"
                  stroke={prepMeta.color}
                  strokeWidth="12"
                  strokeLinecap="round"
                  strokeDasharray={circumference}
                  strokeDashoffset={dashOffset}
                  transform="rotate(-90 70 70)"
                  className="readiness-arc"
                />
              </svg>
              <div className="readiness-center">
                <span className="readiness-pct" style={{ color: prepMeta.color }}>
                  {readinessPct}%
                </span>
                <span className="readiness-sub">{avg} / 10</span>
              </div>
            </div>

            <div className="readiness-details">
              <div className="readiness-badge-row">
                <span className="readiness-level" style={{ color: prepMeta.color, background: prepMeta.track }}>
                  {prepMeta.label} · {readinessPct}% Prepared
                </span>
              </div>
              <p className="report-recommendation">{recommendation}</p>

              {criteriaStats.length > 0 && (
                <div className="skill-bars">
                  {criteriaStats.map((c) => (
                    <div key={c.key} className="skill-bar-item">
                      <div className="skill-bar-label">
                        <span>{c.label}</span>
                        <span>{c.score}/10</span>
                      </div>
                      <div className="skill-bar-track">
                        <div
                          className="skill-bar-fill"
                          style={{
                            width: `${c.pct}%`,
                            background: c.score >= 7 ? '#22c55e' : c.score >= 4 ? '#38bdf8' : '#f59e0b',
                          }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Stats Grid */}
          <div className="report-stats-grid four-cols">
            <div className="report-stat-card">
              <span className="stat-label">Questions Answered</span>
              <span className="stat-value">
                {answered}
                {total > answered ? <span className="stat-sub"> / {total}</span> : null}
              </span>
            </div>
            <div className="report-stat-card">
              <span className="stat-label">Correct Answers</span>
              <span className="stat-value green">{correct}</span>
            </div>
            <div className="report-stat-card">
              <span className="stat-label">Strong Topics</span>
              <span className="stat-value green">{strong.length}</span>
            </div>
            <div className="report-stat-card">
              <span className="stat-label">Weak Topics</span>
              <span className="stat-value red">{weak.length}</span>
            </div>
          </div>

          {/* Where to Improve */}
          {improvementPoints.length > 0 && (
            <div className="report-section">
              <h2 className="report-section-title">Where to Improve</h2>
              <ul className="suggestion-list">
                {improvementPoints.map((s, idx) => (
                  <li key={idx} className="suggestion-item">{s}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Strong & Weak Topics */}
          {(strong.length > 0 || weak.length > 0) && (
            <div className="report-topics-grid">
              <div className="report-section">
                <h2 className="report-section-title">Strong Topics</h2>
                {strong.length === 0 ? (
                  <p className="report-muted">None recorded yet</p>
                ) : (
                  <ul className="topic-list">
                    {strong.map((t, i) => (
                      <li key={i} className="topic-item strong">{t}</li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="report-section">
                <h2 className="report-section-title">Needs Review</h2>
                {weak.length === 0 ? (
                  <p className="report-muted">None recorded yet</p>
                ) : (
                  <ul className="topic-list">
                    {weak.map((t, i) => (
                      <li key={i} className="topic-item weak">{t}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {/* Q&A Breakdown */}
          {qa_history.length > 0 && (
            <div className="report-section">
              <h2 className="report-section-title">Question &amp; Answer Breakdown</h2>
              <div className="qa-breakdown-list">
                {qa_history.map((item, idx) => (
                  <div key={idx} className="qa-card">
                    <div className="qa-card-top">
                      <span className="qa-file">
                        {item.topic || item.symbol_name || 'Project Question'}
                        {item.category ? ` · ${item.category}` : ''}
                      </span>
                      <span className={`qa-verdict ${item.score >= 7 ? 'good' : item.score >= 4 ? 'mid' : 'low'}`}>
                        {item.score}/10 · {item.verdict}
                      </span>
                    </div>
                    <p className="qa-question">Q{idx + 1}: {item.question}</p>
                    <p className="qa-answer"><strong>Your Answer:</strong> {item.student_answer}</p>
                    {item.criteria && Object.keys(item.criteria).length > 0 && (
                      <div className="qa-criteria-row">
                        <span>Correctness: {item.criteria.correctness ?? '-'}/10</span>
                        <span>Understanding: {item.criteria.understanding ?? '-'}/10</span>
                        <span>Relevance: {item.criteria.relevance ?? '-'}/10</span>
                        <span>Completeness: {item.criteria.completeness ?? '-'}/10</span>
                      </div>
                    )}
                    <p className="qa-feedback"><strong>Feedback:</strong> {item.feedback}</p>
                    {item.ideal_answer && (
                      <p className="qa-ideal"><strong>Sample Answer:</strong> {item.ideal_answer}</p>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
