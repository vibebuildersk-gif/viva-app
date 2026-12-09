import './WelcomePanel.css'

export function AntigravityMark({ size = 56, className = '' }) {
  return (
    <svg width={size} height={size} viewBox="0 0 100 100" fill="currentColor" className={className}>
      <path d="M50 16 C38 16, 34 32, 27 56 C22 72, 18 81, 15 84 C14 85.5, 16 86.5, 19 86 C24 85, 29 77, 34 66 C39 54, 43 46, 50 46 C57 46, 61 54, 66 66 C71 77, 76 85, 81 86 C84 86.5, 86 85.5, 85 84 C82 81, 78 72, 73 56 C66 32, 62 16, 50 16 Z" />
    </svg>
  )
}

export default function WelcomePanel({ onOpenFolder, onCloneRepo }) {
  return (
    <div className="welcome-panel">
      <div className="welcome-content">
        <div className="welcome-hero">
          <div className="welcome-logo-wrap">
            <AntigravityMark size={58} />
          </div>
          <h1 className="welcome-title">Antigravity IDE</h1>
        </div>

        <div className="action-buttons">
          <button className="btn-open-folder" onClick={onOpenFolder}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
              <path
                d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinejoin="round"
                fill="none"
              />
            </svg>
            <span>Open Folder</span>
          </button>

          <button className="btn-clone" onClick={onCloneRepo}>
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
              <rect x="9" y="9" width="11" height="11" rx="2" stroke="currentColor" strokeWidth="1.7" />
              <path
                d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"
                stroke="currentColor"
                strokeWidth="1.7"
                strokeLinecap="round"
              />
            </svg>
            <span>Clone Repository</span>
          </button>
        </div>
      </div>
    </div>
  )
}
