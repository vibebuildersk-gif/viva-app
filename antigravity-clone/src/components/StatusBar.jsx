import './StatusBar.css'

export default function StatusBar() {
  return (
    <div className="status-bar">
      <div className="status-left">
        <button className="status-item status-remote" title="Remote connection">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none">
            <path d="M9 19c-5 1.5-5-2.5-7-3m14 6v-3.87a3.37 3.37 0 0 0-.94-2.61c3.14-.35 6.44-1.54 6.44-7A5.44 5.44 0 0 0 20 4.77 5.07 5.07 0 0 0 19.91 1S18.73.65 16 2.48a13.38 13.38 0 0 0-7 0C6.27.65 5.09 1 5.09 1A5.07 5.07 0 0 0 5 4.77a5.44 5.44 0 0 0-1.5 3.78c0 5.42 3.3 6.61 6.44 7A3.37 3.37 0 0 0 9 18.13V22" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
        </button>
      </div>
      <div className="status-right">
        <button className="status-item">lab Settings</button>
        <button className="status-item status-brand">
          <svg width="11" height="11" viewBox="0 0 100 100" fill="none" style={{marginRight: '4px'}}>
            <path d="M50 8 L92 85 L8 85 Z" fill="none" stroke="currentColor" strokeWidth="8" strokeLinejoin="round"/>
            <path d="M50 32 L72 75 L28 75 Z" fill="currentColor" opacity="0"/>
            <line x1="34" y1="66" x2="66" y2="66" stroke="currentColor" strokeWidth="8" strokeLinecap="round"/>
          </svg>
          Antigravity
        </button>
      </div>
    </div>
  )
}
