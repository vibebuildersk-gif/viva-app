import './EvaluationBreakdown.css'

const CRITERION_LABELS = [
  { key: 'technicalCorrectness', label: 'Technical Correctness', weight: '25%' },
  { key: 'relevance', label: 'Relevance', weight: '15%' },
  { key: 'conceptualUnderstanding', label: 'Conceptual Understanding', weight: '25%' },
  { key: 'reasoning', label: 'Reasoning Ability', weight: '20%' },
  { key: 'completeness', label: 'Completeness', weight: '15%' },
]

function FeedbackList({ title, items, tone }) {
  if (!Array.isArray(items) || items.length === 0) return null
  return (
    <div className={`eval-list-block ${tone}`}>
      <div className="eval-list-title">{title}</div>
      <ul className="eval-list">
        {items.map((item, idx) => (
          <li key={idx}>{item}</li>
        ))}
      </ul>
    </div>
  )
}

export default function EvaluationBreakdown({ evaluation, compact = false }) {
  if (!evaluation?.criteria) return null

  const {
    criteria,
    strengths = [],
    mistakes = [],
    missingConcepts = [],
    improvementSuggestions = [],
  } = evaluation

  return (
    <div className={`eval-breakdown ${compact ? 'compact' : ''}`}>
      <div className="eval-criteria-list">
        {CRITERION_LABELS.map(({ key, label, weight }) => {
          const entry = criteria[key]
          if (!entry) return null
          const score = Number(entry.score ?? 0)
          const pct = Math.max(0, Math.min(100, (score / 10) * 100))
          const tone = score >= 7 ? 'good' : score >= 4 ? 'mid' : 'low'

          return (
            <div key={key} className="eval-criterion-row">
              <div className="eval-criterion-head">
                <span className="eval-criterion-name">
                  {label} <span className="eval-criterion-weight">({weight})</span>
                </span>
                <span className={`eval-criterion-score ${tone}`}>{score}/10</span>
              </div>
              <div className="eval-bar-track">
                <div className={`eval-bar-fill ${tone}`} style={{ width: `${pct}%` }} />
              </div>
              {entry.feedback && <p className="eval-criterion-feedback">{entry.feedback}</p>}
            </div>
          )
        })}
      </div>

      <div className="eval-feedback-lists">
        <FeedbackList title="Strengths" items={strengths} tone="good" />
        <FeedbackList title="Mistakes" items={mistakes} tone="low" />
        <FeedbackList title="Missing Concepts" items={missingConcepts} tone="mid" />
        <FeedbackList title="Improvement Suggestions" items={improvementSuggestions} tone="info" />
      </div>
    </div>
  )
}
