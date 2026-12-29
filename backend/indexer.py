import os
import re
import time
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional

import chromadb
import ollama
from dotenv import load_dotenv
from tree_sitter_language_pack import get_parser

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

IGNORED_DIRS = {
    "node_modules",
    ".git",
    "dist",
    "build",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    ".next",
    ".cache",
    "chroma_db",
    ".idea",
    ".vscode",
    "coverage",
    ".pytest_cache",
}

IGNORED_FILES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
}

EXT_TO_LANG = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cc": "cpp",
    ".css": "css",
    ".html": "html",
    ".htm": "html",
    ".json": "json",
    ".md": "markdown",
    ".txt": "text",
    ".yml": "yaml",
    ".yaml": "yaml",
}

MAX_FILE_BYTES = 512 * 1024  # 512 KB
MAX_CHUNK_CHARS = 3000


def sanitize_collection_name(name: str) -> str:
    """Sanitize a string into a valid ChromaDB collection name (3-63 chars)."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", name).strip("_-")
    if len(cleaned) < 3:
        cleaned = f"proj_{cleaned}"
    return cleaned[:60]


def make_collection_name(project_path: str, session_id: Optional[str] = None) -> str:
    if session_id:
        return sanitize_collection_name(f"viva_{session_id}")
    folder_name = Path(project_path).name or "workspace"
    short_hash = hashlib.md5(project_path.encode("utf-8")).hexdigest()[:6]
    return sanitize_collection_name(f"{folder_name}_{short_hash}")


def _extract_identifier(node: Any, source_bytes: bytes) -> str:
    """Find the identifier/name child of a Tree-sitter AST node."""
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return source_bytes[name_node.start_byte:name_node.end_byte].decode("utf-8", errors="replace")

    for child in node.children:
        if child.type in ("identifier", "type_identifier", "property_identifier"):
            return source_bytes[child.start_byte:child.end_byte].decode("utf-8", errors="replace")
    return "anonymous"


def _node_text(node: Any, source_bytes: bytes) -> str:
    return source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _split_large_text(
    text: str,
    file_path: str,
    language: str,
    chunk_type: str,
    name: str,
    base_start_line: int,
) -> List[Dict[str, Any]]:
    """Split oversized chunks into smaller line-bounded chunks."""
    if len(text) <= MAX_CHUNK_CHARS:
        line_count = text.count("\n") + 1
        return [{
            "text": text,
            "file_path": file_path,
            "language": language,
            "chunk_type": chunk_type,
            "name": name,
            "start_line": base_start_line,
            "end_line": base_start_line + line_count - 1,
        }]

    lines = text.splitlines()
    chunks = []
    current_lines = []
    current_chars = 0
    chunk_start = base_start_line

    for i, line in enumerate(lines):
        current_lines.append(line)
        current_chars += len(line) + 1
        if current_chars >= MAX_CHUNK_CHARS:
            chunks.append({
                "text": "\n".join(current_lines),
                "file_path": file_path,
                "language": language,
                "chunk_type": chunk_type,
                "name": f"{name} (part {len(chunks) + 1})",
                "start_line": chunk_start,
                "end_line": base_start_line + i,
            })
            current_lines = []
            current_chars = 0
            chunk_start = base_start_line + i + 1

    if current_lines:
        chunks.append({
            "text": "\n".join(current_lines),
            "file_path": file_path,
            "language": language,
            "chunk_type": chunk_type,
            "name": f"{name} (part {len(chunks) + 1})" if chunks else name,
            "start_line": chunk_start,
            "end_line": base_start_line + len(lines) - 1,
        })
    return chunks


def _chunk_markdown_doc(file_path: str, source_text: str, language: str) -> List[Dict[str, Any]]:
    """Split Markdown/text documentation by headings into semantic doc chunks."""
    lines = source_text.splitlines()
    sections: List[Dict[str, Any]] = []
    cur_heading = Path(file_path).name
    cur_lines: List[str] = []
    cur_start = 1

    for idx, line in enumerate(lines, start=1):
        if re.match(r"^\s{0,3}#{1,3}\s+\S+", line) and cur_lines:
            body = "\n".join(cur_lines).strip()
            if body:
                sections.extend(
                    _split_large_text(body, file_path, language, "doc", cur_heading, cur_start)
                )
            cur_heading = line.lstrip("#").strip()[:80]
            cur_lines = [line]
            cur_start = idx
        else:
            cur_lines.append(line)

    if cur_lines:
        body = "\n".join(cur_lines).strip()
        if body:
            sections.extend(
                _split_large_text(body, file_path, language, "doc", cur_heading, cur_start)
            )
    return sections


def parse_file_with_treesitter(file_path: str, source_text: str, language: str) -> List[Dict[str, Any]]:
    """
    Parse source code with Tree-sitter and extract structured chunks:
    classes, functions/methods, imports, documentation sections, and module chunks.
    """
    if language in ("markdown", "text"):
        return _chunk_markdown_doc(file_path, source_text, language)

    source_bytes = source_text.encode("utf-8", errors="replace")
    chunks: List[Dict[str, Any]] = []
    import_nodes: List[Any] = []

    try:
        parser = get_parser(language)
        tree = parser.parse(source_bytes)
        root = tree.root_node
    except Exception:
        return _split_large_text(source_text, file_path, language, "module", Path(file_path).name, 1)

    CLASS_TYPES = {"class_definition", "class_declaration", "class_specifier"}
    FUNC_TYPES = {
        "function_definition",
        "function_declaration",
        "method_definition",
        "method_declaration",
    }
    IMPORT_TYPES = {"import_statement", "import_from_statement", "import_declaration"}

    def walk(node: Any, inside_class: Optional[str] = None):
        ntype = node.type

        if ntype in IMPORT_TYPES and inside_class is None:
            import_nodes.append(node)
            return

        if ntype in CLASS_TYPES:
            cname = _extract_identifier(node, source_bytes)
            ctext = _node_text(node, source_bytes)
            start_line = node.start_point[0] + 1
            chunks.extend(
                _split_large_text(ctext, file_path, language, "class", cname, start_line)
            )
            # Also extract methods inside the class for granular retrieval
            for child in node.children:
                walk(child, inside_class=cname)
            return

        if ntype in FUNC_TYPES:
            fname = _extract_identifier(node, source_bytes)
            ftext = _node_text(node, source_bytes)
            start_line = node.start_point[0] + 1
            ctype = "method" if inside_class else "function"
            full_name = f"{inside_class}.{fname}" if inside_class else fname
            chunks.extend(
                _split_large_text(ftext, file_path, language, ctype, full_name, start_line)
            )
            return

        # Handle JS/TS `export default function ...` or `const Foo = () => ...`
        if ntype in ("lexical_declaration", "variable_declaration", "export_statement") and inside_class is None:
            text = _node_text(node, source_bytes)
            if "=>" in text or "function" in text or "class " in text:
                start_line = node.start_point[0] + 1
                # Try to find declared variable/function name
                sym_name = _extract_identifier(node, source_bytes)
                if sym_name == "anonymous":
                    for sub in node.children:
                        if sub.type == "variable_declarator":
                            sym_name = _extract_identifier(sub, source_bytes)
                            break
                        if sub.type in CLASS_TYPES or sub.type in FUNC_TYPES:
                            sym_name = _extract_identifier(sub, source_bytes)
                            break
                chunks.extend(
                    _split_large_text(text, file_path, language, "function", sym_name, start_line)
                )
                return

        for child in node.children:
            walk(child, inside_class=inside_class)

    walk(root)

    # Group all top-level imports into one chunk per file
    if import_nodes:
        import_text = "\n".join(_node_text(n, source_bytes) for n in import_nodes)
        chunks.insert(
            0,
            {
                "text": import_text[:MAX_CHUNK_CHARS],
                "file_path": file_path,
                "language": language,
                "chunk_type": "import",
                "name": f"{Path(file_path).name} imports",
                "start_line": import_nodes[0].start_point[0] + 1,
                "end_line": import_nodes[-1].end_point[0] + 1,
            },
        )

    # Fallback for files without classes/functions (CSS, HTML, JSON, small scripts)
    if not chunks and source_text.strip():
        chunks.extend(
            _split_large_text(source_text, file_path, language, "module", Path(file_path).name, 1)
        )

    return chunks


def collect_project_files(project_path: str) -> List[Path]:
    """Recursively collect supported source code files, skipping ignored folders/binaries."""
    root = Path(project_path)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory not found: {project_path}")

    collected: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Prune ignored directories in-place
        dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".")]

        for fname in filenames:
            if fname in IGNORED_FILES:
                continue
            fpath = Path(dirpath) / fname
            ext = fpath.suffix.lower()
            if ext not in EXT_TO_LANG:
                continue
            try:
                if fpath.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            collected.append(fpath)

    return sorted(collected)


def _store_chunks_in_chromadb(
    all_chunks: List[Dict[str, Any]],
    collection_name: str,
    project_label: str,
    re_index: bool = True,
) -> int:
    """Embed chunks with nomic-embed-text and upsert into ChromaDB."""
    chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)

    if re_index:
        try:
            chroma_client.delete_collection(name=collection_name)
        except Exception:
            pass

    collection = chroma_client.get_or_create_collection(
        name=collection_name,
        metadata={"project_path": project_label},
    )

    ollama_client = ollama.Client(host=OLLAMA_BASE_URL)
    batch_size = 24
    indexed_count = 0

    for i in range(0, len(all_chunks), batch_size):
        batch = all_chunks[i : i + batch_size]
        embed_inputs = [
            f"File: {c['file_path']} | {c['chunk_type']}: {c['name']}\n{c['text']}"
            for c in batch
        ]
        embed_resp = ollama_client.embed(model=EMBED_MODEL, input=embed_inputs)
        embeddings = embed_resp["embeddings"] if isinstance(embed_resp, dict) else embed_resp.embeddings

        ids = [f"chunk_{i + idx}" for idx in range(len(batch))]
        documents = [c["text"] for c in batch]
        metadatas = [
            {
                "file_path": c["file_path"],
                "language": c["language"],
                "chunk_type": c["chunk_type"],
                "name": c["name"],
                "start_line": int(c["start_line"]),
                "end_line": int(c["end_line"]),
            }
            for c in batch
        ]

        collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )
        indexed_count += len(batch)

    return indexed_count


def index_project(
    project_path: str,
    session_id: Optional[str] = None,
    re_index: bool = True,
) -> Dict[str, Any]:
    """
    Full Phase 2 pipeline from a local folder path:
    1. Walk project directory
    2. Parse each file with Tree-sitter into structured chunks
    3. Embed chunks with nomic-embed-text via Ollama
    4. Store vectors + code + metadata in ChromaDB
    """
    t0 = time.time()
    root = Path(project_path).resolve()
    files = collect_project_files(str(root))

    all_chunks: List[Dict[str, Any]] = []
    languages_count: Dict[str, int] = {}

    for fpath in files:
        rel_path = fpath.relative_to(root).as_posix()
        lang = EXT_TO_LANG.get(fpath.suffix.lower(), "text")
        try:
            content = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if not content.strip():
            continue

        file_chunks = parse_file_with_treesitter(rel_path, content, lang)
        if file_chunks:
            languages_count[lang] = languages_count.get(lang, 0) + 1
            all_chunks.extend(file_chunks)

    collection_name = make_collection_name(str(root), session_id)
    indexed_count = _store_chunks_in_chromadb(all_chunks, collection_name, str(root), re_index=re_index)
    elapsed = round(time.time() - t0, 2)

    return {
        "status": "indexed",
        "collection_name": collection_name,
        "project_path": str(root),
        "total_files": len(files),
        "chunks_indexed": indexed_count,
        "languages": languages_count,
        "time_taken_sec": elapsed,
        "sample_chunks": [
            {
                "file_path": c["file_path"],
                "chunk_type": c["chunk_type"],
                "name": c["name"],
                "lines": f"{c['start_line']}-{c['end_line']}",
            }
            for c in all_chunks[:10]
        ],
    }


def index_uploaded_files(
    project_name: str,
    files: List[Dict[str, str]],
    session_id: Optional[str] = None,
    re_index: bool = True,
) -> Dict[str, Any]:
    """
    Index files sent directly from the React frontend (e.g., via Open Folder).
    Each item in `files` has { "path": str, "content": str }.
    """
    t0 = time.time()
    all_chunks: List[Dict[str, Any]] = []
    languages_count: Dict[str, int] = {}
    parsed_files = 0

    for item in files:
        rel_path = item.get("path", "").replace("\\", "/")
        content = item.get("content", "")
        if not rel_path or not content.strip():
            continue

        parts = Path(rel_path).parts
        if any(p in IGNORED_DIRS or p.startswith(".") for p in parts[:-1]):
            continue
        if Path(rel_path).name in IGNORED_FILES:
            continue

        ext = Path(rel_path).suffix.lower()
        if ext not in EXT_TO_LANG:
            continue

        lang = EXT_TO_LANG[ext]
        file_chunks = parse_file_with_treesitter(rel_path, content, lang)
        if file_chunks:
            parsed_files += 1
            languages_count[lang] = languages_count.get(lang, 0) + 1
            all_chunks.extend(file_chunks)

    collection_name = make_collection_name(project_name, session_id)
    indexed_count = _store_chunks_in_chromadb(all_chunks, collection_name, project_name, re_index=re_index)
    elapsed = round(time.time() - t0, 2)

    return {
        "status": "indexed",
        "collection_name": collection_name,
        "project_path": project_name,
        "total_files": parsed_files,
        "chunks_indexed": indexed_count,
        "languages": languages_count,
        "time_taken_sec": elapsed,
        "sample_chunks": [
            {
                "file_path": c["file_path"],
                "chunk_type": c["chunk_type"],
                "name": c["name"],
                "lines": f"{c['start_line']}-{c['end_line']}",
            }
            for c in all_chunks[:10]
        ],
    }
