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

/**
 * Read text content of a file node (supports both FileSystemFileHandle and File).
 */
export async function readFileContent(node) {
  let file = node.fileObj
  if (!file && node.handle) {
    file = await node.handle.getFile()
  }
  if (!file) return ''

  // Guard huge binary files
  if (file.size > 1024 * 1024 * 2) {
    return `// File is too large to preview (${(file.size / (1024 * 1024)).toFixed(2)} MB)`
  }

  const ext = node.name.split('.').pop()?.toLowerCase()
  const binaryExts = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'ico', 'woff', 'woff2', 'ttf', 'eot', 'zip', 'exe', 'dll', 'pdf', 'mp4', 'mp3'])
  if (binaryExts.has(ext)) {
    return `// Binary file preview not available (${node.name}, ${file.size} bytes)`
  }

  return await file.text()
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
