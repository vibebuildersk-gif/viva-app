import { useState } from 'react'
import { FileIcon } from './ExplorerSidebar'
import './EditorPane.css'

function formatFileSize(bytes) {
  if (!bytes && bytes !== 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export default function EditorPane({
  tabs,
  activeTabId,
  onSelectTab,
  onCloseTab,
  onOpenFolder,
}) {
  const [dimensionsMap, setDimensionsMap] = useState({})
  const [showSvgCode, setShowSvgCode] = useState(false)

  const activeTab = tabs.find((t) => t.id === activeTabId)
  if (!activeTab) return null

  const isImageTab = activeTab.kind === 'image' && Boolean(activeTab.dataUrl)
  const isSvg = activeTab.name?.toLowerCase().endsWith('.svg') && Boolean(activeTab.content)
  const isUncachedTab = activeTab.kind === 'uncached'
  const lines = (activeTab.content ?? '').split('\n')
  const dims = dimensionsMap[activeTab.id]

  return (
    <div className="editor-pane">
      {/* Tab bar */}
      <div className="editor-tabs">
        {tabs.map((tab) => {
          const isActive = tab.id === activeTabId
          return (
            <div
              key={tab.id}
              className={`editor-tab ${isActive ? 'active' : ''}`}
              onClick={() => onSelectTab(tab.id)}
              title={tab.path}
            >
              <FileIcon name={tab.name} />
              <span className="editor-tab-name">{tab.name}</span>
              <button
                className="editor-tab-close"
                onClick={(e) => {
                  e.stopPropagation()
                  onCloseTab(tab.id)
                }}
                title="Close"
              >
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </svg>
              </button>
            </div>
          )
        })}
      </div>

      {/* Breadcrumb */}
      <div className="editor-breadcrumb">
        <div className="breadcrumb-path">
          {activeTab.path.split('/').map((part, i, arr) => (
            <span key={i} className="breadcrumb-seg">
              <span className={i === arr.length - 1 ? 'breadcrumb-current' : ''}>{part}</span>
              {i < arr.length - 1 && <span className="breadcrumb-sep">›</span>}
            </span>
          ))}
        </div>
        {isImageTab && isSvg && (
          <button
            type="button"
            className="editor-svg-toggle"
            onClick={() => setShowSvgCode((v) => !v)}
          >
            {showSvgCode ? 'View Image' : 'View SVG Source'}
          </button>
        )}
      </div>

      {/* Content view */}
      {isUncachedTab ? (
        <div className="editor-empty-notice">
          <p className="editor-empty-title">File access was reset after page reload</p>
          <p className="editor-empty-sub">
            Re-select <strong>{activeTab.path.split('/')[0]}</strong> once to view uncached files like <code>{activeTab.name}</code>.
          </p>
          {onOpenFolder && (
            <button type="button" className="editor-restore-btn" onClick={onOpenFolder}>
              Open Folder
            </button>
          )}
        </div>
      ) : isImageTab && !(isSvg && showSvgCode) ? (
        <div className="editor-image-viewport">
          <div className="editor-image-frame">
            <img
              src={activeTab.dataUrl}
              alt={activeTab.name}
              className="editor-image-preview"
              onLoad={(e) => {
                const img = e.currentTarget
                setDimensionsMap((prev) => ({
                  ...prev,
                  [activeTab.id]: `${img.naturalWidth} × ${img.naturalHeight}`,
                }))
              }}
            />
          </div>
          <div className="editor-image-meta">
            <span>{activeTab.name}</span>
            {dims && <span>{dims}</span>}
            {activeTab.size != null && <span>{formatFileSize(activeTab.size)}</span>}
          </div>
        </div>
      ) : (
        <div className="editor-code-scroll">
          <div className="editor-code-inner">
            <div className="editor-gutter" aria-hidden="true">
              {lines.map((_, idx) => (
                <div key={idx} className="gutter-line">
                  {idx + 1}
                </div>
              ))}
            </div>
            <pre className="editor-code-content">
              {lines.map((line, idx) => (
                <div key={idx} className="code-line">
                  {line || ' '}
                </div>
              ))}
            </pre>
          </div>
        </div>
      )}
    </div>
  )
}
