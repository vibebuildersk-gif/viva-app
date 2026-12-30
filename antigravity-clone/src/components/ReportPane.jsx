import { useEffect, useMemo, useRef, useState } from 'react'
import { fetchKnowledgeGaps, fetchPerformanceHistory } from '../utils/api'
import EvaluationBreakdown from './EvaluationBreakdown'
import './ReportPane.css'

const SKILL_DIMENSIONS = [
  { key: 'technicalCorrectness', label: 'Technical Correctness', weight: '25%' },
  { key: 'relevance', label: 'Relevance', weight: '15%' },
  { key: 'conceptualUnderstanding', label: 'Conceptual Understanding', weight: '25%' },
  { key: 'reasoning', label: 'Reasoning Ability', weight: '20%' },
  { key: 'completeness', label: 'Completeness', weight: '15%' },
]

function chunkArray(items, size) {
  const out = []
  for (let i = 0; i < items.length; i += size) {
    out.push(items.slice(i, i + size))
  }
  return out
}

function formatReportDate(iso) {
  const dt = iso ? new Date(iso) : new Date()
  if (Number.isNaN(dt.getTime())) return new Date().toLocaleDateString()
  return dt.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function buildFormalMarkdownReport(sessionReport) {
  const { session_id, project_path, report = {}, qa_history = [] } = sessionReport
  const lines = [
    '# Formal Viva Performance & Diagnostic Report',
    '',
    `- **Project:** ${project_path || 'Workspace'}`,
    `- **Session ID:** \`${session_id}\``,
    `- **Generated:** ${formatReportDate(sessionReport.ended_at)}`,
    `- **Mode:** ${report.mode === 'reviva' ? 'Targeted Re-Viva' : 'Project Viva'}`,
    `- **Difficulty:** ${report.difficulty || 'Medium'}`,
    `- **Performance Grade:** ${report.performance_grade || 'Evaluated'}`,
    `- **Average Score:** ${report.average_score ?? 0} / 10`,
    `- **Efficiency:** ${report.efficiency_percent ?? 0}% (${report.correct_answers ?? 0}/${report.total_questions ?? 0} passed)`,
    '',
    '## Executive Assessment Summary',
    report.recommendation || 'Session evaluation complete.',
    '',
  ]

  const critAvg = report.criterion_averages || {}
  if (Object.keys(critAvg).length > 0) {
    lines.push('## Rubric Skill Profile')
    for (const dim of SKILL_DIMENSIONS) {
      if (critAvg[dim.key] !== undefined) {
        lines.push(`- **${dim.label} (${dim.weight}):** ${critAvg[dim.key]} / 10`)
      }
    }
    lines.push('')
  }

  const strengths = report.strengths_analysis || []
  if (strengths.length > 0) {
    lines.push('## Strengths Analysis')
    strengths.forEach((s) => {
      lines.push(`### ${s.topic} (${s.score}/10)`)
      lines.push(`- **Evidence:** ${s.evidence}`)
    })
    lines.push('')
  }

  const weaknesses = report.weaknesses_analysis || []
  if (weaknesses.length > 0) {
    lines.push('## Weaknesses Analysis & How to Overcome')
    weaknesses.forEach((w) => {
      lines.push(`### ${w.topic} (${w.score}/10)`)
      lines.push(`- **Weakness:** ${w.weakness_analysis}`)
      if (w.missing_concepts?.length) {
        lines.push(`- **Missing Concepts:** ${w.missing_concepts.join(', ')}`)
      }
      if (w.mistakes?.length) {
        lines.push(`- **Mistakes:** ${w.mistakes.join('; ')}`)
      }
      if (w.how_to_overcome?.length) {
        lines.push('- **How to Overcome:**')
        w.how_to_overcome.forEach((step) => lines.push(`  - ${step}`))
      }
      if (w.practice_focus) {
        lines.push(`- **Practice Self-Check:** ${w.practice_focus}`)
      }
      lines.push('')
    })
  }

  const gaps = report.knowledge_gaps?.gaps || []
  if (gaps.length > 0) {
    lines.push('## Knowledge-Gap Detection (Counter & Overcome Plan)')
    gaps.forEach((g) => {
      lines.push(`### ${g.topic} — ${g.severity} · ${g.gap_type} (${g.score}/10)`)
      lines.push(`- **Diagnosis:** ${g.diagnosis}`)
      if (g.how_to_counter?.length) {
        lines.push('- **How to Counter:**')
        g.how_to_counter.forEach((step) => lines.push(`  - ${step}`))
      }
      if (g.how_to_overcome?.length) {
        lines.push('- **How to Overcome:**')
        g.how_to_overcome.forEach((step) => lines.push(`  - ${step}`))
      }
      if (g.practice_question) {
        lines.push(`- **Practice Question:** ${g.practice_question}`)
      }
      lines.push('')
    })
  }

  if (qa_history.length > 0) {
    lines.push('## Question & Answer Transcript')
    qa_history.forEach((q, i) => {
      const score = q.overallScore ?? q.score ?? 0
      lines.push(`### Q${i + 1}: ${q.question}`)
      lines.push(`- **Score:** ${score}/10 (${q.verdict || 'Evaluated'})`)
      lines.push(`- **Answer:** ${q.student_answer}`)
      if (q.feedback) lines.push(`- **Feedback:** ${q.feedback}`)
      lines.push('')
    })
  }

  return lines.join('\n')
}

function DocumentPage({
  pageNumber,
  totalPages,
  projectTitle,
  sessionId,
  reportDate,
  modeLabel,
  children,
}) {
  return (
    <section className="doc-page">
      <header className="doc-header">
        <div className="doc-header-left">
          <span className="doc-brand">VIVA SIMULATOR</span>
          <span className="doc-header-sub">Technical Assessment &amp; Diagnostic Report · {projectTitle}</span>
        </div>
        <div className="doc-header-right">
          <span>{modeLabel}</span>
          <span>Session: {sessionId}</span>
          <span>{reportDate}</span>
        </div>
      </header>

      <div className="doc-body">{children}</div>

      <footer className="doc-footer">
        <span>Viva Simulator · Automated Project-Aware Assessment</span>
        <span>Formal Academic Evaluation</span>
        <span className="doc-page-num">Page {pageNumber} of {totalPages}</span>
      </footer>
    </section>
  )
}

export default function ReportPane({
  sessionReport,
  activeTab: controlledTab,
  onChangeTab,
  onClose,
  onStartReviva,
}) {
  const [history, setHistory] = useState(null)
  const [internalTab, setInternalTab] = useState('report')
  const [gapData, setGapData] = useState(null)
  const [gapLoading, setGapLoading] = useState(false)
  const pagesContainerRef = useRef(null)

  const currentTab = controlledTab ?? internalTab
  const setCurrentTab = (next) => {
    setInternalTab(next)
    if (onChangeTab) onChangeTab(next)
  }

  const projectPath = sessionReport?.project_path || ''
  useEffect(() => {
    if (!sessionReport) return
    let active = true
    fetchPerformanceHistory(projectPath)
      .then((data) => {
        if (active) setHistory(data)
      })
      .catch(() => {
        if (active) setHistory(null)
      })
    return () => {
      active = false
    }
  }, [sessionReport?.session_id, projectPath])

  useEffect(() => {
    const sid = sessionReport?.session_id
    if (!sid) return
    if (sessionReport?.report?.knowledge_gaps) {
      setGapData(sessionReport.report.knowledge_gaps)
      return
    }
    let active = true
    setGapLoading(true)
    fetchKnowledgeGaps(sid)
      .then((data) => {
        if (active) setGapData(data)
      })
      .catch(() => {
        if (active) setGapData(null)
      })
      .finally(() => {
        if (active) setGapLoading(false)
      })
    return () => {
      active = false
    }
  }, [sessionReport?.session_id, sessionReport?.report?.knowledge_gaps])

  const {
    session_id = '',
    project_path = '',
    ended_at = '',
    report = {},
    qa_history = [],
  } = sessionReport || {}

  const avg = report?.average_score ?? 0
  const total = report?.total_questions ?? qa_history.length ?? 0
  const answered = report?.answered_questions ?? qa_history.length ?? 0
  const correct =
    report?.correct_answers ??
    qa_history.filter((q) => (q.overallScore ?? q.score ?? 0) >= 7 || q.verdict === 'Correct').length
  const efficiency =
    report?.efficiency_percent ??
    (total > 0 ? Math.round((avg * answered * 100) / (total * 10)) : 0)
  const reVivaRequired = Boolean(report?.re_viva_required)
  const reVivaReason = report?.re_viva_reason ?? ''
  const weakConceptsDetail = report?.weak_concepts_detail ?? []
  const strengthsAnalysis = report?.strengths_analysis ?? []
  const weaknessesAnalysis = report?.weaknesses_analysis ?? []
  const criterionAverages = report?.criterion_averages ?? {}
  const progressComp = report?.progress_comparison ?? null
  const performanceGrade =
    report?.performance_grade ?? (efficiency >= 70 ? 'Proficient / Good' : 'Needs Improvement')
  const strong = report?.strong_topics ?? []
  const weak = report?.weak_topics ?? []
  const suggestions = report?.suggestions ?? []
  const recommendation = report?.recommendation ?? ''
  const difficulty = report?.difficulty ?? 'Medium'
  const providerUsed = report?.provider_used ?? ''
  const isReviva = (report?.mode || sessionReport?.mode) === 'reviva'
  const modeLabel = isReviva ? 'Targeted Re-Viva' : 'Project Viva'
  const projectTitle = project_path ? project_path.split(/[\\/]/).filter(Boolean).pop() || project_path : 'Workspace'
  const reportDate = formatReportDate(ended_at)

  const gapList = gapData?.gaps ?? []
  const totalGapCount = gapData?.total_gaps ?? gapList.length ?? weakConceptsDetail.length

  // Paginate either Formal Report OR Knowledge-Gap Detection view
  const pages = useMemo(() => {
    if (!sessionReport) return []
    const list = []

    if (currentTab === 'gaps') {
      if (gapList.length > 0) {
        const gapChunks = chunkArray(gapList, 2)
        gapChunks.forEach((chunk, idx) => {
          list.push({
            type: 'gaps',
            isFirst: idx === 0,
            gapChunk: chunk,
            chunkIndex: idx,
          })
        })
      } else {
        list.push({
          type: 'gaps',
          isFirst: true,
          gapChunk: [],
          chunkIndex: 0,
        })
      }
      return list
    }

    // Page 1: Formal Summary, KPI Table, Performance Tracking, 5-Criterion Skill Profile
    list.push({ type: 'overview' })

    // Page 2+: Strengths & Weaknesses + "How to Overcome"
    if (weaknessesAnalysis.length > 0) {
      const weakChunks = chunkArray(weaknessesAnalysis, 3)
      weakChunks.forEach((chunk, idx) => {
        list.push({
          type: 'analysis',
          includeStrengths: idx === 0,
          includeSuggestions: idx === weakChunks.length - 1,
          weakChunk: chunk,
          chunkIndex: idx,
        })
      })
    } else {
      list.push({
        type: 'analysis',
        includeStrengths: true,
        includeSuggestions: true,
        weakChunk: [],
        chunkIndex: 0,
      })
    }

    // Subsequent pages: Q&A Transcript (3 per page)
    const gaps = report.knowledge_gaps?.gaps || []
  if (gaps.length > 0) {
    lines.push('## Knowledge-Gap Detection (Counter & Overcome Plan)')
    gaps.forEach((g) => {
      lines.push(`### ${g.topic} — ${g.severity} · ${g.gap_type} (${g.score}/10)`)
      lines.push(`- **Diagnosis:** ${g.diagnosis}`)
      if (g.how_to_counter?.length) {
        lines.push('- **How to Counter:**')
        g.how_to_counter.forEach((step) => lines.push(`  - ${step}`))
      }
      if (g.how_to_overcome?.length) {
        lines.push('- **How to Overcome:**')
        g.how_to_overcome.forEach((step) => lines.push(`  - ${step}`))
      }
      if (g.practice_question) {
        lines.push(`- **Practice Question:** ${g.practice_question}`)
      }
      lines.push('')
    })
  }

  if (qa_history.length > 0) {
      const qaChunks = chunkArray(qa_history, 3)
      qaChunks.forEach((chunk, idx) => {
        list.push({
          type: 'qa',
          qaChunk: chunk,
          startIndex: idx * 3,
        })
      })
    }

    return list
  }, [sessionReport, currentTab, gapList, weaknessesAnalysis, qa_history])

  if (!sessionReport) return null

  const handleDownloadPdf = () => {
    window.print()
  }

  const handleDownloadMarkdown = () => {
    const md = buildFormalMarkdownReport(sessionReport)
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `viva-formal-report-${session_id}.md`
    a.click()
    URL.revokeObjectURL(url)
  }

  const handleDownloadHtml = () => {
    const contentHtml = pagesContainerRef.current?.innerHTML || ''
    const standaloneHtml = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Viva Formal Report - ${session_id}</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif; background: #e8edf3; color: #111827; padding: 24px; }
    .doc-pages-stack { display: flex; flex-direction: column; align-items: center; gap: 24px; }
    .doc-page { width: 210mm; min-height: 297mm; background: #ffffff; color: #111827; padding: 18mm 18mm 15mm; display: flex; flex-direction: column; justify-content: space-between; box-shadow: 0 4px 18px rgba(15,23,42,0.12); border: 1px solid #d1d5db; page-break-after: always; }
    .doc-header { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #1e3a8a; padding-bottom: 8px; margin-bottom: 16px; gap: 12px; }
    .doc-brand { display: block; font-size: 11px; font-weight: 700; letter-spacing: 0.08em; color: #1e3a8a; }
    .doc-header-sub { font-size: 10.5px; color: #4b5563; }
    .doc-header-right { display: flex; flex-direction: column; align-items: flex-end; font-size: 10px; color: #4b5563; gap: 1px; }
    .doc-body { flex: 1; display: flex; flex-direction: column; gap: 14px; }
    .doc-footer { display: flex; justify-content: space-between; align-items: center; border-top: 1px solid #d1d5db; padding-top: 8px; margin-top: 16px; font-size: 10px; color: #6b7280; }
    .doc-page-num { font-weight: 600; color: #1f2937; }
    .doc-title-banner { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; border-bottom: 1px solid #e5e7eb; padding-bottom: 12px; }
    .doc-title { font-size: 20px; font-weight: 700; color: #0f172a; margin-bottom: 4px; }
    .doc-subtitle { font-size: 12px; color: #4b5563; }
    .doc-grade-box { text-align: right; display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
    .doc-grade-pill { font-size: 11px; font-weight: 700; padding: 3px 10px; border-radius: 999px; }
    .doc-grade-pill.good { background: #dcfce7; color: #166534; }
    .doc-grade-pill.low { background: #fef3c7; color: #92400e; }
    .doc-score-main { font-size: 22px; font-weight: 700; color: #1e3a8a; }
    .doc-meta-table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
    .doc-meta-table th, .doc-meta-table td { border: 1px solid #e5e7eb; padding: 6px 9px; text-align: left; }
    .doc-meta-table th { background: #f8fafc; color: #475569; font-weight: 600; width: 18%; }
    .doc-section { display: flex; flex-direction: column; gap: 8px; }
    .doc-section-title { font-size: 13px; font-weight: 700; color: #1e293b; text-transform: uppercase; letter-spacing: 0.04em; border-left: 3px solid #1e3a8a; padding-left: 8px; }
    .doc-paragraph { font-size: 12px; color: #334155; line-height: 1.55; }
    .doc-kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }
    .doc-kpi-card { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px 10px; }
    .doc-kpi-label { display: block; font-size: 10.5px; color: #64748b; }
    .doc-kpi-val { font-size: 16px; font-weight: 700; color: #0f172a; }
    .doc-kpi-val.good { color: #15803d; }
    .doc-kpi-val.low { color: #b91c1c; }
    .doc-table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
    .doc-table th, .doc-table td { border: 1px solid #e2e8f0; padding: 6px 8px; text-align: left; }
    .doc-table th { background: #f1f5f9; color: #334155; font-weight: 600; }
    .doc-bar-track { width: 100%; height: 6px; background: #e2e8f0; border-radius: 999px; overflow: hidden; }
    .doc-bar-fill { height: 100%; border-radius: 999px; }
    .doc-bar-fill.good { background: #16a34a; }
    .doc-bar-fill.mid { background: #d97706; }
    .doc-bar-fill.low { background: #dc2626; }
    .doc-card { border: 1px solid #e2e8f0; border-radius: 6px; padding: 10px 12px; background: #ffffff; display: flex; flex-direction: column; gap: 6px; }
    .doc-card.strength { border-left: 3.5px solid #16a34a; background: #f0fdf4; }
    .doc-card.weakness { border-left: 3.5px solid #dc2626; background: #fffafa; }
    .doc-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .doc-card-title { font-size: 12.5px; font-weight: 700; color: #0f172a; }
    .doc-badge { font-size: 10.5px; font-weight: 700; padding: 2px 8px; border-radius: 999px; }
    .doc-badge.good { background: #dcfce7; color: #166534; }
    .doc-badge.mid { background: #fef3c7; color: #92400e; }
    .doc-badge.low { background: #fee2e2; color: #991b1b; }
    .doc-badge.info { background: #e0f2fe; color: #0369a1; }
    .doc-badge.neutral { background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; }
    .doc-gap-badges { display: flex; gap: 5px; flex-wrap: wrap; }
    .doc-tags-row { display: flex; flex-wrap: wrap; gap: 6px; }
    .doc-tag { font-size: 10.5px; padding: 2px 8px; border-radius: 4px; font-weight: 500; }
    .doc-tag.missing { background: #fef3c7; color: #92400e; }
    .doc-tag.mistake { background: #fee2e2; color: #991b1b; }
    .doc-tag.crit { background: #ede9fe; color: #5b21b6; }
    .doc-counter-box { background: #f5f3ff; border: 1px solid #ddd6fe; border-left: 3px solid #6d28d9; border-radius: 5px; padding: 8px 10px; }
    .doc-counter-title { font-size: 11px; font-weight: 700; color: #5b21b6; margin-bottom: 4px; }
    .doc-overcome { background: #eff6ff; border: 1px solid #bfdbfe; border-left: 3px solid #2563eb; border-radius: 5px; padding: 8px 10px; }
    .doc-overcome-title { font-size: 11px; font-weight: 700; color: #1d4ed8; margin-bottom: 4px; }
    .doc-list { margin: 0; padding-left: 16px; font-size: 11.5px; color: #1e293b; line-height: 1.45; }
    .no-print { display: none !important; }
    @media print { body { background: #fff; padding: 0; } .doc-page { box-shadow: none; border: none; margin: 0; } }
  </style>
</head>
<body><div class="doc-pages-stack">${contentHtml}</div></body>
</html>`
    const blob = new Blob([standaloneHtml], { type: 'text/html;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `viva-formal-report-${session_id}.html`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="report-pane">
      {/* IDE Tab + Gap Detection Switcher + Download Actions Toolbar */}
      <div className="report-topbar">
        <div className="report-topbar-tabs">
          <button
            type="button"
            className={`report-tab-btn ${currentTab === 'report' ? 'active' : ''}`}
            onClick={() => setCurrentTab('report')}
          >
            <span>Formal Report · {projectTitle}</span>
          </button>
          <button
            type="button"
            className={`report-tab-btn gap-tab ${currentTab === 'gaps' ? 'active' : ''}`}
            onClick={() => setCurrentTab('gaps')}
          >
            <span>Gap Detection</span>
            {totalGapCount > 0 && <span className="report-tab-count">{totalGapCount}</span>}
          </button>
          <button className="report-close-btn" onClick={onClose} title="Close Report">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>

        <div className="report-actions">
          {weakConceptsDetail.length > 0 && onStartReviva && (
            <button
              type="button"
              className="report-action-btn primary"
              onClick={() => onStartReviva(session_id, difficulty)}
            >
              Start Re-Viva →
            </button>
          )}
          <button type="button" className="report-action-btn" onClick={handleDownloadPdf}>
            Download PDF
          </button>
          <button type="button" className="report-action-btn" onClick={handleDownloadHtml}>
            Download HTML
          </button>
          <button type="button" className="report-action-btn" onClick={handleDownloadMarkdown}>
            Download .md
          </button>
        </div>
      </div>

      {/* Light-Theme Paginated A4 Formal Document Area */}
      <div className="report-scroll light-desk">
        <div className="doc-pages-stack" ref={pagesContainerRef}>
          {pages.map((page, idx) => {
            const pageNumber = idx + 1
            const totalPages = pages.length

            if (page.type === 'gaps') {
              return (
                <DocumentPage
                  key={`gaps-${page.chunkIndex}`}
                  pageNumber={pageNumber}
                  totalPages={totalPages}
                  projectTitle={projectTitle}
                  sessionId={session_id}
                  reportDate={reportDate}
                  modeLabel="Knowledge-Gap Detection"
                >
                  {page.isFirst && (
                    <>
                      <div className="doc-title-banner">
                        <div>
                          <h1 className="doc-title">Knowledge-Gap Detection &amp; Counter Plan</h1>
                          <p className="doc-subtitle">
                            Precise identification of weak concepts, root causes, and personalized strategies to counter &amp; overcome each gap.
                          </p>
                        </div>
                        <div className="doc-grade-box">
                          <span className={`doc-grade-pill ${totalGapCount === 0 ? 'good' : 'low'}`}>
                            {totalGapCount === 0 ? 'No Gaps Found' : `${totalGapCount} Gap${totalGapCount === 1 ? '' : 's'} Detected`}
                          </span>
                          <span className="doc-score-main">{efficiency}% Eff</span>
                        </div>
                      </div>

                      <div className="doc-kpi-grid">
                        <div className="doc-kpi-card">
                          <span className="doc-kpi-label">Total Gaps</span>
                          <span className={`doc-kpi-val ${totalGapCount > 0 ? 'low' : 'good'}`}>
                            {totalGapCount}
                          </span>
                        </div>
                        <div className="doc-kpi-card">
                          <span className="doc-kpi-label">Critical Severity</span>
                          <span className="doc-kpi-val low">{gapData?.critical_count ?? 0}</span>
                        </div>
                        <div className="doc-kpi-card">
                          <span className="doc-kpi-label">High / Moderate</span>
                          <span className="doc-kpi-val">
                            {(gapData?.high_count ?? 0) + (gapData?.moderate_count ?? 0)}
                          </span>
                        </div>
                        <div className="doc-kpi-card">
                          <span className="doc-kpi-label">Recurring Gaps</span>
                          <span className="doc-kpi-val">{gapData?.recurring_count ?? 0}</span>
                        </div>
                      </div>

                      {gapData?.weakest_dimensions?.length > 0 && (
                        <div className="doc-section">
                          <h2 className="doc-section-title">Weakest Skill Dimensions</h2>
                          <div className="doc-tags-row">
                            {gapData.weakest_dimensions.map((d, dIdx) => (
                              <span key={dIdx} className="doc-tag mistake">
                                {d.label}: {d.score}/10
                              </span>
                            ))}
                          </div>
                        </div>
                      )}
                    </>
                  )}

                  <div className="doc-section">
                    <h2 className="doc-section-title">
                      Detected Knowledge Gaps {page.chunkIndex > 0 ? '(Continued)' : ''}
                    </h2>
                    {gapLoading ? (
                      <p className="doc-muted">Analyzing knowledge gaps across session history…</p>
                    ) : page.gapChunk.length > 0 ? (
                      <div className="doc-card-list">
                        {page.gapChunk.map((g, gIdx) => {
                          const sevClass =
                            g.severity === 'Critical' ? 'low' : g.severity === 'High' ? 'mid' : 'info'
                          return (
                            <div key={gIdx} className="doc-card weakness">
                              <div className="doc-card-head">
                                <span className="doc-card-title">
                                  {g.topic} <span className="doc-cat">({g.category})</span>
                                </span>
                                <div className="doc-gap-badges">
                                  <span className={`doc-badge ${sevClass}`}>{g.severity}</span>
                                  <span className="doc-badge neutral">{g.gap_type}</span>
                                  {g.is_recurring && (
                                    <span className="doc-badge low">Recurring ({g.occurrences}x)</span>
                                  )}
                                  <span className="doc-badge low">{g.score}/10</span>
                                </div>
                              </div>

                              <p className="doc-paragraph">{g.diagnosis}</p>

                              {(g.missing_concepts?.length > 0 || g.mistakes?.length > 0 || g.weakest_criteria?.length > 0) && (
                                <div className="doc-tags-row">
                                  {g.weakest_criteria?.map((wc, i) => (
                                    <span key={`wc-${i}`} className="doc-tag crit">
                                      Low {wc.label}: {wc.score}/10
                                    </span>
                                  ))}
                                  {g.missing_concepts?.map((m, i) => (
                                    <span key={`m-${i}`} className="doc-tag missing">Missing: {m}</span>
                                  ))}
                                  {g.mistakes?.map((mk, i) => (
                                    <span key={`e-${i}`} className="doc-tag mistake">Mistake: {mk}</span>
                                  ))}
                                </div>
                              )}

                              {g.reference_files?.length > 0 && (
                                <p className="doc-ref-files">
                                  <strong>Inspect in your project:</strong> {g.reference_files.join(', ')}
                                </p>
                              )}

                              {/* How to Counter This Gap */}
                              <div className="doc-counter-box">
                                <div className="doc-counter-title">How to Counter This Gap</div>
                                <ul className="doc-list">
                                  {(g.how_to_counter || []).map((step, i) => (
                                    <li key={i}>{step}</li>
                                  ))}
                                </ul>
                              </div>

                              {/* How to Overcome This Gap */}
                              <div className="doc-overcome">
                                <div className="doc-overcome-title">How to Overcome &amp; Practice</div>
                                <ul className="doc-list">
                                  {(g.how_to_overcome || []).map((step, i) => (
                                    <li key={i}>{step}</li>
                                  ))}
                                </ul>
                                {g.practice_question && (
                                  <p className="doc-practice">
                                    <strong>Practice Question:</strong> {g.practice_question}
                                  </p>
                                )}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    ) : (
                      <div className="doc-card strength">
                        <div className="doc-card-head">
                          <span className="doc-card-title">All Concepts Mastered</span>
                          <span className="doc-badge good">&ge; 7.0/10</span>
                        </div>
                        <p className="doc-paragraph">
                          No knowledge gaps were detected in this session. Every evaluated concept met the mastery threshold.
                        </p>
                      </div>
                    )}
                  </div>

                  {page.isFirst && totalGapCount > 0 && onStartReviva && (
                    <div className="doc-reviva-callout required">
                      <div className="doc-reviva-text">
                        <strong>Ready to Close These Gaps?</strong>
                        <p>
                          Launch a targeted Re-Viva covering only these {totalGapCount} weak concept(s) with fresh questions from different angles.
                        </p>
                      </div>
                      <button
                        type="button"
                        className="doc-reviva-btn no-print"
                        onClick={() => onStartReviva(session_id, difficulty)}
                      >
                        Start Targeted Re-Viva →
                      </button>
                    </div>
                  )}
                </DocumentPage>
              )
            }

            if (page.type === 'overview') {
              return (
                <DocumentPage
                  key="overview"
                  pageNumber={pageNumber}
                  totalPages={totalPages}
                  projectTitle={projectTitle}
                  sessionId={session_id}
                  reportDate={reportDate}
                  modeLabel={modeLabel}
                >
                  <div className="doc-title-banner">
                    <div>
                      <h1 className="doc-title">
                        {isReviva ? 'Targeted Re-Viva Performance Report' : 'Formal Viva Examination Report'}
                      </h1>
                      <p className="doc-subtitle">
                        Comprehensive project-aware technical evaluation, skill profile, and remediation guide.
                      </p>
                    </div>
                    <div className="doc-grade-box">
                      <span className={`doc-grade-pill ${efficiency >= 70 ? 'good' : 'low'}`}>
                        {performanceGrade}
                      </span>
                      <span className="doc-score-main">{avg} / 10</span>
                    </div>
                  </div>

                  {/* Metadata Table */}
                  <table className="doc-meta-table">
                    <tbody>
                      <tr>
                        <th>Project Path</th>
                        <td>{project_path || 'Workspace'}</td>
                        <th>Session ID</th>
                        <td><code>{session_id}</code></td>
                      </tr>
                      <tr>
                        <th>Assessment Mode</th>
                        <td>{modeLabel}</td>
                        <th>Difficulty</th>
                        <td>{difficulty}</td>
                      </tr>
                      <tr>
                        <th>Examiner Provider</th>
                        <td>{providerUsed || 'Default'}</td>
                        <th>Evaluated On</th>
                        <td>{reportDate}</td>
                      </tr>
                    </tbody>
                  </table>

                  {/* KPI Summary */}
                  <div className="doc-kpi-grid">
                    <div className="doc-kpi-card">
                      <span className="doc-kpi-label">Questions Answered</span>
                      <span className="doc-kpi-val">
                        {answered}{total > answered ? ` / ${total}` : ''}
                      </span>
                    </div>
                    <div className="doc-kpi-card">
                      <span className="doc-kpi-label">Passed (&ge; 7.0)</span>
                      <span className="doc-kpi-val good">{correct}</span>
                    </div>
                    <div className="doc-kpi-card">
                      <span className="doc-kpi-label">Overall Efficiency</span>
                      <span className={`doc-kpi-val ${efficiency >= 70 ? 'good' : 'low'}`}>{efficiency}%</span>
                    </div>
                    <div className="doc-kpi-card">
                      <span className="doc-kpi-label">Weak Concepts</span>
                      <span className="doc-kpi-val low">{weakConceptsDetail.length || weak.length}</span>
                    </div>
                  </div>

                  {/* Executive Summary */}
                  <div className="doc-section">
                    <h2 className="doc-section-title">Executive Assessment Summary</h2>
                    <p className="doc-paragraph">{recommendation}</p>
                  </div>

                  {/* 5-Criterion Skill Profile */}
                  {Object.keys(criterionAverages).length > 0 && (
                    <div className="doc-section">
                      <h2 className="doc-section-title">5-Criterion Skill Profile</h2>
                      <table className="doc-table">
                        <thead>
                          <tr>
                            <th>Criterion</th>
                            <th>Weight</th>
                            <th>Score</th>
                            <th style={{ width: '42%' }}>Proficiency</th>
                          </tr>
                        </thead>
                        <tbody>
                          {SKILL_DIMENSIONS.map(({ key, label, weight }) => {
                            if (criterionAverages[key] === undefined) return null
                            const val = criterionAverages[key]
                            const pct = Math.max(0, Math.min(100, (val / 10) * 100))
                            const tone = val >= 7 ? 'good' : val >= 4 ? 'mid' : 'low'
                            return (
                              <tr key={key}>
                                <td>{label}</td>
                                <td>{weight}</td>
                                <td><strong>{val} / 10</strong></td>
                                <td>
                                  <div className="doc-bar-track">
                                    <div className={`doc-bar-fill ${tone}`} style={{ width: `${pct}%` }} />
                                  </div>
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Performance Tracking & Progress */}
                  {(progressComp?.previous_session_id || (history && history.total_sessions > 0)) && (
                    <div className="doc-section">
                      <div className="doc-section-head">
                        <h2 className="doc-section-title">Performance Tracking &amp; Progress</h2>
                        {history?.score_trend && history.score_trend !== 'none' && (
                          <span className={`doc-trend-pill ${history.score_trend}`}>
                            Trend: {history.score_trend}
                          </span>
                        )}
                      </div>

                      {progressComp?.previous_session_id && (
                        <p className="doc-paragraph">
                          Compared to previous session (<code>{progressComp.previous_session_id}</code>):{' '}
                          <strong className={progressComp.score_delta >= 0 ? 'doc-up' : 'doc-down'}>
                            {progressComp.score_delta >= 0 ? '+' : ''}
                            {progressComp.score_delta}/10
                          </strong>{' '}
                          ({progressComp.efficiency_delta >= 0 ? '+' : ''}
                          {progressComp.efficiency_delta}% efficiency).
                        </p>
                      )}

                      {history?.sessions?.length > 0 && (
                        <table className="doc-table">
                          <thead>
                            <tr>
                              <th>Attempt</th>
                              <th>Mode</th>
                              <th>Score</th>
                              <th>Efficiency</th>
                            </tr>
                          </thead>
                          <tbody>
                            {history.sessions.slice(-5).map((s, sIdx) => (
                              <tr key={s.session_id || sIdx} className={s.session_id === session_id ? 'doc-row-current' : ''}>
                                <td>#{sIdx + 1}{s.session_id === session_id ? ' (Current)' : ''}</td>
                                <td>{s.mode === 'reviva' ? 'Re-Viva' : 'Viva'}</td>
                                <td>{s.average_score} / 10</td>
                                <td>{s.efficiency_percent}%</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </div>
                  )}

                  {/* Re-Viva Notice */}
                  {weakConceptsDetail.length > 0 && (
                    <div className={`doc-reviva-callout ${reVivaRequired ? 'required' : 'optional'}`}>
                      <div className="doc-reviva-text">
                        <strong>{reVivaRequired ? 'Re-Viva Required (< 70% Efficiency)' : 'Optional Targeted Re-Viva'}</strong>
                        <p>{reVivaReason}</p>
                      </div>
                      {onStartReviva && (
                        <button
                          type="button"
                          className="doc-reviva-btn no-print"
                          onClick={() => onStartReviva(session_id, difficulty)}
                        >
                          Start Re-Viva →
                        </button>
                      )}
                    </div>
                  )}
                </DocumentPage>
              )
            }

            if (page.type === 'analysis') {
              return (
                <DocumentPage
                  key={`analysis-${page.chunkIndex}`}
                  pageNumber={pageNumber}
                  totalPages={totalPages}
                  projectTitle={projectTitle}
                  sessionId={session_id}
                  reportDate={reportDate}
                  modeLabel={modeLabel}
                >
                  {page.includeStrengths && (
                    <div className="doc-section">
                      <h2 className="doc-section-title">Strengths Analysis</h2>
                      {strengthsAnalysis.length > 0 ? (
                        <div className="doc-card-list">
                          {strengthsAnalysis.map((item, sIdx) => (
                            <div key={sIdx} className="doc-card strength">
                              <div className="doc-card-head">
                                <span className="doc-card-title">{item.topic}</span>
                                <span className="doc-badge good">{item.score}/10</span>
                              </div>
                              <p className="doc-paragraph">{item.evidence}</p>
                            </div>
                          ))}
                        </div>
                      ) : strong.length > 0 ? (
                        <ul className="doc-list">
                          {strong.map((t, i) => (
                            <li key={i}>{t}</li>
                          ))}
                        </ul>
                      ) : (
                        <p className="doc-muted">
                          No concepts met the &ge; 7.0/10 mastery threshold in this session yet.
                        </p>
                      )}
                    </div>
                  )}

                  <div className="doc-section">
                    <h2 className="doc-section-title">
                      Weaknesses Analysis &amp; How to Overcome
                      {page.chunkIndex > 0 ? ' (Continued)' : ''}
                    </h2>
                    {page.weakChunk.length > 0 ? (
                      <div className="doc-card-list">
                        {page.weakChunk.map((w, wIdx) => (
                          <div key={wIdx} className="doc-card weakness">
                            <div className="doc-card-head">
                              <span className="doc-card-title">
                                {w.topic} <span className="doc-cat">({w.category})</span>
                              </span>
                              <span className={`doc-badge ${w.score >= 4 ? 'mid' : 'low'}`}>{w.score}/10</span>
                            </div>
                            <p className="doc-paragraph">{w.weakness_analysis}</p>

                            {(w.missing_concepts?.length > 0 || w.mistakes?.length > 0) && (
                              <div className="doc-tags-row">
                                {w.missing_concepts?.map((m, i) => (
                                  <span key={`m-${i}`} className="doc-tag missing">Missing: {m}</span>
                                ))}
                                {w.mistakes?.map((mk, i) => (
                                  <span key={`e-${i}`} className="doc-tag mistake">Mistake: {mk}</span>
                                ))}
                              </div>
                            )}

                            <div className="doc-overcome">
                              <div className="doc-overcome-title">How to Overcome This Weakness</div>
                              <ul className="doc-list">
                                {(w.how_to_overcome || []).map((step, i) => (
                                  <li key={i}>{step}</li>
                                ))}
                              </ul>
                              {w.practice_focus && (
                                <p className="doc-practice">
                                  <strong>Practice Self-Check:</strong> {w.practice_focus}
                                </p>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : weak.length > 0 ? (
                      <ul className="doc-list">
                        {weak.map((t, i) => (
                          <li key={i}>{t}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="doc-muted">
                        No weaknesses identified—all answered concepts scored 7.0/10 or higher.
                      </p>
                    )}
                  </div>

                  {page.includeSuggestions && suggestions.length > 0 && (
                    <div className="doc-section">
                      <h2 className="doc-section-title">Overall Study Recommendations</h2>
                      <ul className="doc-list">
                        {suggestions.map((s, i) => (
                          <li key={i}>{s}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </DocumentPage>
              )
            }

            return (
              <DocumentPage
                key={`qa-${page.startIndex}`}
                pageNumber={pageNumber}
                totalPages={totalPages}
                projectTitle={projectTitle}
                sessionId={session_id}
                reportDate={reportDate}
                modeLabel={modeLabel}
              >
                <div className="doc-section">
                  <h2 className="doc-section-title">
                    Question &amp; Answer Breakdown {page.startIndex > 0 ? '(Continued)' : ''}
                  </h2>
                  <div className="doc-card-list">
                    {page.qaChunk.map((item, qIdx) => {
                      const displayScore = item.overallScore ?? item.score ?? 0
                      const hasPhase2Criteria = Boolean(item.criteria?.technicalCorrectness)
                      return (
                        <div key={qIdx} className="doc-card">
                          <div className="doc-card-head">
                            <span className="doc-qa-meta">
                              {item.topic || item.symbol_name || item.file_path || 'Project Question'}
                              {item.category ? ` · ${item.category}` : ''}
                            </span>
                            <span className={`doc-badge ${displayScore >= 7 ? 'good' : displayScore >= 4 ? 'mid' : 'low'}`}>
                              {displayScore}/10 · {item.verdict}
                            </span>
                          </div>
                          <p className="doc-qa-q">Q{page.startIndex + qIdx + 1}: {item.question}</p>
                          <p className="doc-paragraph">
                            <strong>Student Answer:</strong> {item.student_answer}
                          </p>
                          {hasPhase2Criteria ? (
                            <EvaluationBreakdown evaluation={item} compact />
                          ) : (
                            <>
                              {item.feedback && (
                                <p className="doc-paragraph"><strong>Feedback:</strong> {item.feedback}</p>
                              )}
                              {item.ideal_answer && (
                                <p className="doc-paragraph"><strong>Ideal Answer:</strong> {item.ideal_answer}</p>
                              )}
                            </>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>
              </DocumentPage>
            )
          })}
        </div>
      </div>
    </div>
  )
}
