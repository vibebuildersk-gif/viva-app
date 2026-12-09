import { useState, useEffect, useRef } from 'react'
import './CloneQuickInput.css'

export default function CloneQuickInput({
  isOpen,
  isCloning,
  error,
  onClose,
  onSubmitClone,
}) {
  const [url, setUrl] = useState('')
  const inputRef = useRef(null)

  useEffect(() => {
    if (isOpen) {
      setUrl('')
      setTimeout(() => inputRef.current?.focus(), 20)
    }
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && !isCloning) {
        onClose()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isOpen, isCloning, onClose])

  if (!isOpen) return null

  const handleSubmit = (e) => {
    e?.preventDefault()
    if (!url.trim() || isCloning) return
    onSubmitClone(url.trim())
  }

  return (
    <div className="clone-backdrop" onClick={() => !isCloning && onClose()}>
      <div className="clone-palette" onClick={(e) => e.stopPropagation()}>
        <form onSubmit={handleSubmit} className="clone-input-wrap">
          <input
            ref={inputRef}
            type="text"
            className="clone-url-input"
            placeholder="Provide repository URL or pick a repository source."
            value={url}
            onChange={(e) => onUrlChange(e, setUrl)}
            disabled={isCloning}
          />
        </form>

        {error && <div className="clone-error">{error}</div>}

        <div className="clone-options">
          {isCloning ? (
            <div className="clone-status-row">
              <span className="clone-spinner" />
              <span>Cloning repository to Desktop…</span>
            </div>
          ) : (
            <button
              type="button"
              className="clone-option-row"
              onClick={handleSubmit}
              disabled={!url.trim()}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                <circle cx="6" cy="6" r="2.5" />
                <circle cx="18" cy="6" r="2.5" />
                <circle cx="6" cy="18" r="2.5" />
                <line x1="6" y1="8.5" x2="6" y2="15.5" />
                <path d="M18 8.5c0 4-3 5.5-6 5.5" strokeLinecap="round" />
              </svg>
              <span>
                {url.trim()
                  ? `Clone from URL: ${url.trim()}`
                  : 'Paste a GitHub URL above and press Enter'}
              </span>
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

function onUrlChange(e, setUrl) {
  setUrl(e.target.value)
}
