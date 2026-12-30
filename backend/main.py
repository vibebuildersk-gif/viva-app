import base64
import mimetypes
import os
import re
import subprocess
from pathlib import Path
from typing import List, Optional
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import chromadb
import ollama

from evaluation import DifficultyLevel, get_rubric_metadata
from indexer import CHROMA_PERSIST_DIR, index_project, index_uploaded_files
from providers import (
    ProviderError,
    get_providers_status,
    transcribe_audio_with_sarvam,
)
from rag import (
    ask_llm,
    build_prompt,
    instant_casual_reply,
    is_casual_chat,
    resolve_collection_name,
    retrieve,
    stream_llm,
)
from session import detect_knowledge_gaps, end_session, get_performance_history, get_session, list_saved_sessions, record_answer, start_reviva_exam, start_session, start_viva_exam
from viva import evaluate_answer, generate_question, reset_viva_history

# Load environment variables
load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:8b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")

app = FastAPI(
    title="Viva Simulator Backend",
    description="RAG-powered Viva Simulator using Tree-sitter, ChromaDB, and Ollama",
    version="0.2.0"
)

# Enable CORS for React frontend (Vite defaults to port 5173)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Ollama client
client = ollama.Client(host=OLLAMA_BASE_URL)


class IndexPathRequest(BaseModel):
    project_path: str
    session_id: Optional[str] = None
    re_index: bool = True


class UploadedFileItem(BaseModel):
    path: str
    content: str


class IndexFilesRequest(BaseModel):
    project_name: str
    files: List[UploadedFileItem]
    session_id: Optional[str] = None
    re_index: bool = True


class AskRequest(BaseModel):
    question: str
    collection_name: Optional[str] = None
    session_id: Optional[str] = None
    project_path: Optional[str] = None
    top_k: int = 5
    stream: bool = True


class EvaluateRequest(BaseModel):
    student_answer: str
    question_id: Optional[str] = None
    session_id: Optional[str] = None
    question: Optional[str] = None
    code_chunk: Optional[str] = None
    file_path: str = ""
    symbol_name: str = ""
    provider: Optional[str] = None
    expected_concepts: Optional[List[str]] = None
    project_context: Optional[str] = None
    difficulty: Optional[DifficultyLevel] = None


class StartVivaRequest(BaseModel):
    session_id: Optional[str] = None
    collection_name: Optional[str] = None
    project_path: Optional[str] = None
    difficulty: str = "Medium"
    num_questions: int = 10
    provider: Optional[str] = None


class StartRevivaRequest(BaseModel):
    source_session_id: str
    difficulty: Optional[str] = None
    provider: Optional[str] = None


class StartSessionRequest(BaseModel):
    project_path: Optional[str] = None
    project_name: Optional[str] = None
    files: Optional[List[UploadedFileItem]] = None
    re_index: bool = True


class CloneRequest(BaseModel):
    repo_url: str


@app.get("/")
def read_root():
    return {
        "app": "Viva Simulator Backend",
        "status": "running",
        "docs_url": "/docs"
    }


@app.get("/evaluation/rubric")
def evaluation_rubric_endpoint():
    """Return the centralized Phase 1 evaluation criteria, weights, and scoring scale."""
    return get_rubric_metadata()


@app.get("/health")
def health_check():
    """
    Checks backend status and verifies connection to local Ollama instance.
    """
    try:
        models_response = client.list()
        models_list = []
        if hasattr(models_response, 'models'):
            models_list = [m.model for m in models_response.models]
        elif isinstance(models_response, dict) and "models" in models_response:
            models_list = [m.get("name") or m.get("model") for m in models_response["models"]]

        has_llm = any(LLM_MODEL in m for m in models_list)
        has_embed = any(EMBED_MODEL in m for m in models_list)

        return {
            "status": "online",
            "ollama": {
                "connected": True,
                "host": OLLAMA_BASE_URL,
                "available_models": models_list,
                "target_llm": {
                    "name": LLM_MODEL,
                    "ready": has_llm
                },
                "target_embed": {
                    "name": EMBED_MODEL,
                    "ready": has_embed
                }
            }
        }
    except Exception as e:
        return {
            "status": "degraded",
            "ollama": {
                "connected": False,
                "host": OLLAMA_BASE_URL,
                "error": str(e)
            }
        }


@app.post("/index")
def index_folder_endpoint(req: IndexPathRequest):
    """
    Parse a local project folder with Tree-sitter, embed chunks with nomic-embed-text,
    and store them in ChromaDB.
    """
    try:
        result = index_project(
            project_path=req.project_path,
            session_id=req.session_id,
            re_index=req.re_index,
        )
        return result
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Indexing failed: {str(e)}")


@app.post("/index/files")
def index_uploaded_files_endpoint(req: IndexFilesRequest):
    """
    Parse files uploaded from the React frontend with Tree-sitter,
    embed with nomic-embed-text, and store in ChromaDB.
    """
    try:
        file_dicts = [{"path": f.path, "content": f.content} for f in req.files]
        result = index_uploaded_files(
            project_name=req.project_name,
            files=file_dicts,
            session_id=req.session_id,
            re_index=req.re_index,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Indexing failed: {str(e)}")


@app.get("/collections")
def list_collections():
    """List all ChromaDB collections currently persisted on disk."""
    chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    cols = chroma_client.list_collections()
    result = []
    for c in cols:
        name = c.name if hasattr(c, "name") else str(c)
        col_obj = chroma_client.get_collection(name=name)
        result.append({
            "name": name,
            "count": col_obj.count(),
            "metadata": col_obj.metadata,
        })
    return {"collections": result}


@app.get("/knowledge-base")
def knowledge_base_endpoint(
    collection_name: Optional[str] = None,
    session_id: Optional[str] = None,
    project_path: Optional[str] = None,
):
    """
    Inspect the local ChromaDB vector knowledge base: storage path, embedding model,
    all persisted collections, and indexed files/chunk breakdown for the active project.
    """
    chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    cols = chroma_client.list_collections()
    collections_summary = []
    total_chunks = 0
    for c in cols:
        name = c.name if hasattr(c, "name") else str(c)
        col_obj = chroma_client.get_collection(name=name)
        cnt = col_obj.count()
        total_chunks += cnt
        collections_summary.append({
            "name": name,
            "count": cnt,
            "metadata": col_obj.metadata or {},
        })

    target_name = None
    if collection_name or session_id or project_path:
        try:
            target_name = resolve_collection_name(
                collection_name=collection_name,
                session_id=session_id,
                project_path=project_path,
            )
        except ValueError:
            target_name = None

    active_collection = None
    if target_name:
        try:
            col_obj = chroma_client.get_collection(name=target_name)
            data = col_obj.get(include=["metadatas"])
            metadatas = data.get("metadatas") or []

            by_type: dict = {}
            by_language: dict = {}
            files_map: dict = {}
            areas_map: dict = {}

            def _classify_area(path_str: str, lang_str: str) -> str:
                low = path_str.replace("\\", "/").lower()
                if low.endswith(".md") or "/docs/" in low or "readme" in low:
                    return "Documentation"
                if "extension" in low or "manifest" in low:
                    return "Browser Extension"
                if "backend" in low or "server" in low or "routes" in low or "models" in low or lang_str == "python":
                    return "Backend & API"
                if "frontend" in low or "components" in low or "pages" in low or lang_str in ("html", "css", "tsx"):
                    return "Frontend & UI"
                if lang_str == "json" or "config" in low:
                    return "Configuration"
                return "Core Source"

            for meta in metadatas:
                m = meta or {}
                ctype = str(m.get("chunk_type", "module"))
                lang = str(m.get("language", "text"))
                fpath = str(m.get("file_path", "unknown"))
                sym = str(m.get("name", "")).strip()
                clean_sym = "" if (not sym or sym.lower() == "anonymous" or sym.endswith(" imports") or " (part " in sym) else sym

                by_type[ctype] = by_type.get(ctype, 0) + 1
                by_language[lang] = by_language.get(lang, 0) + 1

                if fpath not in files_map:
                    norm = fpath.replace("\\", "/")
                    parts = norm.split("/")
                    short_name = parts[-1] if parts else fpath
                    parent_dir = "/".join(parts[-3:-1]) if len(parts) > 2 else (parts[0] if len(parts) == 2 else "")
                    area = _classify_area(fpath, lang)
                    files_map[fpath] = {
                        "file_path": fpath,
                        "short_name": short_name,
                        "folder": parent_dir,
                        "area": area,
                        "language": lang,
                        "chunks": 0,
                        "symbols": [],
                    }
                    if area not in areas_map:
                        areas_map[area] = {"area": area, "files": 0, "chunks": 0, "highlights": []}
                    areas_map[area]["files"] += 1

                files_map[fpath]["chunks"] += 1
                areas_map[files_map[fpath]["area"]]["chunks"] += 1
                if clean_sym and clean_sym not in files_map[fpath]["symbols"] and len(files_map[fpath]["symbols"]) < 6:
                    files_map[fpath]["symbols"].append(clean_sym)
                if clean_sym and clean_sym not in areas_map[files_map[fpath]["area"]]["highlights"] and len(areas_map[files_map[fpath]["area"]]["highlights"]) < 6:
                    areas_map[files_map[fpath]["area"]]["highlights"].append(clean_sym)

            files_list = sorted(files_map.values(), key=lambda x: (-x["chunks"], x["file_path"]))
            areas_list = sorted(areas_map.values(), key=lambda x: (-x["files"], x["area"]))
            active_collection = {
                "name": target_name,
                "total_chunks": len(metadatas),
                "total_files": len(files_list),
                "by_type": by_type,
                "by_language": by_language,
                "project_areas": areas_list,
                "files": files_list,
            }
        except Exception:
            active_collection = None

    return {
        "storage_path": str(Path(CHROMA_PERSIST_DIR).resolve()),
        "embed_model": EMBED_MODEL,
        "total_collections": len(collections_summary),
        "total_chunks": total_chunks,
        "collections": collections_summary,
        "active_collection": active_collection,
    }


@app.post("/retrieve")
def retrieve_chunks_endpoint(req: AskRequest):
    """Retrieve the top-K relevant code chunks from ChromaDB without calling the LLM."""
    try:
        col_name = resolve_collection_name(
            collection_name=req.collection_name,
            session_id=req.session_id,
            project_path=req.project_path,
        )
        chunks = retrieve(query=req.question, collection_name=col_name, top_k=req.top_k)
        return {
            "collection_name": col_name,
            "query": req.question,
            "chunks": chunks,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Retrieval failed: {str(e)}")


@app.post("/ask")
def ask_endpoint(req: AskRequest):
    """
    RAG pipeline:
    1. If casual greeting/chat, reply naturally without injecting code chunks
    2. Otherwise retrieve top-K code chunks from ChromaDB using nomic-embed-text
    3. Build grounded prompt and return/stream answer from Qwen3:8b via Ollama
    """
    try:
        if is_casual_chat(req.question):
            reply = instant_casual_reply(req.question)
            if req.stream:
                return StreamingResponse(
                    iter([reply]),
                    media_type="text/plain; charset=utf-8",
                )
            return {
                "collection_name": req.collection_name or "",
                "question": req.question,
                "answer": reply,
                "sources": [],
            }

        col_name = resolve_collection_name(
            collection_name=req.collection_name,
            session_id=req.session_id,
            project_path=req.project_path,
        )
        chunks = retrieve(query=req.question, collection_name=col_name, top_k=req.top_k)
        messages = build_prompt(question=req.question, chunks=chunks)

        if req.stream:
            return StreamingResponse(
                stream_llm(messages, think=False),
                media_type="text/plain; charset=utf-8",
            )

        answer = ask_llm(messages, think=False)
        return {
            "collection_name": col_name,
            "question": req.question,
            "answer": answer,
            "sources": [
                {
                    "file_path": c["file_path"],
                    "name": c["name"],
                    "chunk_type": c["chunk_type"],
                    "lines": f"{c['start_line']}-{c['end_line']}",
                    "similarity": c["similarity"],
                }
                for c in chunks
            ],
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"RAG query failed: {str(e)}")


@app.get("/providers")
def list_providers_endpoint(probe: bool = False):
    """
    List all AI providers (Ollama, Gemini, OpenAI, DeepSeek) and Sarvam STT,
    clearly distinguishing configured, available, and unavailable providers.
    """
    return get_providers_status(probe=probe)


@app.post("/viva/start")
def viva_start_endpoint(req: StartVivaRequest):
    """
    Generate and validate the complete project-oriented viva question set
    before starting the Viva Mode session.
    """
    try:
        col_name = req.collection_name
        if not col_name and not req.session_id and req.project_path:
            col_name = resolve_collection_name(project_path=req.project_path)
        return start_viva_exam(
            session_id=req.session_id,
            collection_name=col_name,
            project_path=req.project_path,
            difficulty=req.difficulty,
            num_questions=req.num_questions,
            provider_id=req.provider,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to start Viva session: {str(e)}")


@app.post("/viva/reviva/start")
def viva_reviva_start_endpoint(req: StartRevivaRequest):
    """
    Start a targeted Re-Viva session on only the weak/unanswered concepts
    from a completed session, generating fresh non-duplicate questions.
    """
    try:
        return start_reviva_exam(
            source_session_id=req.source_session_id,
            difficulty=req.difficulty,
            provider_id=req.provider,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to start Re-Viva: {str(e)}")


@app.post("/speech/transcribe")
async def speech_transcribe_endpoint(
    file: UploadFile = File(...),
    language: str = Form("unknown"),
):
    """
    Transcribe spoken student answers using Sarvam AI Speech-to-Text.
    Supports English (en-IN), Hindi (hi-IN), Kannada (kn-IN), and Auto-detect (unknown).
    """
    try:
        audio_bytes = await file.read()
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Recorded audio is empty.")
        return transcribe_audio_with_sarvam(
            audio_bytes=audio_bytes,
            filename=file.filename or "recording.webm",
            content_type=file.content_type or "audio/webm",
            language_code=language,
        )
    except ProviderError as e:
        status = e.status_code or (400 if e.category == "not_configured" else 502)
        raise HTTPException(status_code=status, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Speech transcription failed: {str(e)}")


@app.get("/viva/question")
def viva_question_endpoint(
    collection_name: Optional[str] = None,
    session_id: Optional[str] = None,
    project_path: Optional[str] = None,
    difficulty: str = "Medium",
    provider: Optional[str] = None,
):
    """
    Generate a fresh project-oriented viva question from ChromaDB.
    """
    try:
        col_name = resolve_collection_name(
            collection_name=collection_name,
            session_id=session_id,
            project_path=project_path,
        )
        return generate_question(
            collection_name=col_name,
            session_id=session_id,
            difficulty=difficulty,
            provider_id=provider,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Question generation failed: {str(e)}")


@app.post("/viva/evaluate")
def viva_evaluate_endpoint(req: EvaluateRequest):
    """
    Evaluate the student's answer on Correctness, Understanding, Relevance, and Completeness.
    Also records the result into the active session if session_id is present.
    """
    try:
        result = evaluate_answer(
            question=req.question,
            student_answer=req.student_answer,
            code_chunk=req.code_chunk,
            question_id=req.question_id,
            session_id=req.session_id,
            file_path=req.file_path,
            symbol_name=req.symbol_name,
            provider_id=req.provider,
            expected_concepts=req.expected_concepts,
            project_context=req.project_context,
            difficulty=req.difficulty or "medium",
        )
        sid = req.session_id or result.get("session_id")
        if sid:
            record_answer(sid, result, req.student_answer)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {str(e)}")


@app.post("/viva/reset")
def viva_reset_endpoint(session_key: str):
    """Reset asked-question history for a session or collection."""
    reset_viva_history(session_key)
    return {"status": "reset", "session_key": session_key}


@app.post("/session/start")
def session_start_endpoint(req: StartSessionRequest):
    """Create a new viva session, index the project, and return session_id."""
    try:
        file_dicts = (
            [{"path": f.path, "content": f.content} for f in req.files]
            if req.files is not None
            else None
        )
        return start_session(
            project_path=req.project_path,
            project_name=req.project_name,
            files=file_dicts,
            re_index=req.re_index,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to start session: {str(e)}")


@app.get("/sessions")
def list_sessions_endpoint():
    """List all saved viva session reports."""
    return {"sessions": list_saved_sessions()}


@app.get("/performance/history")
def performance_history_endpoint(project_path: Optional[str] = None):
    """Return cross-session performance tracking metrics, criterion averages, and progress timeline."""
    return get_performance_history(project_path=project_path)


@app.get("/session/{session_id}")
def get_session_endpoint(session_id: str):
    """Return current state of an active or saved session."""
    try:
        return get_session(session_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/session/{session_id}/gaps")
def get_session_gaps_endpoint(session_id: str):
    """Return Knowledge-Gap Detection diagnostics and counter/overcome guidance for a session."""
    try:
        return detect_knowledge_gaps(session_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/session/{session_id}/end")
def end_session_endpoint(session_id: str):
    """Finalize session, generate summary report, and save JSON report to disk."""
    try:
        return end_session(session_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to end session: {str(e)}")


def _get_desktop_dir() -> Path:
    onedrive_desktop = Path.home() / "OneDrive" / "Desktop"
    if onedrive_desktop.exists():
        return onedrive_desktop
    desktop = Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    return desktop


def _read_dir_nodes(dir_path: Path) -> List[dict]:
    entries = []
    try:
        items = list(dir_path.iterdir())
    except OSError as e:
        raise HTTPException(status_code=400, detail=f"Cannot read directory: {e}")

    items.sort(key=lambda p: (not p.is_dir(), p.name.lower()))
    for item in items:
        if item.is_dir():
            entries.append({
                "id": str(item),
                "name": item.name,
                "path": str(item),
                "kind": "directory",
                "children": None,
                "loaded": False,
                "isBackendNode": True,
            })
        else:
            entries.append({
                "id": str(item),
                "name": item.name,
                "path": str(item),
                "kind": "file",
                "isBackendNode": True,
            })
    return entries


@app.post("/clone")
def clone_repository_endpoint(req: CloneRequest):
    """Clone a GitHub/Git repository directly into the user's Desktop folder."""
    url = req.repo_url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="Repository URL cannot be empty.")

    if not re.match(r"^(https?://|git@|ssh://)", url):
        if "github.com/" in url:
            url = f"https://{url}"
        else:
            raise HTTPException(status_code=400, detail="Please enter a valid Git repository URL.")

    raw_name = url.rstrip("/").split("/")[-1]
    repo_name = re.sub(r"\.git$", "", raw_name) or "cloned-repo"
    repo_name = re.sub(r"[^a-zA-Z0-9._-]", "-", repo_name)

    desktop = _get_desktop_dir()
    target_dir = desktop / repo_name
    counter = 2
    while target_dir.exists():
        target_dir = desktop / f"{repo_name}-{counter}"
        counter += 1

    try:
        proc = subprocess.run(
            ["git", "clone", url, str(target_dir)],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Git clone timed out after 3 minutes.")
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="Git is not installed or not on PATH.")

    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or "Git clone failed.").strip()
        raise HTTPException(status_code=400, detail=err_msg)

    return {
        "status": "cloned",
        "repo_name": target_dir.name,
        "cloned_path": str(target_dir),
    }


@app.get("/workspace/tree")
def workspace_tree_endpoint(path: str):
    """Return the root workspace node with top-level children for ExplorerSidebar."""
    root = Path(path).resolve()
    if not root.exists() or not root.is_dir():
        raise HTTPException(status_code=404, detail=f"Folder not found: {path}")
    return {
        "id": str(root),
        "name": root.name,
        "path": str(root),
        "kind": "directory",
        "children": _read_dir_nodes(root),
        "loaded": True,
        "isBackendNode": True,
    }


@app.get("/workspace/children")
def workspace_children_endpoint(path: str):
    """Return direct children of a directory on disk."""
    target = Path(path).resolve()
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Folder not found: {path}")
    return {"children": _read_dir_nodes(target)}


IMAGE_PREVIEW_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".avif", ".svg"
}


@app.get("/workspace/file")
def workspace_file_endpoint(path: str):
    """Return text content or base64 image preview data for a file on disk."""
    target = Path(path).resolve()
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")

    size = target.stat().st_size
    ext = target.suffix.lower()

    if ext in IMAGE_PREVIEW_EXTS:
        if size > 15 * 1024 * 1024:
            return {"kind": "binary", "content": f"// Image is too large to preview ({target.name})", "size": size}
        raw_bytes = target.read_bytes()
        mime_type, _ = mimetypes.guess_type(target.name)
        if ext == ".svg":
            mime_type = "image/svg+xml"
        mime_type = mime_type or "application/octet-stream"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        svg_text = raw_bytes.decode("utf-8", errors="replace") if ext == ".svg" and size <= 512 * 1024 else ""
        return {
            "kind": "image",
            "dataUrl": f"data:{mime_type};base64,{b64}",
            "mimeType": mime_type,
            "content": svg_text,
            "size": size,
        }

    if size > 2 * 1024 * 1024:
        return {"kind": "text", "content": f"// File is too large to preview ({target.name})", "size": size}
    return {"kind": "text", "content": target.read_text(encoding="utf-8", errors="replace"), "size": size}


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    host = os.getenv("HOST", "127.0.0.1")
    uvicorn.run("main:app", host=host, port=port, reload=True)
