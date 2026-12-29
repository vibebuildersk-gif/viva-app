import { useState, useRef, useEffect } from 'react'
import { AntigravityMark } from './WelcomePanel'
import './TitleBar.css'

const menuItems = ['File', 'Edit', 'Selection', 'View', 'Go', 'Run', 'Terminal', 'Help']

export default function TitleBar({
  hasWorkspace = false,
  onOpenFolder,
  onCloneRepo,
  onCloseFolder,
}) {
  const [openMenu, setOpenMenu] = useState(null)
  const menuRef = useRef(null)

  useEffect(() => {
    const handleOutside = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setOpenMenu(null)
      }
    }
    const handleEsc = (e) => {
      if (e.key === 'Escape') setOpenMenu(null)
    }
    document.addEventListener('mousedown', handleOutside)
    window.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      window.removeEventListener('keydown', handleEsc)
    }
  }, [])

  return (
    <div className="titlebar">
      {/* Left: logo + menu */}
      <div className="titlebar-left" ref={menuRef}>
        <div className="titlebar-logo">
          <AntigravityMark size={18} />
        </div>
        <nav className="titlebar-menu">
          {menuItems.map((item) => (
            <div key={item} className="menu-item-wrap">
              <button
                className={`menu-item ${openMenu === item ? 'open' : ''}`}
                onClick={() => setOpenMenu((prev) => (prev === item ? null : item))}
                onMouseEnter={() => {
                  if (openMenu && openMenu !== item) setOpenMenu(item)
                }}
              >
                {item}
              </button>

              {openMenu === 'File' && item === 'File' && (
                <div className="titlebar-dropdown">
                  <button
                    className="dropdown-item"
                    onClick={() => {
                      setOpenMenu(null)
                      onOpenFolder?.()
                    }}
                  >
                    <span>Open Folder...</span>
                    <span className="dropdown-shortcut">Ctrl+K Ctrl+O</span>
                  </button>
                  <button
                    className="dropdown-item"
                    onClick={() => {
                      setOpenMenu(null)
                      onCloneRepo?.()
                    }}
                  >
                    <span>Clone Repository...</span>
                  </button>
                  <div className="dropdown-divider" />
                  <button
                    className={`dropdown-item ${!hasWorkspace ? 'disabled' : ''}`}
                    disabled={!hasWorkspace}
                    onClick={() => {
                      setOpenMenu(null)
                      onCloseFolder?.()
                    }}
                  >
                    <span>Close Folder</span>
                    <span className="dropdown-shortcut">Ctrl+K F</span>
                  </button>
                </div>
              )}
            </div>
          ))}
        </nav>
      </div>

      {/* Center: title */}
      <div className="titlebar-center">
        <span className="titlebar-title">Antigravity IDE</span>
      </div>

      {/* Right: Settings + 3-dots + plus */}
      <div className="titlebar-right">
        <button className="settings-btn" title="Settings">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
            <circle cx="12" cy="12" r="3"/>
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
          </svg>
          <span>Settings</span>
        </button>

        <div className="titlebar-divider" />

        <button className="icon-btn" title="More options">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor">
            <circle cx="12" cy="5" r="1.8"/>
            <circle cx="12" cy="12" r="1.8"/>
            <circle cx="12" cy="19" r="1.8"/>
          </svg>
        </button>

        <button className="icon-btn plus-btn" title="New">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
            <line x1="12" y1="5" x2="12" y2="19"/>
            <line x1="5" y1="12" x2="19" y2="12"/>
          </svg>
        </button>
      </div>
    </div>
  )
}
