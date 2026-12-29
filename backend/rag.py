import os
import re
from typing import Any, Dict, Generator, List, Optional

import chromadb
import ollama
from dotenv import load_dotenv

from indexer import make_collection_name

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:8b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

_CASUAL_PATTERNS = re.compile(
    r"^\s*(hi+|hey+|hello+|yo+|hola|sup|good\s+(morning|afternoon|evening)|"
    r"how\s+are\s+you|what'?s\s+up|thanks?|thank\s+you|ok+|okay|cool|nice|"
    r"who\s+are\s+you|what\s+can\s+you\s+do|help)\s*[!?.]*\s*$",
    re.IGNORECASE,
)


def is_casual_chat(text: str) -> bool:
    """Return True for greetings, thanks, or general assistant questions."""
    return bool(_CASUAL_PATTERNS.match(text or ""))


def instant_casual_reply(text: str) -> str:
    """Return an instant, natural AI reply for greetings/casual messages."""
    lower = (text or "").strip().lower()
    if re.search(r"\b(thanks?|thank\s+you)\b", lower):
        return "You're welcome! Let me know if you want to explore another part of your project or switch to **Viva Mode**."
    if re.search(r"\b(who\s+are\s+you|what\s+can\s+you\s+do|help)\b", lower):
        return (
            "I'm **Antigravity AI**, your local code assistant powered by Tree-sitter, ChromaDB, and Qwen3.\n\n"
            "- **Ask AI:** Ask anything about your opened project and I'll explain it using your actual files.\n"
            "- **Viva Mode:** Switch to **Viva Mode** above to get dynamic viva questions and instant grading on your code."
        )
    if re.search(r"\b(how\s+are\s+you|what'?s\s+up)\b", lower):
        return "Doing great and ready to help! What would you like to understand about your project today?"
    return "Hey! I'm ready to help with your project. Ask me anything about the code, or switch to **Viva Mode** to test yourself."


def resolve_collection_name(
    collection_name: Optional[str] = None,
    session_id: Optional[str] = None,
    project_path: Optional[str] = None,
) -> str:
    if collection_name:
        return collection_name
    if session_id:
        return make_collection_name("", session_id=session_id)
    if project_path:
        return make_collection_name(project_path)
    raise ValueError("Provide collection_name, session_id, or project_path.")


def retrieve(
    query: str,
    collection_name: str,
    top_k: int = 3,
) -> List[Dict[str, Any]]:
    """
    Embed the query using nomic-embed-text and search ChromaDB
    for the top-K most relevant code chunks.
    """
    chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    collection = chroma_client.get_collection(name=collection_name)

    total_docs = collection.count()
    if total_docs == 0:
        return []

    n_results = min(max(1, top_k), total_docs)

    ollama_client = ollama.Client(host=OLLAMA_BASE_URL)
    embed_resp = ollama_client.embed(model=EMBED_MODEL, input=query, keep_alive="30m")
    embeddings = embed_resp["embeddings"] if isinstance(embed_resp, dict) else embed_resp.embeddings
    query_vector = embeddings[0]

    results = collection.query(
        query_embeddings=[query_vector],
        n_results=n_results,
        include=["documents", "metadatas", "distances"],
    )

    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    dists = results.get("distances", [[]])[0]

    chunks: List[Dict[str, Any]] = []
    for doc, meta, dist in zip(docs, metas, dists):
        similarity = round(1.0 / (1.0 + float(dist)), 4) if dist is not None else None
        chunks.append({
            "text": doc,
            "file_path": meta.get("file_path", "unknown"),
            "language": meta.get("language", "text"),
            "chunk_type": meta.get("chunk_type", "module"),
            "name": meta.get("name", "unknown"),
            "start_line": meta.get("start_line", 1),
            "end_line": meta.get("end_line", 1),
            "distance": round(float(dist), 4) if dist is not None else None,
            "similarity": similarity,
        })

    return chunks


def build_casual_prompt(message: str) -> List[Dict[str, str]]:
    """Natural conversational prompt when the user isn't asking about code yet."""
    system_prompt = (
        "You are Antigravity AI, a friendly and concise coding assistant inside Antigravity IDE. "
        "Reply naturally and briefly (1–2 sentences) to greetings or general questions. "
        "Do NOT dump a project overview unless the user asks about the project."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": message},
    ]


def build_prompt(question: str, chunks: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """
    Format retrieved code chunks into a clean context block and return
    chat messages with a clear, scannable guide instruction for Qwen3:8b.
    """
    system_prompt = (
        "You are Antigravity AI, a friendly and clear software architecture guide helping a developer understand their project. "
        "Use ONLY the provided code context from their project.\n\n"
        "Formatting rules so the answer is easy and enjoyable to read:\n"
        "1. Start with a short 1–2 sentence **Summary** giving the main takeaway.\n"
        "2. Use **short, scannable sections** (at most 3–4 `###` headings) with concise bullet points (1–2 lines each).\n"
        "3. Avoid deep nested sub-bullets or walls of text.\n"
        "4. Mention exact file paths and symbol names naturally in inline code (e.g. `App.tsx`, `PartnerModal`).\n"
        "5. If the provided context does not contain enough information, state clearly what is missing."
    )

    if not chunks:
        context_block = "(No matching code chunks were found in the indexed project.)"
    else:
        sections = []
        for idx, c in enumerate(chunks, start=1):
            snippet = c["text"]
            if len(snippet) > 1200:
                snippet = snippet[:1200] + "\n# ... (truncated)"
            header = (
                f"[{idx}] File: {c['file_path']} "
                f"(lines {c['start_line']}-{c['end_line']}) | "
                f"{c['chunk_type']}: {c['name']}"
            )
            sections.append(f"{header}\n```{c['language']}\n{snippet}\n```")
        context_block = "\n\n".join(sections)

    user_prompt = (
        f"### Project Code Context\n{context_block}\n\n"
        f"### Question\n{question}"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def stream_llm(
    messages: List[Dict[str, str]],
    model: Optional[str] = None,
    think: bool = False,
) -> Generator[str, None, None]:
    """Stream response tokens from Qwen3:8b via Ollama."""
    ollama_client = ollama.Client(host=OLLAMA_BASE_URL)
    target_model = model or LLM_MODEL

    stream = ollama_client.chat(
        model=target_model,
        messages=messages,
        think=think,
        keep_alive="30m",
        options={"num_ctx": 2048, "num_predict": 320, "temperature": 0.3},
        stream=True,
    )

    for chunk in stream:
        msg = chunk.get("message") if isinstance(chunk, dict) else getattr(chunk, "message", None)
        if not msg:
            continue
        content = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")
        if content:
            yield content


def ask_llm(
    messages: List[Dict[str, str]],
    model: Optional[str] = None,
    think: bool = False,
) -> str:
    """Non-streaming call to Qwen3:8b via Ollama."""
    ollama_client = ollama.Client(host=OLLAMA_BASE_URL)
    target_model = model or LLM_MODEL

    resp = ollama_client.chat(
        model=target_model,
        messages=messages,
        think=think,
        keep_alive="30m",
        options={"num_ctx": 2048, "num_predict": 320, "temperature": 0.3},
        stream=False,
    )
    msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
    if not msg:
        return ""
    return msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")


# ──────────────────────────────────────────────────────────────────────
# Project-Oriented Retrieval Strategy for Viva Mode (Separate from Ask AI)
# ──────────────────────────────────────────────────────────────────────

_VIVA_RETRIEVAL_QUERIES = [
    ("overview_and_docs", "project purpose overview README goals documentation problem solved"),
    ("features_and_workflows", "implemented user features UI components pages workflows interactions"),
    ("backend_and_implementation", "API endpoints routes server implementation business logic services"),
    ("tech_and_architecture", "package dependencies database schema storage architecture integration"),
]


def _chunk_priority_score(file_path: str, chunk_type: str) -> int:
    """Rank chunks so README, docs, manifests, and core modules surface first for Viva Mode."""
    lower = file_path.lower()
    if "readme" in lower or chunk_type == "doc":
        return 100
    if any(name in lower for name in ("package.json", "requirements.txt", "pyproject.toml", "firebase.json", "index.html")):
        return 90
    if any(part in lower for part in ("main.", "app.", "server.", "api.", "rag.", "viva.", "session.", "indexer.")):
        return 75
    if chunk_type in ("class", "function", "module"):
        return 60
    if chunk_type == "import":
        return 30
    return 40


def retrieve_project_context(collection_name: str, max_chars: int = 12000) -> Dict[str, Any]:
    """
    Dedicated Viva Mode retrieval strategy over ChromaDB:
    1. Gathers an accurate file inventory from ChromaDB metadata.
    2. Prioritizes README/documentation, manifests (package.json/requirements.txt), UI & backend workflows.
    3. Combines semantic ChromaDB retrieval across 4 architectural facets without losing grounding.
    """
    chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    collection = chroma_client.get_collection(name=collection_name)

    all_data = collection.get(include=["documents", "metadatas"])
    ids = all_data.get("ids", [])
    docs = all_data.get("documents", [])
    metas = all_data.get("metadatas", [])

    if not ids:
        return {
            "collection_name": collection_name,
            "file_list": [],
            "languages": [],
            "sufficient_info": False,
            "context_text": "",
            "chunk_count": 0,
        }

    file_set = set()
    lang_set = set()
    priority_entries: List[Dict[str, Any]] = []

    for cid, doc, meta in zip(ids, docs, metas):
        m = meta or {}
        fpath = m.get("file_path", "unknown")
        lang = m.get("language", "text")
        ctype = m.get("chunk_type", "module")
        name = m.get("name", "unknown")
        file_set.add(fpath)
        lang_set.add(lang)
        priority_entries.append({
            "id": cid,
            "file_path": fpath,
            "language": lang,
            "chunk_type": ctype,
            "name": name,
            "start_line": m.get("start_line", 1),
            "end_line": m.get("end_line", 1),
            "text": doc,
            "priority": _chunk_priority_score(fpath, ctype),
        })

    # Always include highest-priority documentation, manifests & entry files
    priority_entries.sort(key=lambda x: (-x["priority"], x["file_path"], x["start_line"]))
    selected_map: Dict[str, Dict[str, Any]] = {}

    for item in priority_entries[:10]:
        key = f"{item['file_path']}:{item['start_line']}"
        selected_map[key] = item

    # Supplement with batched semantic ChromaDB retrieval across the 4 viva dimensions
    if len(priority_entries) > 10:
        try:
            ollama_client = ollama.Client(host=OLLAMA_BASE_URL)
            query_texts = [qtext for _facet, qtext in _VIVA_RETRIEVAL_QUERIES]
            embed_resp = ollama_client.embed(model=EMBED_MODEL, input=query_texts, keep_alive="30m")
            q_vecs = embed_resp["embeddings"] if isinstance(embed_resp, dict) else embed_resp.embeddings
            res = collection.query(
                query_embeddings=q_vecs,
                n_results=min(4, len(ids)),
                include=["documents", "metadatas"],
            )
            for docs_row, metas_row in zip(res.get("documents", []), res.get("metadatas", [])):
                for doc, meta in zip(docs_row, metas_row):
                    m = meta or {}
                    ctype = m.get("chunk_type", "module")
                    if ctype == "import" and len(selected_map) > 4:
                        continue
                    fpath = m.get("file_path", "unknown")
                    sline = m.get("start_line", 1)
                    key = f"{fpath}:{sline}"
                    if key not in selected_map:
                        selected_map[key] = {
                            "file_path": fpath,
                            "language": m.get("language", "text"),
                            "chunk_type": ctype,
                            "name": m.get("name", "unknown"),
                            "start_line": sline,
                            "end_line": m.get("end_line", 1),
                            "text": doc,
                        }
        except Exception:
            pass

    sorted_files = sorted(file_set)
    sorted_langs = sorted(lang_set)

    parts = [
        f"### Indexed Project Files ({len(sorted_files)} files)\n" + "\n".join(f"- {f}" for f in sorted_files[:80]),
        f"### Detected Languages/Formats\n{', '.join(sorted_langs)}",
        "### Key Project Materials & Implementation Context",
    ]
    used_chars = sum(len(p) for p in parts)

    for item in selected_map.values():
        snippet = (item.get("text") or "").strip()
        if len(snippet) > 950:
            snippet = snippet[:950] + "\n..."
        block = (
            f"\n[{item['file_path']} | {item['chunk_type']}: {item['name']}]\n"
            f"{snippet}\n"
        )
        if used_chars + len(block) > max_chars:
            break
        parts.append(block)
        used_chars += len(block)

    context_text = "\n".join(parts)
    sufficient = len(sorted_files) >= 1 and len(docs) >= 1

    return {
        "collection_name": collection_name,
        "file_list": sorted_files,
        "languages": sorted_langs,
        "sufficient_info": sufficient,
        "context_text": context_text,
        "chunk_count": len(ids),
    }
