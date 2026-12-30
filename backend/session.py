import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from indexer import index_project, index_uploaded_files
from providers import generate_completion
from viva import generate_viva_question_set, reset_viva_history

load_dotenv()

SESSIONS_DIR = Path(__file__).parent / "sessions"
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

# In-memory active session store keyed by session_id
_SESSIONS: Dict[str, Dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_stats(qa_list: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(qa_list)
    if total == 0:
        return {
            "total_questions": 0,
            "correct_answers": 0,
            "average_score": 0.0,
            "strong_topics": [],
            "weak_topics": [],
        }

    avg = round(sum(item["score"] for item in qa_list) / total, 2)
    correct_count = sum(1 for item in qa_list if item["score"] >= 7 or item.get("verdict") == "Correct")

    strong: List[str] = []
    weak: List[str] = []
    for item in qa_list:
        topic = item.get("topic") or item.get("symbol_name") or item.get("file_path") or "Project Concept"
        cat = item.get("category")
        label = f"{topic} ({cat})" if cat else topic
        if item["score"] >= 7:
            if label not in strong:
                strong.append(label)
        else:
            if label not in weak:
                weak.append(label)

    return {
        "total_questions": total,
        "correct_answers": correct_count,
        "average_score": avg,
        "strong_topics": strong,
        "weak_topics": weak,
    }


def start_session(
    project_path: Optional[str] = None,
    project_name: Optional[str] = None,
    files: Optional[List[Dict[str, str]]] = None,
    re_index: bool = True,
) -> Dict[str, Any]:
    """
    Create a new viva session (UUID), index the project via Tree-sitter + ChromaDB,
    and store initial session state in memory.
    """
    session_id = str(uuid.uuid4())[:12]

    if files is not None:
        label = project_name or "Uploaded Workspace"
        index_result = index_uploaded_files(
            project_name=label,
            files=files,
            session_id=session_id,
            re_index=re_index,
        )
    elif project_path:
        index_result = index_project(
            project_path=project_path,
            session_id=session_id,
            re_index=re_index,
        )
    else:
        raise ValueError("Provide either `project_path` or `files` to start a session.")

    session_data = {
        "session_id": session_id,
        "status": "active",
        "project_path": index_result["project_path"],
        "collection_name": index_result["collection_name"],
        "started_at": _now_iso(),
        "ended_at": None,
        "index_summary": {
            "total_files": index_result["total_files"],
            "chunks_indexed": index_result["chunks_indexed"],
            "languages": index_result["languages"],
            "time_taken_sec": index_result["time_taken_sec"],
        },
        "viva_config": None,
        "viva_questions": [],
        "qa_history": [],
        "average_score": 0.0,
        "report": None,
    }

    _SESSIONS[session_id] = session_data
    return session_data


def start_viva_exam(
    session_id: Optional[str] = None,
    collection_name: Optional[str] = None,
    project_path: Optional[str] = None,
    difficulty: str = "Medium",
    num_questions: int = 10,
    provider_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate and validate the full batch of project-oriented viva questions
    and attach the exam config + questions to the existing session.
    """
    if session_id and session_id in _SESSIONS:
        session = _SESSIONS[session_id]
        col_name = collection_name or session["collection_name"]
    else:
        sid = session_id or str(uuid.uuid4())[:12]
        if not collection_name:
            raise ValueError("Provide `session_id` or `collection_name` to start Viva Mode.")
        col_name = collection_name
        session = {
            "session_id": sid,
            "status": "active",
            "project_path": project_path or collection_name,
            "collection_name": col_name,
            "started_at": _now_iso(),
            "ended_at": None,
            "index_summary": None,
            "viva_config": None,
            "viva_questions": [],
            "qa_history": [],
            "average_score": 0.0,
            "report": None,
        }
        _SESSIONS[sid] = session
        session_id = sid

    # Reset previous viva attempt Q&A while preserving the indexed workspace
    session["qa_history"] = []
    session["average_score"] = 0.0
    session["report"] = None
    session["status"] = "active"
    session["ended_at"] = None

    exam = generate_viva_question_set(
        collection_name=col_name,
        num_questions=num_questions,
        difficulty=difficulty,
        provider_id=provider_id,
        session_id=session_id,
    )

    session["viva_config"] = {
        "difficulty": exam["difficulty"],
        "requested_questions": exam["requested_questions"],
        "total_questions": exam["total_questions"],
        "identified_features": exam.get("identified_features", []),
        "distribution": exam["distribution"],
        "provider_used": exam["provider_used"],
        "model_used": exam["model_used"],
        "fallback_from": exam.get("fallback_from"),
        "fallback_reason": exam.get("fallback_reason"),
    }
    session["viva_questions"] = exam["questions"]

    return {
        "session_id": session_id,
        "collection_name": col_name,
        **session["viva_config"],
        "questions": exam["questions"],
    }


def get_session(session_id: str) -> Dict[str, Any]:
    """Return session state from memory or persisted JSON file."""
    if session_id in _SESSIONS:
        return _SESSIONS[session_id]

    file_path = SESSIONS_DIR / f"{session_id}.json"
    if file_path.exists():
        return json.loads(file_path.read_text(encoding="utf-8"))

    raise FileNotFoundError(f"Session '{session_id}' not found.")


def record_answer(session_id: str, evaluation: Dict[str, Any], student_answer: str) -> Dict[str, Any]:
    """Append an evaluated Q&A entry to an active session and update running score."""
    if session_id not in _SESSIONS:
        return evaluation

    session = _SESSIONS[session_id]
    entry = {
        "question_id": evaluation.get("question_id"),
        "question": evaluation.get("question", ""),
        "category": evaluation.get("category", "features"),
        "topic": evaluation.get("topic") or evaluation.get("symbol_name", "Project Concept"),
        "difficulty": evaluation.get("difficulty", "Medium"),
        "file_path": evaluation.get("file_path", ""),
        "symbol_name": evaluation.get("symbol_name", ""),
        "student_answer": student_answer,
        "score": evaluation.get("score", 0),
        "verdict": evaluation.get("verdict", ""),
        "criteria": evaluation.get("criteria", {}),
        "feedback": evaluation.get("feedback", ""),
        "ideal_answer": evaluation.get("ideal_answer", ""),
        "provider_used": evaluation.get("provider_used", ""),
        "answered_at": _now_iso(),
    }
    session["qa_history"].append(entry)
    stats = _compute_stats(session["qa_history"])
    session["average_score"] = stats["average_score"]
    return session


def _generate_summary_and_suggestions(
    qa_history: List[Dict[str, Any]],
    stats: Dict[str, Any],
    provider_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a structured performance summary and concrete improvement suggestions."""
    if not qa_history:
        return {
            "recommendation": "No questions were answered during this session. Answer at least one question to receive personalized feedback.",
            "suggestions": [
                "Answer questions in Viva Mode to assess your project understanding.",
                "Review your README, architecture, and feature workflows before starting a re-viva.",
            ],
        }

    summary_lines = [
        (
            f"- {q.get('topic', 'Topic')} [{q.get('category', 'feature')}]: "
            f"{q['score']}/10 ({q['verdict']}) | Feedback: {q.get('feedback', '')[:120]}"
        )
        for q in qa_history
    ]
    prompt = (
        f"A student completed a project viva with {stats['correct_answers']} correct answers out of "
        f"{stats['total_questions']} answered questions (average score {stats['average_score']}/10).\n"
        f"Weak topics: {', '.join(stats['weak_topics']) or 'None'}\n"
        f"Strong topics: {', '.join(stats['strong_topics']) or 'None'}\n"
        f"Per-question results:\n" + "\n".join(summary_lines) + "\n\n"
        "Write in clear, simple everyday English (no complex words, and never mention AI models, LLM, Gemini, or Ollama).\n"
        "Return a JSON object with exact keys:\n"
        '  "recommendation": 2-3 simple sentences telling the student how well prepared they are overall,\n'
        '  "suggestions": array of 3-4 short, simple, actionable tips explaining exact areas where they should improve.'
    )

    try:
        is_cloud = (provider_id or "").lower() != "ollama"
        res = generate_completion(
            messages=[
                {
                    "role": "system",
                    "content": "You are a helpful college viva examiner writing a clear, encouraging preparation report in simple English.",
                },
                {"role": "user", "content": prompt},
            ],
            provider_id=provider_id,
            json_mode=True,
            max_tokens=320,
            temperature=0.3,
            allow_fallback=False if is_cloud else True,
            timeout_sec=12.0 if is_cloud else 25.0,
        )
        parsed = json.loads(res["text"])
        rec = str(parsed.get("recommendation", "")).strip()
        sugs = parsed.get("suggestions", [])
        if isinstance(sugs, list) and sugs:
            return {
                "recommendation": rec or "Viva session finished.",
                "suggestions": [str(s).strip() for s in sugs[:5] if str(s).strip()],
            }
    except Exception:
        pass

    fallback_sugs = []
    if stats["weak_topics"]:
        fallback_sugs.append(f"Spend extra time practicing these topics: {', '.join(stats['weak_topics'][:3])}.")
    low_items = [q for q in qa_history if (q.get("score") or 0) < 7 and q.get("feedback")]
    for item in low_items[:2]:
        fallback_sugs.append(f"{item.get('topic', 'Topic')}: {item['feedback']}")
    fallback_sugs.append("Practice explaining why you picked each tool and how features work step by step.")

    rec = (
        "You have a strong understanding of your project and answered most questions clearly."
        if stats["average_score"] >= 7
        else "You know the basics of your project, and practicing the weak areas below will make you much more confident."
    )
    return {"recommendation": rec, "suggestions": fallback_sugs[:4]}


def end_session(session_id: str, provider_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Finalize a viva session, generate the detailed performance report,
    and persist the full session JSON to backend/sessions/<session_id>.json.
    """
    session = get_session(session_id)
    qa_history = session.get("qa_history", [])
    stats = _compute_stats(qa_history)

    viva_cfg = session.get("viva_config") or {}
    preferred_provider = provider_id or viva_cfg.get("provider_used")
    ai_summary = _generate_summary_and_suggestions(qa_history, stats, provider_id=preferred_provider)

    configured_total = viva_cfg.get("total_questions") or stats["total_questions"]

    report = {
        "total_questions": configured_total,
        "answered_questions": stats["total_questions"],
        "correct_answers": stats["correct_answers"],
        "average_score": stats["average_score"],
        "difficulty": viva_cfg.get("difficulty", "Medium"),
        "provider_used": viva_cfg.get("provider_used", ""),
        "strong_topics": stats["strong_topics"],
        "weak_topics": stats["weak_topics"],
        "suggestions": ai_summary["suggestions"],
        "recommendation": ai_summary["recommendation"],
    }

    session["status"] = "ended"
    session["ended_at"] = _now_iso()
    session["average_score"] = stats["average_score"]
    session["report"] = report

    out_path = SESSIONS_DIR / f"{session_id}.json"
    out_path.write_text(json.dumps(session, indent=2), encoding="utf-8")
    session["saved_to"] = str(out_path)

    reset_viva_history(session_id)
    return session


def list_saved_sessions() -> List[Dict[str, Any]]:
    """List all saved session reports from backend/sessions/."""
    items = []
    for fpath in sorted(SESSIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
            items.append({
                "session_id": data.get("session_id"),
                "project_path": data.get("project_path"),
                "status": data.get("status"),
                "started_at": data.get("started_at"),
                "ended_at": data.get("ended_at"),
                "average_score": data.get("average_score", 0.0),
                "total_questions": len(data.get("qa_history", [])),
            })
        except Exception:
            continue
    return items
