import { useState, useCallback, useRef } from 'react'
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
  readFileContent,
  collectSourceFilesForIndexing,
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

export default function App() {
  const [chatWidth, setChatWidth] = useState(DEFAULT_CHAT_WIDTH)
  const [sidebarWidth, setSidebarWidth] = useState(DEFAULT_SIDEBAR_WIDTH)
  const [activeView, setActiveView] = useState('explorer')
  const [sidebarOpen, setSidebarOpen] = useState(false)

  const [workspaceTree, setWorkspaceTree] = useState(null)
  const [expandedMap, setExpandedMap] = useState({})
  const [openTabs, setOpenTabs] = useState([])
  const [activeTabId, setActiveTabId] = useState(null)

  const [sessionInfo, setSessionInfo] = useState(null)
  const [indexingState, setIndexingState] = useState({ loading: false, error: '' })
  const [vivaReport, setVivaReport] = useState(null)

  // Clone Repository state
  const [cloneModalOpen, setCloneModalOpen] = useState(false)
  const [isCloning, setIsCloning] = useState(false)
  const [cloneError, setCloneError] = useState('')
  const [clonedPrompt, setClonedPrompt] = useState(null) // { repo_name, cloned_path }

  const folderInputRef = useRef(null)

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
        } else if (node.handle) {
          const children = await readDirectoryChildren(node.handle, node.path)
          setWorkspaceTree((prev) => (prev ? attachChildrenToNode(prev, node.id, children) : prev))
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
      const content = node.isBackendNode
        ? await fetchWorkspaceFile(node.path)
        : await readFileContent(node)

      const newTab = {
        id: node.id,
        name: node.name,
        path: node.path,
        content,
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
  }, [])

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

      <TitleBar />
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
            <ReportPane sessionReport={vivaReport} onClose={() => setVivaReport(null)} />
          ) : openTabs.length > 0 ? (
            <EditorPane
              tabs={openTabs}
              activeTabId={activeTabId}
              onSelectTab={setActiveTabId}
              onCloseTab={handleCloseTab}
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
            sessionInfo={sessionInfo}
            indexingState={indexingState}
            onSessionReport={(ended) => setVivaReport(ended)}
          />
        </div>
      </div>
    </div>
  )
}
