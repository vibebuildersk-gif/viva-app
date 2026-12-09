import json
import os
import random
import re
import uuid
from typing import Any, Dict, List, Optional, Set

import chromadb
import ollama
from dotenv import load_dotenv

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:8b")
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

# In-memory tracking of asked chunk IDs per session (so chunks aren't repeated)
_ASKED_CHUNKS: Dict[str, Set[str]] = {}
# In-memory cache of generated questions by question_id for seamless evaluation
_QUESTION_STORE: Dict[str, Dict[str, Any]] = {}


def _get_asked_set(session_key: str) -> Set[str]:
    if session_key not in _ASKED_CHUNKS:
        _ASKED_CHUNKS[session_key] = set()
    return _ASKED_CHUNKS[session_key]


def reset_viva_history(session_key: str) -> None:
    """Clear asked-chunk history for a session or collection."""
    _ASKED_CHUNKS.pop(session_key, None)


def _pick_chunk(collection_name: str, session_key: str) -> Dict[str, Any]:
    """
    Pick an unasked code chunk from ChromaDB, prioritizing functions, methods, and classes.
    Resets history automatically once all eligible chunks have been asked.
    """
    chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    collection = chroma_client.get_collection(name=collection_name)

    data = collection.get(include=["documents", "metadatas"])
    ids: List[str] = data.get("ids", [])
    docs: List[str] = data.get("documents", [])
    metas: List[Dict[str, Any]] = data.get("metadatas", [])

    if not ids:
        raise ValueError(f"Collection '{collection_name}' has no indexed code chunks.")

    candidates = []
    for cid, doc, meta in zip(ids, docs, metas):
        ctype = (meta or {}).get("chunk_type", "module")
        candidates.append({
            "id": cid,
            "code": doc,
            "file_path": (meta or {}).get("file_path", "unknown"),
            "language": (meta or {}).get("language", "text"),
            "chunk_type": ctype,
            "name": (meta or {}).get("name", "unknown"),
            "start_line": (meta or {}).get("start_line", 1),
            "end_line": (meta or {}).get("end_line", 1),
        })

    # Prioritize classes, functions, and methods over imports/module files
    priority = [c for c in candidates if c["chunk_type"] in ("function", "method", "class") and len(c["code"].strip()) > 40]
    pool = priority if priority else [c for c in candidates if c["chunk_type"] != "import"]
    if not pool:
        pool = candidates

    asked = _get_asked_set(session_key)
    unasked = [c for c in pool if c["id"] not in asked]

    if not unasked:
        # All chunks asked once; reset for a fresh round
        asked.clear()
        unasked = pool

    chosen = random.choice(unasked)
    asked.add(chosen["id"])
    return chosen


def generate_question(
    collection_name: str,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Select an unasked code chunk from ChromaDB and ask Qwen3:8b
    to generate one targeted viva question about it.
    """
    session_key = session_id or collection_name
    chunk = _pick_chunk(collection_name, session_key)

    system_prompt = (
        "You are a strict but fair technical viva examiner. "
        "Given a code snippet from a student's project, generate ONE clear, specific viva question "
        "that tests whether the student truly understands how and why their code works. "
        "Reference the file path and function/class name naturally. "
        "Output ONLY the question text—no preamble, no answer, and no numbering."
    )

    user_prompt = (
        f"File: {chunk['file_path']} (lines {chunk['start_line']}-{chunk['end_line']})\n"
        f"Symbol: {chunk['chunk_type']} `{chunk['name']}`\n"
        f"```{chunk['language']}\n{chunk['code']}\n```\n\n"
        "Generate one viva question about this code:"
    )

    ollama_client = ollama.Client(host=OLLAMA_BASE_URL)
    resp = ollama_client.chat(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        stream=False,
    )

    msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
    question_text = (
        msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")
    ).strip()

    question_id = str(uuid.uuid4())[:8]
    record = {
        "question_id": question_id,
        "session_id": session_key,
        "collection_name": collection_name,
        "question": question_text,
        "chunk": chunk,
    }
    _QUESTION_STORE[question_id] = record
    return record


def _parse_evaluation_json(raw_text: str) -> Dict[str, Any]:
    """Extract JSON object from LLM output safely."""
    cleaned = raw_text.strip()
    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if match:
            parsed = json.loads(match.group(0))
        else:
            parsed = {
                "score": 5,
                "verdict": "Partially Correct",
                "feedback": raw_text,
                "ideal_answer": "",
            }

    score = parsed.get("score", 0)
    try:
        score = max(0, min(10, int(round(float(score)))))
    except (TypeError, ValueError):
        score = 0

    verdict = str(parsed.get("verdict", "")).strip()
    if verdict not in ("Correct", "Partially Correct", "Incorrect"):
        if score >= 8:
            verdict = "Correct"
        elif score >= 4:
            verdict = "Partially Correct"
        else:
            verdict = "Incorrect"

    return {
        "score": score,
        "verdict": verdict,
        "feedback": str(parsed.get("feedback", "")).strip(),
        "ideal_answer": str(parsed.get("ideal_answer", "")).strip(),
    }


def evaluate_answer(
    question: Optional[str] = None,
    student_answer: str = "",
    code_chunk: Optional[str] = None,
    question_id: Optional[str] = None,
    session_id: Optional[str] = None,
    file_path: str = "",
    symbol_name: str = "",
) -> Dict[str, Any]:
    """
    Evaluate a student's answer against the original code chunk using Qwen3:8b.
    Can look up question & code_chunk automatically via question_id if stored.
    """
    if question_id and question_id in _QUESTION_STORE:
        stored = _QUESTION_STORE[question_id]
        question = question or stored["question"]
        session_id = session_id or stored.get("session_id")
        if not code_chunk:
            code_chunk = stored["chunk"]["code"]
        file_path = file_path or stored["chunk"]["file_path"]
        symbol_name = symbol_name or stored["chunk"]["name"]

    if not question or not code_chunk:
        raise ValueError("Provide both `question` and `code_chunk` (or a valid `question_id`).")

    system_prompt = (
        "You are an expert technical viva examiner grading a student's oral/written answer "
        "based ONLY on their actual project code. "
        "Return a valid JSON object with exact keys:\n"
        '  "score": integer from 0 to 10,\n'
        '  "verdict": one of "Correct", "Partially Correct", or "Incorrect",\n'
        '  "feedback": 2-3 sentences explaining what the student got right or missed,\n'
        '  "ideal_answer": concise 2-3 sentence model answer referencing the code.\n'
        "Be fair: if the student's answer is empty, irrelevant, or wrong, give 0-2."
    )

    user_prompt = (
        f"File: {file_path or 'unknown'} | Symbol: {symbol_name or 'unknown'}\n"
        f"Code:\n```\n{code_chunk}\n```\n\n"
        f"Viva Question: {question}\n\n"
        f"Student's Answer: {student_answer or '(no answer provided)'}"
    )

    ollama_client = ollama.Client(host=OLLAMA_BASE_URL)
    resp = ollama_client.chat(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        format="json",
        stream=False,
    )

    msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
    raw = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")

    result = _parse_evaluation_json(raw)
    result["question_id"] = question_id
    result["session_id"] = session_id
    result["question"] = question
    result["file_path"] = file_path
    result["symbol_name"] = symbol_name
    return result
