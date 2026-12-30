import { useState, useRef, useEffect } from 'react'
import './ExplorerSidebar.css'

function ChevronIcon({ expanded }) {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 16 16"
      fill="none"
      className={`tree-chevron ${expanded ? 'expanded' : ''}`}
    >
      <path
        d="M6 4l4 4-4 4"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function FolderIcon({ name, expanded }) {
  const lower = name.toLowerCase()
  let badgeColor = null
  let badgeType = null

  if (lower === 'src') {
    badgeColor = '#d97745'
    badgeType = 'code'
  } else if (lower === 'components') {
    badgeColor = '#4caf50'
    badgeType = 'code'
  } else if (lower === 'node_modules') {
    badgeColor = '#4caf50'
    badgeType = 'dot'
  } else if (lower === 'dist' || lower === 'build') {
    badgeColor = '#9b6bdf'
    badgeType = 'ring'
  } else if (lower === 'utils' || lower === 'lib' || lower === 'helpers') {
    badgeColor = '#51c3f4'
    badgeType = 'dot'
  }

  return (
    <span className="tree-icon-wrap">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
        {expanded ? (
          <path
            d="M3 6a2 2 0 0 1 2-2h4.5l2 2H19a2 2 0 0 1 2 2v1H5.5L3 18V6z"
            stroke="#909090"
            strokeWidth="1.5"
            strokeLinejoin="round"
            fill="none"
          />
        ) : (
          <path
            d="M3 6a2 2 0 0 1 2-2h4.5l2 2H19a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6z"
            stroke="#909090"
            strokeWidth="1.5"
            strokeLinejoin="round"
            fill="none"
          />
        )}
        {expanded && (
          <path
            d="M3 18l2.5-9H22l-2.3 9H3z"
            stroke="#909090"
            strokeWidth="1.5"
            strokeLinejoin="round"
            fill="#181818"
          />
        )}
        {badgeType === 'dot' && (
          <circle cx="17.5" cy="17.5" r="3.2" fill={badgeColor} stroke="#181818" strokeWidth="1" />
        )}
        {badgeType === 'ring' && (
          <circle cx="17.5" cy="17.5" r="2.8" fill="#181818" stroke={badgeColor} strokeWidth="1.8" />
        )}
        {badgeType === 'code' && (
          <g>
            <rect x="11" y="13" width="11" height="8" rx="1.5" fill="#181818" />
            <text x="16.5" y="19.5" textAnchor="middle" fontSize="6.5" fontWeight="700" fill={badgeColor} fontFamily="monospace">
              {'</>'}
            </text>
          </g>
        )}
      </svg>
    </span>
  )
}

export function FileIcon({ name }) {
  const lower = name.toLowerCase()
  const ext = lower.split('.').pop()

  if (lower === 'vite.config.js' || lower === 'vite.config.ts') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <path d="M12 21L3 5l9 3 9-3-9 16z" stroke="#bd34fe" strokeWidth="1.6" strokeLinejoin="round" fill="none" />
          <path d="M13 4l-3 7h4l-2 6 5-8h-4l2-5z" fill="#ffd62e" />
        </svg>
      </span>
    )
  }

  if (lower === 'package.json' || lower === 'package-lock.json') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <polygon
            points="12,2 20.5,7 20.5,17 12,22 3.5,17 3.5,7"
            stroke="#6cc24a"
            strokeWidth="1.6"
            fill="none"
          />
          <text x="12" y="14.5" textAnchor="middle" fontSize="7" fontWeight="700" fill="#6cc24a" fontFamily="sans-serif">
            JS
          </text>
        </svg>
      </span>
    )
  }

  if (ext === 'css' || ext === 'scss') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <text x="12" y="16" textAnchor="middle" fontSize="13" fontWeight="600" fill="#42a5f5" fontFamily="monospace">
            {'{ }'}
          </text>
        </svg>
      </span>
    )
  }

  if (ext === 'jsx' || ext === 'tsx') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="12" r="2" fill="#51c3f4" />
          <ellipse cx="12" cy="12" rx="9.5" ry="3.8" stroke="#51c3f4" strokeWidth="1.3" />
          <ellipse cx="12" cy="12" rx="9.5" ry="3.8" stroke="#51c3f4" strokeWidth="1.3" transform="rotate(60 12 12)" />
          <ellipse cx="12" cy="12" rx="9.5" ry="3.8" stroke="#51c3f4" strokeWidth="1.3" transform="rotate(120 12 12)" />
        </svg>
      </span>
    )
  }

  if (ext === 'js' || ext === 'mjs' || ext === 'cjs') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <rect x="3" y="3" width="18" height="18" rx="3" stroke="#f0db4f" strokeWidth="1.5" fill="none" />
          <text x="12" y="16" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#f0db4f" fontFamily="sans-serif">
            JS
          </text>
        </svg>
      </span>
    )
  }

  if (ext === 'ts') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <rect x="3" y="3" width="18" height="18" rx="3" stroke="#3178c6" strokeWidth="1.5" fill="none" />
          <text x="12" y="16" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#3178c6" fontFamily="sans-serif">
            TS
          </text>
        </svg>
      </span>
    )
  }

  if (ext === 'html' || ext === 'htm') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <text x="12" y="16" textAnchor="middle" fontSize="11.5" fontWeight="700" fill="#e46d3a" fontFamily="monospace">
            {'</>'}
          </text>
        </svg>
      </span>
    )
  }

  if (ext === 'json') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <text x="12" y="16" textAnchor="middle" fontSize="13" fontWeight="600" fill="#cbcb41" fontFamily="monospace">
            {'{ }'}
          </text>
        </svg>
      </span>
    )
  }

  if (ext === 'md' || ext === 'txt') {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" stroke="#85a6c8" strokeWidth="1.5" fill="none" />
          <polyline points="14,2 14,8 20,8" stroke="#85a6c8" strokeWidth="1.5" fill="none" />
        </svg>
      </span>
    )
  }

  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'ico', 'avif', 'svg'].includes(ext)) {
    return (
      <span className="tree-icon-wrap">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
          <rect x="3" y="4" width="18" height="16" rx="2" stroke="#a074c4" strokeWidth="1.5" fill="none" />
          <circle cx="8.5" cy="9.5" r="1.5" fill="#a074c4" />
          <path d="M21 16l-5-5-4 4-3-3-6 6" stroke="#a074c4" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </span>
    )
  }

  return (
    <span className="tree-icon-wrap">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" stroke="#858585" strokeWidth="1.5" fill="none" />
        <polyline points="14,2 14,8 20,8" stroke="#858585" strokeWidth="1.5" fill="none" />
      </svg>
    </span>
  )
}

function TreeNode({
  node,
  depth,
  expandedMap,
  onToggleDir,
  onSelectFile,
  selectedFileId,
}) {
  const isDir = node.kind === 'directory'
  const isExpanded = !!expandedMap[node.id]
  const isSelected = !isDir && selectedFileId === node.id
  const paddingLeft = 10 + depth * 14

  return (
    <>
      <div
        className={`tree-row ${isSelected ? 'selected' : ''}`}
        style={{ paddingLeft }}
        onClick={() => {
          if (isDir) {
            onToggleDir(node)
          } else {
            onSelectFile(node)
          }
        }}
        title={node.path}
      >
        {/* Indent guide lines */}
        {depth > 0 && (
          <div className="indent-guides">
            {Array.from({ length: depth }).map((_, idx) => (
              <span
                key={idx}
                className="indent-guide"
                style={{ left: 16 + idx * 14 }}
              />
            ))}
          </div>
        )}

        {isDir ? (
          <>
            <ChevronIcon expanded={isExpanded} />
            {depth > 0 && <FolderIcon name={node.name} expanded={isExpanded} />}
            <span className={`tree-label ${depth === 0 ? 'root-label' : ''}`}>
              {node.name}
            </span>
          </>
        ) : (
          <>
            <span className="tree-chevron-spacer" />
            <FileIcon name={node.name} />
            <span className="tree-label">{node.name}</span>
          </>
        )}
      </div>

      {isDir && isExpanded && node.children && (
        <div className="tree-children">
          {node.children.length === 0 ? (
            <div className="tree-empty-dir" style={{ paddingLeft: paddingLeft + 24 }}>
              Empty folder
            </div>
          ) : (
            node.children.map((child) => (
              <TreeNode
                key={child.id}
                node={child}
                depth={depth + 1}
                expandedMap={expandedMap}
                onToggleDir={onToggleDir}
                onSelectFile={onSelectFile}
                selectedFileId={selectedFileId}
              />
            ))
          )}
        </div>
      )}
    </>
  )
}

export default function ExplorerSidebar({
  width,
  onDragStart,
  workspaceTree,
  expandedMap,
  onToggleDir,
  onSelectFile,
  selectedFileId,
  onOpenFolder,
  onCollapseAll,
  onCloseFolder,
}) {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuRef = useRef(null)

  useEffect(() => {
    const handleOutside = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [])

  return (
    <aside className="explorer-sidebar" style={{ width }}>
      <div className="explorer-header">
        <span className="explorer-title">Explorer</span>
        <div className="explorer-actions" ref={menuRef}>
          <button
            className="explorer-more-btn"
            onClick={() => setMenuOpen((v) => !v)}
            title="More Actions..."
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor">
              <circle cx="5" cy="12" r="1.7" />
              <circle cx="12" cy="12" r="1.7" />
              <circle cx="19" cy="12" r="1.7" />
            </svg>
          </button>

          {menuOpen && (
            <div className="explorer-menu">
              <button
                className="explorer-menu-item"
                onClick={() => {
                  setMenuOpen(false)
                  onOpenFolder()
                }}
              >
                Open Folder...
              </button>
              {workspaceTree && (
                <>
                  <button
                    className="explorer-menu-item"
                    onClick={() => {
                      setMenuOpen(false)
                      onCollapseAll()
                    }}
                  >
                    Collapse Folders
                  </button>
                  <button
                    className="explorer-menu-item danger"
                    onClick={() => {
                      setMenuOpen(false)
                      onCloseFolder()
                    }}
                  >
                    Close Folder
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="explorer-body">
        {workspaceTree ? (
          <div className="explorer-tree">
            <TreeNode
              node={workspaceTree}
              depth={0}
              expandedMap={expandedMap}
              onToggleDir={onToggleDir}
              onSelectFile={onSelectFile}
              selectedFileId={selectedFileId}
            />
          </div>
        ) : (
          <div className="explorer-empty">
            <p className="explorer-empty-text">You have not yet opened a folder.</p>
            <button className="explorer-open-btn" onClick={onOpenFolder}>
              Open Folder
            </button>
          </div>
        )}
      </div>

      <div
        className="explorer-resize-handle"
        onMouseDown={onDragStart}
        title="Drag to resize"
      />
    </aside>
  )
}
