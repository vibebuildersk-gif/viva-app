import { useState, useCallback, useRef, useEffect } from 'react'
import TitleBar from './components/TitleBar'
import ActivityBar from './components/ActivityBar'
import ExplorerSidebar from './components/ExplorerSidebar'
import WelcomePanel, { AntigravityMark } from './components/WelcomePanel'
import EditorPane from './components/EditorPane'
import ReportPane from './components/ReportPane'
import ChatPanel from './components/ChatPanel'
import CloneQuickInput from './components/CloneQuickInput'
import {
  pickDirectoryNative,
  readDirectoryChildren,
  buildTreeFromFileList,
  readFileData,
  collectSourceFilesForIndexing,
  saveDirectoryHandle,
  loadDirectoryHandle,
  clearDirectoryHandle,
  ensureDirectoryPermission,
  resolveNodeHandle,
  rehydrateTreeHandles,
} from './utils/fileSystem'
import {
  cloneRepository,
  fetchWorkspaceChildren,
  fetchWorkspaceFile,
  fetchWorkspaceTree,
  startSessionWithFiles,
  startSessionWithPath,
} from './utils/api'
import './App.css'

const MIN_CHAT_WIDTH = 240
const MAX_CHAT_WIDTH = 680
const DEFAULT_CHAT_WIDTH = 340

const MIN_SIDEBAR_WIDTH = 180
const MAX_SIDEBAR_WIDTH = 480
const DEFAULT_SIDEBAR_WIDTH = 240

const WORKSPACE_STORAGE_KEY = 'viva_active_workspace_v1'

function attachChildrenToNode(node, targetId, children) {
  if (node.id === targetId) {
    return { ...node, children, loaded: true }
  }
  if (!node.children) return node
  return {
    ...node,
    children: node.children.map((child) =>
      child.kind === 'directory' ? attachChildrenToNode(child, targetId, children) : child
    ),
  }
}

/**
 * Strip non-serializable File/Handle objects for localStorage persistence,
 * keeping tree structure and cached text for small files.
 */
function serializeTree(node, fileCache) {
  const base = {
    id: node.id,
    name: node.name,
    path: node.path,
    kind: node.kind,
    loaded: !!node.loaded,
    isBackendNode: !!node.isBackendNode,
  }
  if (node.kind === 'file' && fileCache && fileCache[node.path] !== undefined) {
    base.cachedContent = fileCache[node.path]
  }
  if (node.kind === 'directory' && Array.isArray(node.children)) {
    base.children = node.children.map((c) => serializeTree(c, fileCache))
  } else if (node.kind === 'directory') {
    base.children = null
  }
  return base
}

function loadSavedWorkspace() {
  try {
    const raw = localStorage.getItem(WORKSPACE_STORAGE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export default function App() {
  const saved = useRef(loadSavedWorkspace())

  const [chatWidth, setChatWidth] = useState(DEFAULT_CHAT_WIDTH)
  const [sidebarWidth, setSidebarWidth] = useState(DEFAULT_SIDEBAR_WIDTH)
  const [activeView, setActiveView] = useState('explorer')
  const [sidebarOpen, setSidebarOpen] = useState(() => !!saved.current?.workspaceTree)

  const [workspaceTree, setWorkspaceTree] = useState(() => saved.current?.workspaceTree || null)
  const [expandedMap, setExpandedMap] = useState(() => saved.current?.expandedMap || {})
  const [openTabs, setOpenTabs] = useState([])
  const [activeTabId, setActiveTabId] = useState(null)

  const [sessionInfo, setSessionInfo] = useState(() => saved.current?.sessionInfo || null)
  const [indexingState, setIndexingState] = useState({ loading: false, error: '' })
  const [vivaReport, setVivaReport] = useState(null)
  const [reportTab, setReportTab] = useState('report')
  const [revivaRequest, setRevivaRequest] = useState(null)

  // Clone Repository state
  const [cloneModalOpen, setCloneModalOpen] = useState(false)
  const [isCloning, setIsCloning] = useState(false)
  const [cloneError, setCloneError] = useState('')
  const [clonedPrompt, setClonedPrompt] = useState(null)

  const folderInputRef = useRef(null)
  const fileCacheRef = useRef(saved.current?.fileCache || {})
  const rootHandleRef = useRef(null)
  const recoveryAttemptedRef = useRef(false)

  // Load persisted IndexedDB directory handle after page reload / HMR
  useEffect(() => {
    if (!workspaceTree || workspaceTree.isBackendNode) return
    let cancelled = false
    const restoreHandle = async () => {
      const dirHandle = await loadDirectoryHandle()
      if (cancelled || !dirHandle) return
      rootHandleRef.current = dirHandle
      const alreadyGranted = await ensureDirectoryPermission(dirHandle, false)
      if (!cancelled && alreadyGranted) {
        const hydrated = await rehydrateTreeHandles(workspaceTree, dirHandle)
        if (!cancelled) {
          setWorkspaceTree(hydrated)
        }
      }
    }
    restoreHandle()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Persist open workspace so refreshes/HMR never close the opened folder
  useEffect(() => {
    try {
      if (!workspaceTree) {
        localStorage.removeItem(WORKSPACE_STORAGE_KEY)
        return
      }
      const payload = {
        workspaceTree: serializeTree(workspaceTree, fileCacheRef.current),
        expandedMap,
        sessionInfo,
      }
      localStorage.setItem(WORKSPACE_STORAGE_KEY, JSON.stringify(payload))
    } catch {
      // Ignore quota errors on very large trees
    }
  }, [workspaceTree, expandedMap, sessionInfo])

  // If workspaceTree was restored from localStorage without an active sessionInfo,
  // automatically re-index it once in the background so Ask AI / Viva Mode work immediately.
  useEffect(() => {
    if (!workspaceTree || sessionInfo || indexingState.loading || recoveryAttemptedRef.current) return
    recoveryAttemptedRef.current = true

    let cancelled = false
    const recoverSession = async () => {
      setIndexingState({ loading: true, error: '' })
      try {
        let session = null
        if (workspaceTree.isBackendNode) {
          session = await startSessionWithPath(workspaceTree.path)
        } else {
          const prefix = `${workspaceTree.name}/`
          const cachedEntries = Object.entries(fileCacheRef.current || {})
          if (cachedEntries.length > 0) {
            const files = cachedEntries.map(([fullPath, content]) => ({
              path: fullPath.startsWith(prefix) ? fullPath.slice(prefix.length) : fullPath,
              content,
            }))
            session = await startSessionWithFiles(workspaceTree.name, files)
          }
        }
        if (!cancelled && session) {
          setSessionInfo(session)
        }
        if (!cancelled) {
          setIndexingState({ loading: false, error: '' })
        }
      } catch (err) {
        if (!cancelled) {
          setIndexingState({ loading: false, error: `Indexing failed: ${err.message}` })
        }
      }
    }

    recoverSession()
    return () => {
      cancelled = true
    }
  }, [workspaceTree, sessionInfo, indexingState.loading])

  const handleChatDragStart = useCallback(
    (e) => {
      e.preventDefault()
      const startX = e.clientX
      const startW = chatWidth

      const onMove = (ev) => {
        const delta = startX - ev.clientX
        setChatWidth(Math.min(MAX_CHAT_WIDTH, Math.max(MIN_CHAT_WIDTH, startW + delta)))
      }
      const onUp = () => {
        window.removeEventListener('mousemove', onMove)
        window.removeEventListener('mouseup', onUp)
      }
      window.addEventListener('mousemove', onMove)
      window.addEventListener('mouseup', onUp)
    },
    [chatWidth]
  )

  const handleSidebarDragStart = useCallback(
    (e) => {
      e.preventDefault()
      const startX = e.clientX
      const startW = sidebarWidth

      const onMove = (ev) => {
        const delta = ev.clientX - startX
        setSidebarWidth(Math.min(MAX_SIDEBAR_WIDTH, Math.max(MIN_SIDEBAR_WIDTH, startW + delta)))
      }
      const onUp = () => {
        window.removeEventListener('mousemove', onMove)
        window.removeEventListener('mouseup', onUp)
      }
      window.addEventListener('mousemove', onMove)
      window.addEventListener('mouseup', onUp)
    },
    [sidebarWidth]
  )

  const indexOpenedWorkspace = useCallback(async (root) => {
    setIndexingState({ loading: true, error: '' })
    setSessionInfo(null)
    setVivaReport(null)
    try {
      const files = await collectSourceFilesForIndexing(root)
      if (files.length === 0) {
        setIndexingState({ loading: false, error: 'No supported source files found.' })
        return
      }
      // Cache source file contents so file viewer still works after reload
      const nextCache = {}
      for (const f of files) {
        nextCache[`${root.name}/${f.path}`] = f.content
      }
      fileCacheRef.current = nextCache

      const session = await startSessionWithFiles(root.name, files)
      setSessionInfo(session)
      setIndexingState({ loading: false, error: '' })
    } catch (err) {
      setIndexingState({
        loading: false,
        error: `Indexing failed: ${err.message}`,
      })
    }
  }, [])

  const applyOpenedWorkspace = useCallback(
    (root) => {
      rootHandleRef.current = root.handle || null
      if (root.handle) {
        saveDirectoryHandle(root.handle)
      } else {
        clearDirectoryHandle()
      }
      setWorkspaceTree(root)
      setExpandedMap({ [root.id]: true })
      setActiveView('explorer')
      setSidebarOpen(true)
      setOpenTabs([])
      setActiveTabId(null)
      indexOpenedWorkspace(root)
    },
    [indexOpenedWorkspace]
  )

  const handleOpenFolder = useCallback(async () => {
    if (typeof window.showDirectoryPicker === 'function') {
      try {
        const root = await pickDirectoryNative()
        applyOpenedWorkspace(root)
        return
      } catch (err) {
        if (err?.name === 'AbortError') return
      }
    }
    folderInputRef.current?.click()
  }, [applyOpenedWorkspace])

  const handleFallbackFolderChange = useCallback(
    (e) => {
      const files = e.target.files
      if (!files || files.length === 0) return
      const root = buildTreeFromFileList(files)
      if (root) {
        applyOpenedWorkspace(root)
      }
      e.target.value = ''
    },
    [applyOpenedWorkspace]
  )

  // Clone Repository flow
  const handleStartClone = useCallback(async (repoUrl) => {
    setIsCloning(true)
    setCloneError('')
    try {
      const res = await cloneRepository(repoUrl)
      setCloneModalOpen(false)
      setClonedPrompt({
        repo_name: res.repo_name,
        cloned_path: res.cloned_path,
      })
    } catch (err) {
      setCloneError(err.message)
    } finally {
      setIsCloning(false)
    }
  }, [])

  const handleOpenClonedRepo = useCallback(async () => {
    if (!clonedPrompt) return
    const targetPath = clonedPrompt.cloned_path
    setClonedPrompt(null)
    setIndexingState({ loading: true, error: '' })
    setSessionInfo(null)
    setVivaReport(null)

    try {
      const tree = await fetchWorkspaceTree(targetPath)
      fileCacheRef.current = {}
      setWorkspaceTree(tree)
      setExpandedMap({ [tree.id]: true })
      setActiveView('explorer')
      setSidebarOpen(true)
      setOpenTabs([])
      setActiveTabId(null)

      const session = await startSessionWithPath(targetPath)
      setSessionInfo(session)
      setIndexingState({ loading: false, error: '' })
    } catch (err) {
      setIndexingState({
        loading: false,
        error: `Failed to open cloned repo: ${err.message}`,
      })
    }
  }, [clonedPrompt])

  const handleToggleDir = useCallback(
    async (node) => {
      const willExpand = !expandedMap[node.id]
      if (willExpand && !node.loaded) {
        if (node.isBackendNode) {
          const children = await fetchWorkspaceChildren(node.path)
          setWorkspaceTree((prev) => (prev ? attachChildrenToNode(prev, node.id, children) : prev))
        } else {
          let dirHandle = node.handle
          if (!dirHandle && rootHandleRef.current) {
            const ok = await ensureDirectoryPermission(rootHandleRef.current, true)
            if (ok) {
              try {
                dirHandle = await resolveNodeHandle(rootHandleRef.current, node.path, 'directory')
              } catch {
                dirHandle = null
              }
            }
          }
          if (dirHandle) {
            const children = await readDirectoryChildren(dirHandle, node.path)
            setWorkspaceTree((prev) => (prev ? attachChildrenToNode(prev, node.id, children) : prev))
          }
        }
      }
      setExpandedMap((prev) => ({
        ...prev,
        [node.id]: willExpand,
      }))
    },
    [expandedMap]
  )

  const handleSelectFile = useCallback(
    async (node) => {
      setVivaReport(null)
      const existing = openTabs.find((t) => t.id === node.id)
      if (existing) {
        setActiveTabId(existing.id)
        return
      }

      let fileData = null

      if (node.isBackendNode) {
        fileData = await fetchWorkspaceFile(node.path)
      } else if (node.handle || node.fileObj) {
        fileData = await readFileData(node)
      } else if (rootHandleRef.current) {
        const ok = await ensureDirectoryPermission(rootHandleRef.current, true)
        if (ok) {
          try {
            const fileHandle = await resolveNodeHandle(rootHandleRef.current, node.path, 'file')
            if (fileHandle) {
              fileData = await readFileData({ ...node, handle: fileHandle })
            }
          } catch {
            fileData = null
          }
        }
      }

      if (!fileData) {
        if (node.cachedContent !== undefined) {
          fileData = { kind: 'text', content: node.cachedContent, dataUrl: null, size: null }
        } else if (fileCacheRef.current[node.path] !== undefined) {
          fileData = { kind: 'text', content: fileCacheRef.current[node.path], dataUrl: null, size: null }
        } else {
          fileData = { kind: 'uncached', content: '', dataUrl: null, size: null }
        }
      } else if (fileData.kind === 'text' && typeof fileData.content === 'string') {
        fileCacheRef.current[node.path] = fileData.content
      }

      const newTab = {
        id: node.id,
        name: node.name,
        path: node.path,
        kind: fileData.kind || 'text',
        content: fileData.content ?? '',
        dataUrl: fileData.dataUrl || null,
        size: fileData.size ?? null,
      }
      setOpenTabs((prev) => [...prev, newTab])
      setActiveTabId(newTab.id)
    },
    [openTabs]
  )

  const handleCloseTab = useCallback(
    (tabId) => {
      setOpenTabs((prev) => {
        const idx = prev.findIndex((t) => t.id === tabId)
        const next = prev.filter((t) => t.id !== tabId)
        if (activeTabId === tabId) {
          const fallback = next[idx] || next[idx - 1] || null
          setActiveTabId(fallback ? fallback.id : null)
        }
        return next
      })
    },
    [activeTabId]
  )

  const handleSelectActivityView = useCallback(
    (viewId) => {
      if (activeView === viewId) {
        setSidebarOpen((v) => !v)
      } else {
        setActiveView(viewId)
        setSidebarOpen(true)
      }
    },
    [activeView]
  )

  const handleCollapseAll = useCallback(() => {
    if (!workspaceTree) return
    setExpandedMap({ [workspaceTree.id]: true })
  }, [workspaceTree])

  const handleCloseFolder = useCallback(() => {
    setWorkspaceTree(null)
    setExpandedMap({})
    setOpenTabs([])
    setActiveTabId(null)
    setSessionInfo(null)
    setIndexingState({ loading: false, error: '' })
    setVivaReport(null)
    fileCacheRef.current = {}
    rootHandleRef.current = null
    clearDirectoryHandle()
    localStorage.removeItem(WORKSPACE_STORAGE_KEY)
  }, [])

  const activeProjectKey = workspaceTree?.id || 'no_project'

  return (
    <div className="app-shell">
      <input
        ref={folderInputRef}
        type="file"
        webkitdirectory=""
        directory=""
        multiple
        style={{ display: 'none' }}
        onChange={handleFallbackFolderChange}
      />

      <CloneQuickInput
        isOpen={cloneModalOpen}
        isCloning={isCloning}
        error={cloneError}
        onClose={() => {
          setCloneModalOpen(false)
          setCloneError('')
        }}
        onSubmitClone={handleStartClone}
      />

      {clonedPrompt && (
        <div className="clone-prompt-toast">
          <div className="clone-prompt-title">
            Repository <strong>{clonedPrompt.repo_name}</strong> cloned to Desktop. Would you like to open it?
          </div>
          <div className="clone-prompt-path">{clonedPrompt.cloned_path}</div>
          <div className="clone-prompt-actions">
            <button
              type="button"
              className="clone-btn-no"
              onClick={() => setClonedPrompt(null)}
            >
              No
            </button>
            <button
              type="button"
              className="clone-btn-open"
              onClick={handleOpenClonedRepo}
            >
              Open Repo
            </button>
          </div>
        </div>
      )}

      <TitleBar
        hasWorkspace={!!workspaceTree}
        onOpenFolder={handleOpenFolder}
        onCloneRepo={() => {
          setCloneError('')
          setCloneModalOpen(true)
        }}
        onCloseFolder={handleCloseFolder}
      />
      <div className="main-area">
        <ActivityBar
          activeView={activeView}
          sidebarOpen={sidebarOpen}
          onSelectView={handleSelectActivityView}
        />

        {sidebarOpen && activeView === 'explorer' && (
          <ExplorerSidebar
            width={sidebarWidth}
            onDragStart={handleSidebarDragStart}
            workspaceTree={workspaceTree}
            expandedMap={expandedMap}
            onToggleDir={handleToggleDir}
            onSelectFile={handleSelectFile}
            selectedFileId={activeTabId}
            onOpenFolder={handleOpenFolder}
            onCollapseAll={handleCollapseAll}
            onCloseFolder={handleCloseFolder}
          />
        )}

        <div className="editor-area">
          {vivaReport ? (
            <ReportPane
              sessionReport={vivaReport}
              activeTab={reportTab}
              onChangeTab={setReportTab}
              onClose={() => setVivaReport(null)}
              onStartReviva={(sourceSessionId, difficulty) => {
                setVivaReport(null)
                setRevivaRequest({ sourceSessionId, difficulty, id: Date.now() })
              }}
            />
          ) : openTabs.length > 0 ? (
            <EditorPane
              tabs={openTabs}
              activeTabId={activeTabId}
              onSelectTab={setActiveTabId}
              onCloseTab={handleCloseTab}
              onOpenFolder={handleOpenFolder}
            />
          ) : workspaceTree ? (
            <div className="empty-workspace-pane">
              <AntigravityMark size={72} className="empty-workspace-logo" />
              <p className="empty-workspace-name">{workspaceTree.name}</p>
              <p className="empty-workspace-hint">Select a file from the Explorer to view it</p>
            </div>
          ) : (
            <WelcomePanel
              onOpenFolder={handleOpenFolder}
              onCloneRepo={() => {
                setCloneError('')
                setCloneModalOpen(true)
              }}
            />
          )}

          <ChatPanel
            width={chatWidth}
            onDragStart={handleChatDragStart}
            projectKey={activeProjectKey}
            sessionInfo={sessionInfo}
            indexingState={indexingState}
            revivaRequest={revivaRequest}
            onSessionReport={(ended, tab = 'report') => {
              setReportTab(tab)
              setVivaReport(ended)
            }}
          />
        </div>
      </div>
    </div>
  )
}
