/**
 * IndexedDB handle persistence so Chrome/Edge remembers opened directory handles across page reloads.
 */
const IDB_NAME = 'viva_workspace_db'
const IDB_STORE = 'handles'
const DIR_HANDLE_KEY = 'active_dir_handle'

function openHandleDb() {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === 'undefined') {
      resolve(null)
      return
    }
    const req = indexedDB.open(IDB_NAME, 1)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(IDB_STORE)) {
        db.createObjectStore(IDB_STORE)
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

export async function saveDirectoryHandle(dirHandle) {
  if (!dirHandle) return
  try {
    const db = await openHandleDb()
    if (!db) return
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, 'readwrite')
      tx.objectStore(IDB_STORE).put(dirHandle, DIR_HANDLE_KEY)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
    db.close()
  } catch {
    // Ignore IDB storage failures
  }
}

export async function loadDirectoryHandle() {
  try {
    const db = await openHandleDb()
    if (!db) return null
    const handle = await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, 'readonly')
      const req = tx.objectStore(IDB_STORE).get(DIR_HANDLE_KEY)
      req.onsuccess = () => resolve(req.result || null)
      req.onerror = () => reject(req.error)
    })
    db.close()
    return handle || null
  } catch {
    return null
  }
}

export async function clearDirectoryHandle() {
  try {
    const db = await openHandleDb()
    if (!db) return
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, 'readwrite')
      tx.objectStore(IDB_STORE).delete(DIR_HANDLE_KEY)
      tx.oncomplete = () => resolve()
      tx.onerror = () => reject(tx.error)
    })
    db.close()
  } catch {
    // Ignore IDB errors
  }
}

export async function ensureDirectoryPermission(dirHandle, requestIfNeeded = true) {
  if (!dirHandle) return false
  try {
    if (typeof dirHandle.queryPermission === 'function') {
      const state = await dirHandle.queryPermission({ mode: 'read' })
      if (state === 'granted') return true
      if (!requestIfNeeded) return false
    }
    if (requestIfNeeded && typeof dirHandle.requestPermission === 'function') {
      const res = await dirHandle.requestPermission({ mode: 'read' })
      return res === 'granted'
    }
    return true
  } catch {
    return false
  }
}

/**
 * Walk a FileSystemDirectoryHandle tree using a node's slash-separated path.
 */
export async function resolveNodeHandle(rootDirHandle, nodePath, kind = 'file') {
  if (!rootDirHandle || !nodePath) return null
  const parts = nodePath.split('/').filter(Boolean)
  const relParts = parts[0] === rootDirHandle.name ? parts.slice(1) : parts

  let currentDir = rootDirHandle
  if (relParts.length === 0) {
    return kind === 'directory' ? currentDir : null
  }

  for (let i = 0; i < relParts.length - 1; i++) {
    currentDir = await currentDir.getDirectoryHandle(relParts[i])
  }
  const leaf = relParts[relParts.length - 1]
  return kind === 'directory'
    ? await currentDir.getDirectoryHandle(leaf)
    : await currentDir.getFileHandle(leaf)
}

/**
 * Attach live FileSystemHandle objects back onto a serialized localStorage tree node.
 */
export async function rehydrateTreeHandles(node, dirHandle) {
  if (!node || !dirHandle) return node
  if (!Array.isArray(node.children)) {
    return { ...node, handle: dirHandle }
  }
  const handleMap = new Map()
  try {
    for await (const [name, childHandle] of dirHandle.entries()) {
      handleMap.set(name, childHandle)
    }
  } catch {
    return { ...node, handle: dirHandle }
  }
  const nextChildren = await Promise.all(
    node.children.map(async (child) => {
      const ch = handleMap.get(child.name)
      if (!ch) return child
      if (child.kind === 'directory' && ch.kind === 'directory') {
        return rehydrateTreeHandles(child, ch)
      }
      return { ...child, handle: ch }
    })
  )
  return { ...node, handle: dirHandle, children: nextChildren }
}

/**
 * Sort directory entries: folders first alphabetically, then files alphabetically.
 */
export function sortNodes(nodes) {
  return [...nodes].sort((a, b) => {
    if (a.kind !== b.kind) {
      return a.kind === 'directory' ? -1 : 1
    }
    return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
  })
}

/**
 * Read direct children of a FileSystemDirectoryHandle (lazy loading for speed).
 */
export async function readDirectoryChildren(dirHandle, parentPath = '') {
  const entries = []
  for await (const [name, handle] of dirHandle.entries()) {
    const path = parentPath ? `${parentPath}/${name}` : name
    if (handle.kind === 'directory') {
      entries.push({
        id: path,
        name,
        path,
        kind: 'directory',
        handle,
        children: null, // loaded lazily when expanded
        loaded: false,
      })
    } else {
      entries.push({
        id: path,
        name,
        path,
        kind: 'file',
        handle,
      })
    }
  }
  return sortNodes(entries)
}

/**
 * Open a directory using File System Access API (Chrome/Edge)
 * and return the root workspace node with top-level children loaded.
 */
export async function pickDirectoryNative() {
  const dirHandle = await window.showDirectoryPicker({ mode: 'read' })
  const children = await readDirectoryChildren(dirHandle, dirHandle.name)
  return {
    id: dirHandle.name,
    name: dirHandle.name,
    path: dirHandle.name,
    kind: 'directory',
    handle: dirHandle,
    children,
    loaded: true,
  }
}

/**
 * Fallback: build a workspace tree from <input type="file" webkitdirectory> FileList.
 */
export function buildTreeFromFileList(fileList) {
  const files = Array.from(fileList)
  if (files.length === 0) return null

  const firstRel = files[0].webkitRelativePath || files[0].name
  const rootName = firstRel.split('/')[0] || 'Workspace'

  const root = {
    id: rootName,
    name: rootName,
    path: rootName,
    kind: 'directory',
    children: [],
    loaded: true,
  }

  const dirMap = new Map()
  dirMap.set(rootName, root)

  for (const file of files) {
    const rel = file.webkitRelativePath || `${rootName}/${file.name}`
    const parts = rel.split('/')
    let currentPath = parts[0]
    let parent = root

    for (let i = 1; i < parts.length; i++) {
      const part = parts[i]
      const nextPath = `${currentPath}/${part}`
      const isLast = i === parts.length - 1

      if (isLast) {
        parent.children.push({
          id: nextPath,
          name: part,
          path: nextPath,
          kind: 'file',
          fileObj: file,
        })
      } else {
        let dirNode = dirMap.get(nextPath)
        if (!dirNode) {
          dirNode = {
            id: nextPath,
            name: part,
            path: nextPath,
            kind: 'directory',
            children: [],
            loaded: true,
          }
          dirMap.set(nextPath, dirNode)
          parent.children.push(dirNode)
        }
        parent = dirNode
        currentPath = nextPath
      }
    }
  }

  const sortRecursive = (node) => {
    if (node.kind === 'directory' && node.children) {
      node.children = sortNodes(node.children)
      node.children.forEach(sortRecursive)
    }
  }
  sortRecursive(root)
  return root
}

const IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'ico', 'avif', 'svg'])
const BINARY_EXTS = new Set(['woff', 'woff2', 'ttf', 'eot', 'zip', 'tar', 'gz', 'exe', 'dll', 'pdf', 'mp4', 'mp3', 'wav', 'webm'])

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}

/**
 * Read file contents cleanly for EditorPane (supports text/code AND image previews).
 */
export async function readFileData(node) {
  let file = node.fileObj
  if (!file && node.handle) {
    file = await node.handle.getFile()
  }
  if (!file) {
    return { kind: 'text', content: '' }
  }

  const ext = node.name.split('.').pop()?.toLowerCase() || ''

  if (IMAGE_EXTS.has(ext)) {
    if (file.size > 15 * 1024 * 1024) {
      return {
        kind: 'binary',
        content: `// Image is too large to preview (${(file.size / (1024 * 1024)).toFixed(2)} MB)`,
        size: file.size,
      }
    }
    let dataUrl = await fileToDataUrl(file)
    if (ext === 'svg' && dataUrl.startsWith('data:text/plain')) {
      dataUrl = dataUrl.replace('data:text/plain', 'data:image/svg+xml')
    }
    const textContent = ext === 'svg' && file.size <= 512 * 1024 ? await file.text() : ''
    return {
      kind: 'image',
      dataUrl,
      content: textContent,
      size: file.size,
    }
  }

  if (file.size > 2 * 1024 * 1024) {
    return {
      kind: 'text',
      content: `// File is too large to preview (${(file.size / (1024 * 1024)).toFixed(2)} MB)`,
      size: file.size,
    }
  }

  if (BINARY_EXTS.has(ext)) {
    return {
      kind: 'binary',
      content: `// Binary file preview not available (${node.name}, ${(file.size / 1024).toFixed(1)} KB)`,
      size: file.size,
    }
  }

  return {
    kind: 'text',
    content: await file.text(),
    size: file.size,
  }
}

/**
 * Legacy helper returning plain text string.
 */
export async function readFileContent(node) {
  const res = await readFileData(node)
  return res.content || ''
}

const INDEX_IGNORED_DIRS = new Set([
  'node_modules',
  '.git',
  'dist',
  'build',
  '__pycache__',
  '.venv',
  'venv',
  '.next',
  '.cache',
  'chroma_db',
  '.idea',
  '.vscode',
])

const INDEX_IGNORED_FILES = new Set([
  'package-lock.json',
  'yarn.lock',
  'pnpm-lock.yaml',
])

const INDEX_ALLOWED_EXTS = new Set([
  'py', 'js', 'mjs', 'cjs', 'jsx', 'ts', 'tsx',
  'java', 'c', 'h', 'cpp', 'hpp', 'cc',
  'css', 'html', 'htm', 'json',
  'md', 'txt', 'yml', 'yaml',
])

/**
 * Recursively collect supported source files ({ path, content }) from a workspace root
 * for sending to POST /session/start.
 */
export async function collectSourceFilesForIndexing(rootNode, maxFiles = 150) {
  const collected = []
  const rootPrefix = `${rootNode.name}/`

  async function walkNode(node) {
    if (collected.length >= maxFiles) return

    if (node.kind === 'directory') {
      if (node !== rootNode && (INDEX_IGNORED_DIRS.has(node.name) || node.name.startsWith('.'))) {
        return
      }
      let children = node.children
      if (!children && node.handle) {
        children = await readDirectoryChildren(node.handle, node.path)
      }
      if (!children) return
      for (const child of children) {
        await walkNode(child)
        if (collected.length >= maxFiles) break
      }
      return
    }

    if (INDEX_IGNORED_FILES.has(node.name)) return
    const ext = node.name.split('.').pop()?.toLowerCase()
    if (!ext || !INDEX_ALLOWED_EXTS.has(ext)) return

    try {
      let file = node.fileObj
      if (!file && node.handle) {
        file = await node.handle.getFile()
      }
      if (!file || file.size > 512 * 1024) return
      const content = await file.text()
      if (!content.trim()) return

      const relPath = node.path.startsWith(rootPrefix)
        ? node.path.slice(rootPrefix.length)
        : node.path

      collected.push({ path: relPath, content })
    } catch {
      // Skip unreadable file
    }
  }

  await walkNode(rootNode)
  return collected
}
