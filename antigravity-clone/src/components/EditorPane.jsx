import { FileIcon } from './ExplorerSidebar'
import './EditorPane.css'

export default function EditorPane({
  tabs,
  activeTabId,
  onSelectTab,
  onCloseTab,
}) {
  const activeTab = tabs.find((t) => t.id === activeTabId)
  if (!activeTab) return null

  const lines = (activeTab.content ?? '').split('\n')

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
        {activeTab.path.split('/').map((part, i, arr) => (
          <span key={i} className="breadcrumb-seg">
            <span className={i === arr.length - 1 ? 'breadcrumb-current' : ''}>{part}</span>
            {i < arr.length - 1 && <span className="breadcrumb-sep">›</span>}
          </span>
        ))}
      </div>

      {/* Code view */}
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
    </div>
  )
}
