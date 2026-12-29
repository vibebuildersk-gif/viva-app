import json
import os
import random
import re
import uuid
from typing import Any, Dict, List, Optional, Set

import chromadb
from dotenv import load_dotenv

from providers import generate_completion
from rag import retrieve_project_context

load_dotenv()

CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

# In-memory tracking of asked chunk/question IDs per session
_ASKED_CHUNKS: Dict[str, Set[str]] = {}
# In-memory cache of generated questions by question_id for evaluation
_QUESTION_STORE: Dict[str, Dict[str, Any]] = {}

VALID_DIFFICULTIES = {"Easy", "Medium", "Hard"}
VALID_COUNTS = {10, 20, 30}

_STOPWORDS = {
    "the", "a", "an", "in", "on", "at", "to", "for", "of", "and", "or", "is", "are",
    "was", "were", "how", "what", "why", "does", "do", "did", "can", "could", "would",
    "your", "you", "this", "that", "these", "those", "with", "from", "into", "about",
    "project", "application", "system", "app", "explain", "describe", "used", "use",
}

_FORBIDDEN_CODE_PATTERNS = [
    re.compile(r"\bwhy\s+is\s+this\s+(for|while)?\s*loop\b", re.I),
    re.compile(r"\bwhy\s+is\s+this\s+if\s+condition\b", re.I),
    re.compile(r"\bexplain\s+(a\s+|the\s+)?particular\s+(code\s+)?line\b", re.I),
    re.compile(r"\bon\s+line\s+\d+\b", re.I),
    re.compile(r"\blines?\s+\d+\s*-\s*\d+\b", re.I),
    re.compile(r"\bwhat\s+does\s+line\s+\d+\b", re.I),
    re.compile(r"\bvariable\s+named?\b", re.I),
    re.compile(r"\bsyntax\s+of\s+this\b", re.I),
]


def _get_asked_set(session_key: str) -> Set[str]:
    if session_key not in _ASKED_CHUNKS:
        _ASKED_CHUNKS[session_key] = set()
    return _ASKED_CHUNKS[session_key]


def reset_viva_history(session_key: str) -> None:
    """Clear asked-chunk history for a session or collection."""
    _ASKED_CHUNKS.pop(session_key, None)


def compute_distribution(total: int) -> Dict[str, int]:
    """
    Compute exact target question counts summing to `total`:
    - 50% features (project features and functionality)
    - 30% implementation (feature working, design decisions & implementation)
    - 10% technologies (frontend, backend & programming technologies)
    - 10% architecture (database & system architecture)
    """
    features = round(total * 0.50)
    implementation = round(total * 0.30)
    technologies = round(total * 0.10)
    architecture = total - (features + implementation + technologies)
    if architecture < 1 and total >= 4:
        architecture = 1
        features -= 1
    return {
        "features": features,
        "implementation": implementation,
        "technologies": technologies,
        "architecture": architecture,
    }


def _normalize_tokens(text: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) > 2 and w not in _STOPWORDS}


def _is_code_level_question(question_text: str) -> bool:
    return any(pat.search(question_text or "") for pat in _FORBIDDEN_CODE_PATTERNS)


def _is_duplicate_question(candidate: str, existing_questions: List[str]) -> bool:
    c_tokens = _normalize_tokens(candidate)
    if len(c_tokens) < 3:
        return True
    for prev in existing_questions:
        if candidate.strip().lower() == prev.strip().lower():
            return True
        p_tokens = _normalize_tokens(prev)
        if not p_tokens:
            continue
        intersection = len(c_tokens & p_tokens)
        union = len(c_tokens | p_tokens)
        if union > 0 and (intersection / union) >= 0.55:
            return True
    return False


def _parse_json_safe(raw_text: str) -> Any:
    cleaned = (raw_text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
        if match:
            return json.loads(match.group(0))
        raise


def _difficulty_guidance(difficulty: str) -> str:
    if difficulty == "Easy":
        return (
            "EASY difficulty: Focus on core project objectives, main user-facing features, "
            "basic user workflows, and what technologies were chosen at a high level."
        )
    if difficulty == "Hard":
        return (
            "HARD difficulty: Focus on architectural trade-offs, system integration bottlenecks, "
            "error handling, state/data consistency, scalability, security boundaries, and why "
            "alternative designs or technologies were not chosen."
        )
    return (
        "MEDIUM difficulty: Focus on how each feature works end-to-end, implementation design "
        "decisions, frontend-backend communication, data flow, and problem-solving rationale."
    )


def _request_question_batch(
    project_context: str,
    counts: Dict[str, int],
    difficulty: str,
    existing_questions: List[str],
    provider_id: Optional[str],
) -> Dict[str, Any]:
    total_batch = sum(counts.values())
    avoid_block = ""
    if existing_questions:
        avoid_lines = "\n".join(f"- {q}" for q in existing_questions[-25:])
        avoid_block = f"\nAlready asked/generated questions (DO NOT repeat or paraphrase):\n{avoid_lines}\n"

    system_prompt = (
        "You are a senior college external viva examiner conducting an oral project examination.\n"
        "Generate project-oriented viva questions based STRICTLY on the provided project information.\n\n"
        "STRICT RULES:\n"
        "1. Ask about project features, functionality, user workflows, design decisions, technologies, and system architecture.\n"
        "2. NEVER ask code-line or micro-syntax questions (DO NOT ask 'why is this loop used', 'why this if condition', "
        "'explain line X', or 'what does this individual helper function return').\n"
        "3. NEVER invent features, databases, or frameworks that are not present in the project context.\n"
        "4. Each question must be unique, clear, and sound like a real college viva examiner.\n"
        f"5. {_difficulty_guidance(difficulty)}\n\n"
        "Return a valid JSON object with a single key `questions` containing an array of objects, each with:\n"
        '  "category": one of "features", "implementation", "technologies", "architecture",\n'
        '  "topic": short 2-5 word topic name (e.g. "GitHub Repo Cloning", "RAG Retrieval Pipeline"),\n'
        '  "question": the viva question text,\n'
        '  "reference_files": array of 1-3 relevant file paths from the project.'
    )

    user_prompt = (
        f"Generate EXACTLY {total_batch} unique {difficulty}-level viva questions with this distribution:\n"
        f"- {counts['features']} questions on `features` (project purpose, implemented features, problems solved, user workflows)\n"
        f"- {counts['implementation']} questions on `implementation` (how features work, design decisions, data flow)\n"
        f"- {counts['technologies']} questions on `technologies` (frontend/backend/AI/programming tech choices & why)\n"
        f"- {counts['architecture']} questions on `architecture` (database/vector storage, API communication, system integration)\n"
        f"{avoid_block}\n"
        f"### ACTUAL PROJECT CONTEXT\n{project_context}"
    )

    resp = generate_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider_id=provider_id,
        json_mode=True,
        max_tokens=3000,
        temperature=0.35,
        allow_fallback=True,
    )
    return resp


def generate_viva_question_set(
    collection_name: str,
    num_questions: int = 10,
    difficulty: str = "Medium",
    provider_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate, validate, and deduplicate a complete project-oriented viva question set
    before starting a Viva Mode session.
    """
    diff = difficulty if difficulty in VALID_DIFFICULTIES else "Medium"
    target_count = int(num_questions) if int(num_questions) in VALID_COUNTS else max(5, min(30, int(num_questions)))
    session_key = session_id or collection_name

    project_info = retrieve_project_context(collection_name)
    if not project_info["sufficient_info"]:
        raise ValueError(
            "Insufficient project information indexed in ChromaDB. "
            "Please open a project folder containing source code or documentation first."
        )

    project_context = project_info["context_text"]
    total_dist = compute_distribution(target_dist := target_count)

    accepted: List[Dict[str, Any]] = []
    seen_texts: List[str] = []
    provider_used = None
    model_used = None
    fallback_from = None
    fallback_reason = None

    # Generate in batches (with +2 buffer to avoid extra round-trips on dedup)
    remaining_dist = dict(total_dist)
    max_rounds = 3
    round_num = 0

    while len(accepted) < target_dist and round_num < max_rounds:
        round_num += 1
        needed = target_dist - len(accepted)
        batch_size = min(12, needed + (2 if needed >= 3 else 1))

        # Allocate batch counts proportionally from remaining_dist
        batch_counts = {"features": 0, "implementation": 0, "technologies": 0, "architecture": 0}
        rem_sum = sum(remaining_dist.values())
        if rem_sum <= 0:
            batch_counts = compute_distribution(batch_size)
        else:
            assigned = 0
            for cat in ("features", "implementation", "technologies", "architecture"):
                if assigned >= batch_size:
                    break
                take = min(remaining_dist[cat], max(0, round(batch_size * remaining_dist[cat] / rem_sum)))
                batch_counts[cat] = take
                assigned += take
            while assigned < batch_size:
                best_cat = max(remaining_dist, key=lambda k: remaining_dist[k] - batch_counts[k])
                batch_counts[best_cat] += 1
                assigned += 1

        llm_res = _request_question_batch(
            project_context=project_context,
            counts=batch_counts,
            difficulty=diff,
            existing_questions=seen_texts,
            provider_id=provider_used or provider_id,
        )

        provider_used = llm_res["provider_used"]
        model_used = llm_res["model_used"]
        if llm_res.get("fallback_from") and not fallback_from:
            fallback_from = llm_res["fallback_from"]
            fallback_reason = llm_res.get("fallback_reason")

        try:
            parsed = _parse_json_safe(llm_res["text"])
            raw_list = parsed.get("questions", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        except Exception:
            raw_list = []

        # First pass: accept items that fit remaining category quotas so 50/30/10/10 holds strictly
        deferred: List[Dict[str, Any]] = []
        for item in raw_list:
            if len(accepted) >= target_dist:
                break
            if not isinstance(item, dict):
                continue
            q_text = str(item.get("question", "")).strip()
            if len(q_text) < 15 or _is_code_level_question(q_text) or _is_duplicate_question(q_text, seen_texts):
                continue

            cat = str(item.get("category", "features")).strip().lower()
            if cat not in ("features", "implementation", "technologies", "architecture"):
                cat = "features"

            if remaining_dist.get(cat, 0) <= 0:
                deferred.append(item)
                continue

            topic = str(item.get("topic", "Project Feature")).strip()[:60]
            refs = item.get("reference_files", [])
            if not isinstance(refs, list):
                refs = [str(refs)] if refs else []
            refs = [str(r) for r in refs[:4]]

            qid = str(uuid.uuid4())[:8]
            q_record = {
                "question_id": qid,
                "index": len(accepted) + 1,
                "session_id": session_key,
                "collection_name": collection_name,
                "category": cat,
                "topic": topic,
                "difficulty": diff,
                "question": q_text,
                "reference_files": refs,
                "project_context": project_context[:6000],
            }
            accepted.append(q_record)
            seen_texts.append(q_text)
            _QUESTION_STORE[qid] = q_record
            remaining_dist[cat] -= 1

        # Second pass only on final round if slots remain
        if round_num == max_rounds and len(accepted) < target_dist:
            for item in deferred:
                if len(accepted) >= target_dist:
                    break
                q_text = str(item.get("question", "")).strip()
                if _is_duplicate_question(q_text, seen_texts):
                    continue
                cat = str(item.get("category", "features")).strip().lower()
                if cat not in ("features", "implementation", "technologies", "architecture"):
                    cat = "features"
                topic = str(item.get("topic", "Project Feature")).strip()[:60]
                refs = item.get("reference_files", [])
                if not isinstance(refs, list):
                    refs = [str(refs)] if refs else []
                refs = [str(r) for r in refs[:4]]
                qid = str(uuid.uuid4())[:8]
                q_record = {
                    "question_id": qid,
                    "index": len(accepted) + 1,
                    "session_id": session_key,
                    "collection_name": collection_name,
                    "category": cat,
                    "topic": topic,
                    "difficulty": diff,
                    "question": q_text,
                    "reference_files": refs,
                    "project_context": project_context[:6000],
                }
                accepted.append(q_record)
                seen_texts.append(q_text)
                _QUESTION_STORE[qid] = q_record

    if not accepted:
        raise RuntimeError("Failed to generate valid project-oriented viva questions.")

    return {
        "session_id": session_key,
        "collection_name": collection_name,
        "difficulty": diff,
        "requested_questions": target_count,
        "total_questions": len(accepted),
        "distribution": {
            cat: sum(1 for q in accepted if q["category"] == cat)
            for cat in ("features", "implementation", "technologies", "architecture")
        },
        "provider_used": provider_used,
        "model_used": model_used,
        "fallback_from": fallback_from,
        "fallback_reason": fallback_reason,
        "questions": [
            {
                "question_id": q["question_id"],
                "index": q["index"],
                "category": q["category"],
                "topic": q["topic"],
                "difficulty": q["difficulty"],
                "question": q["question"],
                "reference_files": q["reference_files"],
            }
            for q in accepted
        ],
    }


def _pick_chunk(collection_name: str, session_key: str) -> Dict[str, Any]:
    """Fallback single-chunk picker for legacy GET /viva/question calls."""
    chroma_client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
    collection = chroma_client.get_collection(name=collection_name)

    data = collection.get(include=["documents", "metadatas"])
    ids: List[str] = data.get("ids", [])
    docs: List[str] = data.get("documents", [])
    metas: List[Dict[str, Any]] = data.get("metadatas", [])

    if not ids:
        raise ValueError(f"Collection '{collection_name}' has no indexed project data.")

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

    priority = [c for c in candidates if c["chunk_type"] in ("doc", "class", "function", "module") and len(c["code"].strip()) > 40]
    pool = priority if priority else candidates
    asked = _get_asked_set(session_key)
    unasked = [c for c in pool if c["id"] not in asked]
    if not unasked:
        asked.clear()
        unasked = pool

    chosen = random.choice(unasked)
    asked.add(chosen["id"])
    return chosen


def generate_question(
    collection_name: str,
    session_id: Optional[str] = None,
    difficulty: str = "Medium",
    provider_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate one project-oriented viva question using centralized provider management
    (used if calling GET /viva/question directly outside batch start).
    """
    session_key = session_id or collection_name
    project_info = retrieve_project_context(collection_name, max_chars=7000)

    system_prompt = (
        "You are a college external viva examiner. Generate ONE project-oriented viva question "
        "about a feature, design decision, workflow, technology choice, or architecture in this project. "
        "Do NOT ask code-line or loop/if-condition syntax questions. Output ONLY the question text."
    )
    user_prompt = (
        f"Difficulty: {difficulty}\n\n"
        f"### Project Context\n{project_info['context_text']}"
    )

    llm_res = generate_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider_id=provider_id,
        json_mode=False,
        max_tokens=200,
        temperature=0.4,
        allow_fallback=True,
    )

    question_id = str(uuid.uuid4())[:8]
    record = {
        "question_id": question_id,
        "session_id": session_key,
        "collection_name": collection_name,
        "category": "features",
        "topic": "Project Feature",
        "difficulty": difficulty,
        "question": llm_res["text"],
        "reference_files": project_info["file_list"][:3],
        "project_context": project_info["context_text"][:6000],
        "provider_used": llm_res["provider_used"],
        "model_used": llm_res["model_used"],
        "fallback_from": llm_res.get("fallback_from"),
    }
    _QUESTION_STORE[question_id] = record
    return record


def _clamp_score(val: Any) -> int:
    try:
        return max(0, min(10, int(round(float(val)))))
    except (TypeError, ValueError):
        return 0


def _parse_evaluation_json(raw_text: str) -> Dict[str, Any]:
    """Extract rubric JSON object from LLM output safely."""
    try:
        parsed = _parse_json_safe(raw_text)
        if not isinstance(parsed, dict):
            raise ValueError("Not a JSON object")
    except Exception:
        parsed = {
            "score": 5,
            "verdict": "Partially Correct",
            "criteria": {"correctness": 5, "understanding": 5, "relevance": 5, "completeness": 5},
            "feedback": raw_text,
            "ideal_answer": "",
        }

    raw_criteria = parsed.get("criteria") if isinstance(parsed.get("criteria"), dict) else {}
    criteria = {
        "correctness": _clamp_score(raw_criteria.get("correctness", parsed.get("score", 5))),
        "understanding": _clamp_score(raw_criteria.get("understanding", parsed.get("score", 5))),
        "relevance": _clamp_score(raw_criteria.get("relevance", parsed.get("score", 5))),
        "completeness": _clamp_score(raw_criteria.get("completeness", parsed.get("score", 5))),
    }

    if "score" in parsed:
        score = _clamp_score(parsed.get("score"))
    else:
        score = round(sum(criteria.values()) / 4)

    verdict = str(parsed.get("verdict", "")).strip()
    if verdict not in ("Correct", "Partially Correct", "Incorrect"):
        if score >= 7:
            verdict = "Correct"
        elif score >= 4:
            verdict = "Partially Correct"
        else:
            verdict = "Incorrect"

    return {
        "score": score,
        "verdict": verdict,
        "criteria": criteria,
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
    provider_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Evaluate a student's typed or spoken viva answer based on:
    Correctness, Understanding, Relevance, and Completeness.
    Uses actual project context and accepts natural explanations in the student's own words.
    """
    topic = "Project Concept"
    category = "features"
    difficulty = "Medium"
    project_context = code_chunk or ""
    reference_files: List[str] = []

    if question_id and question_id in _QUESTION_STORE:
        stored = _QUESTION_STORE[question_id]
        question = question or stored["question"]
        session_id = session_id or stored.get("session_id")
        topic = stored.get("topic", topic)
        category = stored.get("category", category)
        difficulty = stored.get("difficulty", difficulty)
        reference_files = stored.get("reference_files", [])
        if not project_context:
            project_context = stored.get("project_context") or stored.get("chunk", {}).get("code", "")
        if not file_path:
            file_path = ", ".join(reference_files) if reference_files else stored.get("chunk", {}).get("file_path", "")
        if not symbol_name:
            symbol_name = topic or stored.get("chunk", {}).get("name", "")

    if not question:
        raise ValueError("Provide a valid `question_id` or `question`.")

    system_prompt = (
        "You are a fair, supportive college external viva examiner grading a student's answer.\n"
        "Evaluate the student's response using the actual project context on 4 criteria (each 0–10):\n"
        "1. Correctness: Is the technical explanation accurate for this project?\n"
        "2. Understanding: Does the student understand why and how it works?\n"
        "3. Relevance: Does the answer directly address the question asked?\n"
        "4. Completeness: Are the key points covered?\n\n"
        "IMPORTANT: Do NOT require exact textbook wording or AI-like phrasing. Accept natural, informal, "
        "or spoken explanations (including minor transcription quirks) if the core idea is right. "
        "Give 0-2 if the answer is empty, irrelevant, or clearly wrong.\n\n"
        "Return a valid JSON object with EXACT keys:\n"
        '  "score": integer 0-10,\n'
        '  "verdict": "Correct" | "Partially Correct" | "Incorrect",\n'
        '  "criteria": {"correctness": int, "understanding": int, "relevance": int, "completeness": int},\n'
        '  "feedback": constructive 2-3 sentence feedback explaining strengths and what could be added,\n'
        '  "ideal_answer": concise 2-3 sentence model answer grounded in the actual project.'
    )

    user_prompt = (
        f"Topic: {topic} ({category} | {difficulty})\n"
        f"Relevant Files: {file_path or 'project workspace'}\n\n"
        f"### Project Context\n{project_context[:5000]}\n\n"
        f"### Viva Question\n{question}\n\n"
        f"### Student's Answer\n{student_answer.strip() or '(no answer provided)'}"
    )

    llm_res = generate_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider_id=provider_id,
        json_mode=True,
        max_tokens=500,
        temperature=0.2,
        allow_fallback=True,
    )

    result = _parse_evaluation_json(llm_res["text"])
    result["question_id"] = question_id
    result["session_id"] = session_id
    result["question"] = question
    result["file_path"] = file_path
    result["symbol_name"] = symbol_name
    result["topic"] = topic
    result["category"] = category
    result["difficulty"] = difficulty
    result["provider_used"] = llm_res["provider_used"]
    result["model_used"] = llm_res["model_used"]
    result["fallback_from"] = llm_res.get("fallback_from")
    result["fallback_reason"] = llm_res.get("fallback_reason")
    return result
