import './ReportPane.css'

export default function ReportPane({ sessionReport, onClose }) {
  if (!sessionReport) return null

  const { session_id, project_path, report, qa_history = [] } = sessionReport
  const avg = report?.average_score ?? 0
  const total = report?.total_questions ?? qa_history.length ?? 0
  const answered = report?.answered_questions ?? qa_history.length ?? 0
  const correct =
    report?.correct_answers ??
    qa_history.filter((q) => (q.score ?? 0) >= 7 || q.verdict === 'Correct').length
  const strong = report?.strong_topics ?? []
  const weak = report?.weak_topics ?? []
  const suggestions = report?.suggestions ?? []
  const recommendation = report?.recommendation ?? ''
  const difficulty = report?.difficulty ?? 'Medium'
  const providerUsed = report?.provider_used ?? ''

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
      </div>

      <div className="report-scroll">
        <div className="report-container">
          <div className="report-header">
            <div>
              <h1 className="report-title">Viva Examination Report</h1>
              <p className="report-meta">
                Project: <span>{project_path}</span> · Difficulty: <span>{difficulty}</span>
                {providerUsed && (
                  <> · Provider: <code>{providerUsed}</code></>
                )}
                {' · '}Session: <code>{session_id}</code>
              </p>
            </div>
            <div className="report-score-badge">
              <span className="score-big">{avg}</span>
              <span className="score-denom">/ 10</span>
            </div>
          </div>

          {/* Stats Grid */}
          <div className="report-stats-grid four-cols">
            <div className="report-stat-card">
              <span className="stat-label">Total Questions</span>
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

          {/* Performance Summary */}
          <div className="report-section">
            <h2 className="report-section-title">Performance Summary</h2>
            <p className="report-recommendation">{recommendation}</p>
          </div>

          {/* Suggestions for Improvement */}
          {suggestions.length > 0 && (
            <div className="report-section">
              <h2 className="report-section-title">Suggestions for Improvement</h2>
              <ul className="suggestion-list">
                {suggestions.map((s, idx) => (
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
                <h2 className="report-section-title">Weak Topics</h2>
                {weak.length === 0 ? (
                  <p className="report-muted">None recorded</p>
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
              <h2 className="report-section-title">Question & Answer Breakdown</h2>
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
                      <p className="qa-ideal"><strong>Ideal Answer:</strong> {item.ideal_answer}</p>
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
