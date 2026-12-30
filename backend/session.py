import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from evaluation import CRITERION_KEYS
from indexer import index_project, index_uploaded_files
from providers import generate_completion
from viva import generate_reviva_question_set, generate_viva_question_set, reset_viva_history

EFFICIENCY_THRESHOLD = 70.0
PASSING_QUESTION_SCORE = 7.0

load_dotenv()

SESSIONS_DIR = Path(__file__).parent / "sessions"
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

# In-memory active session store keyed by session_id
_SESSIONS: Dict[str, Dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _entry_score(item: Dict[str, Any]) -> float:
    if "overallScore" in item and isinstance(item["overallScore"], (int, float)):
        return float(item["overallScore"])
    return float(item.get("score", 0))


def _extract_weak_concepts(
    qa_history: List[Dict[str, Any]],
    viva_questions: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Collect weak concepts from:
    1. Answered questions scoring below PASSING_QUESTION_SCORE (< 7.0 / 70%)
    2. Unanswered/skipped questions from the configured viva question set
    Grouped by topic so Re-Viva targets each weak concept without repeating questions.
    """
    grouped: Dict[str, Dict[str, Any]] = {}
    answered_ids = {q.get("question_id") for q in qa_history if q.get("question_id")}
    answered_texts = {str(q.get("question", "")).strip().lower() for q in qa_history if q.get("question")}

    def _add_weak(
        *,
        topic: str,
        category: str,
        question_text: str,
        score: float,
        missing_concepts: List[str],
        mistakes: List[str],
        reference_files: List[str],
    ) -> None:
        clean_topic = (topic or "Project Concept").strip()
        key = clean_topic.lower()
        if key not in grouped:
            grouped[key] = {
                "topic": clean_topic,
                "category": category or "features",
                "score": round(score, 2),
                "previous_questions": [],
                "missing_concepts": [],
                "mistakes": [],
                "reference_files": [],
            }
        bucket = grouped[key]
        bucket["score"] = min(bucket["score"], round(score, 2))
        q_clean = question_text.strip()
        if q_clean and q_clean not in bucket["previous_questions"]:
            bucket["previous_questions"].append(q_clean)
        for mc in missing_concepts:
            if mc and mc not in bucket["missing_concepts"]:
                bucket["missing_concepts"].append(mc)
        for mk in mistakes:
            if mk and mk not in bucket["mistakes"]:
                bucket["mistakes"].append(mk)
        for rf in reference_files:
            if rf and rf not in bucket["reference_files"]:
                bucket["reference_files"].append(rf)

    for item in qa_history:
        score = _entry_score(item)
        if score < PASSING_QUESTION_SCORE:
            topic = item.get("topic") or item.get("symbol_name") or item.get("file_path") or "Project Concept"
            refs = [r.strip() for r in str(item.get("file_path", "")).split(",") if r.strip()]
            _add_weak(
                topic=topic,
                category=item.get("category", "features"),
                question_text=str(item.get("question", "")),
                score=score,
                missing_concepts=list(item.get("missingConcepts") or []),
                mistakes=list(item.get("mistakes") or []),
                reference_files=refs,
            )

    for q in viva_questions or []:
        qid = q.get("question_id")
        qtext = str(q.get("question", "")).strip()
        if (qid and qid in answered_ids) or (qtext.lower() in answered_texts):
            continue
        _add_weak(
            topic=q.get("topic") or "Project Concept",
            category=q.get("category", "features"),
            question_text=qtext,
            score=0.0,
            missing_concepts=[],
            mistakes=["Question was not answered during the viva."],
            reference_files=list(q.get("reference_files") or []),
        )

    return list(grouped.values())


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

    avg = round(sum(_entry_score(item) for item in qa_list) / total, 2)
    correct_count = sum(
        1 for item in qa_list if _entry_score(item) >= PASSING_QUESTION_SCORE or item.get("verdict") == "Correct"
    )

    strong: List[str] = []
    weak: List[str] = []
    for item in qa_list:
        topic = item.get("topic") or item.get("symbol_name") or item.get("file_path") or "Project Concept"
        cat = item.get("category")
        label = f"{topic} ({cat})" if cat else topic
        if _entry_score(item) >= 7:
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
        "score": evaluation.get("score", evaluation.get("overallScore", 0)),
        "verdict": evaluation.get("verdict", ""),
        "criteria": evaluation.get("criteria", {}),
        "feedback": evaluation.get("feedback", ""),
        "ideal_answer": evaluation.get("ideal_answer", ""),
        "provider_used": evaluation.get("provider_used", ""),
        "answered_at": _now_iso(),
    }
    for key in (
        "overallScore",
        "criteria",
        "strengths",
        "mistakes",
        "missingConcepts",
        "improvementSuggestions",
        "scoreLevel",
        "difficulty",
    ):
        if key in evaluation:
            entry[key] = evaluation[key]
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
        f"- {q.get('topic', 'Topic')} [{q.get('category', 'feature')}]: {q['score']}/10 ({q['verdict']})"
        for q in qa_history
    ]
    prompt = (
        f"A student completed a project viva with {stats['correct_answers']} correct answers out of "
        f"{stats['total_questions']} questions (average score {stats['average_score']}/10).\n"
        f"Results:\n" + "\n".join(summary_lines) + "\n\n"
        "Return a JSON object with exact keys:\n"
        '  "recommendation": concise 2-3 sentence overall performance summary,\n'
        '  "suggestions": array of 3-4 short actionable improvement suggestions tailored to the weak topics.'
    )

    try:
        res = generate_completion(
            messages=[
                {"role": "system", "content": "You are a helpful college external viva examiner writing a final evaluation report."},
                {"role": "user", "content": prompt},
            ],
            provider_id=provider_id,
            json_mode=True,
            max_tokens=400,
            temperature=0.3,
            allow_fallback=True,
        )
        parsed = json.loads(res["text"])
        rec = str(parsed.get("recommendation", "")).strip()
        sugs = parsed.get("suggestions", [])
        if isinstance(sugs, list) and sugs:
            return {
                "recommendation": rec or "Session evaluation complete.",
                "suggestions": [str(s).strip() for s in sugs[:5] if str(s).strip()],
            }
    except Exception:
        pass

    fallback_sugs = []
    if stats["weak_topics"]:
        fallback_sugs.append(f"Review the design and end-to-end flow of: {', '.join(stats['weak_topics'][:3])}.")
    fallback_sugs.append("Practice explaining why each frontend and backend technology was chosen for your project.")
    fallback_sugs.append("Be prepared to walk through user workflows and system architecture clearly in your own words.")

    rec = (
        "Strong grasp of your project's features, design choices, and architecture."
        if stats["average_score"] >= 7
        else "Good foundation, with room to strengthen your explanations of system architecture and feature workflows."
    )
    return {"recommendation": rec, "suggestions": fallback_sugs}


def _compute_criterion_averages(qa_history: List[Dict[str, Any]]) -> Dict[str, float]:
    """Compute mean 0-10 score per Phase 2 rubric criterion across evaluated answers."""
    sums: Dict[str, float] = {k: 0.0 for k in CRITERION_KEYS}
    counts: Dict[str, int] = {k: 0 for k in CRITERION_KEYS}
    for item in qa_history:
        crit = item.get("criteria")
        if not isinstance(crit, dict):
            continue
        for k in CRITERION_KEYS:
            val = crit.get(k)
            if isinstance(val, dict) and isinstance(val.get("score"), (int, float)):
                sums[k] += float(val["score"])
                counts[k] += 1
    return {
        k: round(sums[k] / counts[k], 2)
        for k in CRITERION_KEYS
        if counts[k] > 0
    }


def _compute_performance_grade(efficiency_percent: float) -> str:
    if efficiency_percent >= 85.0:
        return "Distinction / Excellent"
    if efficiency_percent >= 70.0:
        return "Proficient / Good"
    if efficiency_percent >= 50.0:
        return "Developing / Needs Improvement"
    return "Needs Intensive Reassessment"


def _build_strengths_analysis(qa_history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Aggregate strong answers (>= 7.0) with concrete evidence for the formal report."""
    grouped: Dict[str, Dict[str, Any]] = {}
    for item in qa_history:
        score = _entry_score(item)
        if score < PASSING_QUESTION_SCORE:
            continue
        topic = (item.get("topic") or item.get("symbol_name") or item.get("file_path") or "Project Concept").strip()
        key = topic.lower()
        strengths_list = [str(s).strip() for s in (item.get("strengths") or []) if str(s).strip()]
        evidence = "; ".join(strengths_list[:2]) if strengths_list else str(item.get("feedback", "")).strip()
        refs = [r.strip() for r in str(item.get("file_path", "")).split(",") if r.strip()]

        if key not in grouped:
            grouped[key] = {
                "topic": topic,
                "category": item.get("category", "features"),
                "score": round(score, 2),
                "evidence": evidence or "Demonstrated accurate understanding of this concept.",
                "reference_files": refs,
            }
        else:
            grouped[key]["score"] = max(grouped[key]["score"], round(score, 2))
            if evidence and evidence not in grouped[key]["evidence"]:
                grouped[key]["evidence"] = f"{grouped[key]['evidence']} | {evidence}"
    return list(grouped.values())


def _build_weaknesses_with_remediation(
    weak_concepts_detail: List[Dict[str, Any]],
    qa_history: List[Dict[str, Any]],
    provider_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Build structured weakness analysis paired directly with actionable 'how_to_overcome'
    guidance and a targeted practice prompt below each weakness.
    """
    if not weak_concepts_detail:
        return []

    # Collect per-topic improvement suggestions already generated during grading
    topic_suggestions: Dict[str, List[str]] = {}
    for item in qa_history:
        topic = (item.get("topic") or item.get("symbol_name") or item.get("file_path") or "").strip().lower()
        if not topic:
            continue
        bucket = topic_suggestions.setdefault(topic, [])
        for sug in item.get("improvementSuggestions") or []:
            text = str(sug).strip()
            if text and text not in bucket:
                bucket.append(text)

    ai_remediation: Dict[str, Dict[str, Any]] = {}
    try:
        weak_summary = [
            {
                "topic": wc["topic"],
                "score": wc["score"],
                "previous_questions": wc.get("previous_questions", [])[:2],
                "missing_concepts": wc.get("missing_concepts", [])[:4],
                "mistakes": wc.get("mistakes", [])[:3],
                "reference_files": wc.get("reference_files", [])[:3],
            }
            for wc in weak_concepts_detail[:8]
        ]
        prompt = (
            "Generate formal weakness analysis and specific remediation steps for each weak viva concept below.\n"
            f"Weak concepts:\n{json.dumps(weak_summary, indent=2)}\n\n"
            "Return valid JSON with a single key `weaknesses` (array matching each `topic`), where each item has:\n"
            '  "topic": exact topic string,\n'
            '  "weakness_analysis": 1-2 sentence formal diagnosis of the gap or misconception,\n'
            '  "how_to_overcome": array of 2-3 specific, practical steps to master this concept in their project,\n'
            '  "practice_focus": 1 concrete self-check question from a fresh angle.'
        )
        res = generate_completion(
            messages=[
                {"role": "system", "content": "You are a senior technical viva mentor writing a formal diagnostic report."},
                {"role": "user", "content": prompt},
            ],
            provider_id=provider_id,
            json_mode=True,
            max_tokens=900,
            temperature=0.3,
            allow_fallback=True,
        )
        parsed = json.loads(res["text"])
        for row in parsed.get("weaknesses", []) if isinstance(parsed, dict) else []:
            if isinstance(row, dict) and row.get("topic"):
                ai_remediation[str(row["topic"]).strip().lower()] = row
    except Exception:
        pass

    results: List[Dict[str, Any]] = []
    for wc in weak_concepts_detail:
        topic = wc["topic"]
        key = topic.lower()
        ai_item = ai_remediation.get(key, {})
        missing = list(wc.get("missing_concepts") or [])
        mistakes = list(wc.get("mistakes") or [])
        refs = list(wc.get("reference_files") or [])

        analysis = str(ai_item.get("weakness_analysis", "")).strip()
        if not analysis:
            if mistakes:
                analysis = f"Scored {wc['score']}/10 on {topic}; key gaps included: {'; '.join(mistakes[:2])}."
            elif missing:
                analysis = f"Scored {wc['score']}/10 on {topic}; explanation missed: {', '.join(missing[:3])}."
            else:
                analysis = f"Scored {wc['score']}/10 on {topic}; needs deeper explanation of design rationale and workflow."

        overcome = [
            str(s).strip()
            for s in (ai_item.get("how_to_overcome") or [])
            if isinstance(s, str) and str(s).strip()
        ]
        if not overcome:
            overcome.extend(topic_suggestions.get(key, [])[:2])
            if missing:
                overcome.append(f"Study and articulate these missing concepts for {topic}: {', '.join(missing[:3])}.")
            if refs:
                overcome.append(f"Walk through the implementation in {', '.join(refs[:2])} and explain how it connects to the rest of the app.")
            if not overcome:
                overcome.append(f"Practice explaining the purpose, key features, and alternatives/trade-offs of {topic} in your own words.")

        practice = str(ai_item.get("practice_focus", "")).strip()
        if not practice:
            practice = f"Explain the core features of {topic}, why it fits your project, and how it differs from alternatives."

        results.append({
            "topic": topic,
            "category": wc.get("category", "features"),
            "score": wc["score"],
            "weakness_analysis": analysis,
            "missing_concepts": missing,
            "mistakes": mistakes,
            "how_to_overcome": overcome[:4],
            "practice_focus": practice,
            "reference_files": refs,
        })
    return results


def _load_saved_sessions_raw(project_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Load saved session JSON payloads sorted chronologically (oldest -> newest)."""
    records: List[Dict[str, Any]] = []
    norm_filter = os.path.normcase(os.path.normpath(project_path)) if project_path else None

    for fpath in SESSIONS_DIR.glob("*.json"):
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        if norm_filter:
            rec_path = data.get("project_path") or ""
            if os.path.normcase(os.path.normpath(rec_path)) != norm_filter:
                continue
        records.append(data)

    records.sort(key=lambda d: str(d.get("ended_at") or d.get("started_at") or ""))
    return records


def get_performance_history(project_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Aggregate cross-session viva scores, efficiency trends, 5-criterion skill averages,
    mastered concepts, and recurring weaknesses for continuous Performance Tracking.
    """
    records = _load_saved_sessions_raw(project_path=project_path)
    if not records:
        return {
            "project_path": project_path,
            "total_sessions": 0,
            "latest_score": 0.0,
            "best_score": 0.0,
            "average_score_overall": 0.0,
            "latest_efficiency": 0.0,
            "best_efficiency": 0.0,
            "score_delta": 0.0,
            "efficiency_delta": 0.0,
            "score_trend": "none",
            "criterion_averages": {},
            "recurring_weaknesses": [],
            "mastered_concepts": [],
            "sessions": [],
        }

    timeline: List[Dict[str, Any]] = []
    all_qa: List[Dict[str, Any]] = []
    weak_history: Dict[str, int] = {}
    mastered_set: List[str] = []
    seen_weak_topics: set = set()

    for data in records:
        rep = data.get("report") or {}
        qa = data.get("qa_history") or []
        all_qa.extend(qa)

        avg_score = float(rep.get("average_score", data.get("average_score", 0.0)) or 0.0)
        eff = float(rep.get("efficiency_percent", round((avg_score / 10.0) * 100.0, 1)) or 0.0)
        weak_detail = rep.get("weak_concepts_detail") or []
        viva_cfg = data.get("viva_config") or {}

        # Track concepts that were previously weak and later scored >= 7.0
        for item in qa:
            t = (item.get("topic") or item.get("symbol_name") or "").strip()
            if not t:
                continue
            if _entry_score(item) >= PASSING_QUESTION_SCORE and t.lower() in seen_weak_topics:
                if t not in mastered_set:
                    mastered_set.append(t)

        for wc in weak_detail:
            t = str(wc.get("topic", "")).strip()
            if t:
                seen_weak_topics.add(t.lower())
                weak_history[t] = weak_history.get(t, 0) + 1

        timeline.append({
            "session_id": data.get("session_id"),
            "parent_session_id": data.get("parent_session_id") or viva_cfg.get("parent_session_id"),
            "mode": data.get("mode") or viva_cfg.get("mode") or "viva",
            "project_path": data.get("project_path"),
            "started_at": data.get("started_at"),
            "ended_at": data.get("ended_at"),
            "average_score": round(avg_score, 2),
            "efficiency_percent": round(eff, 1),
            "total_questions": rep.get("total_questions", len(qa)),
            "answered_questions": rep.get("answered_questions", len(qa)),
            "correct_answers": rep.get("correct_answers", 0),
            "difficulty": rep.get("difficulty", viva_cfg.get("difficulty", "Medium")),
            "weak_count": len(weak_detail),
            "re_viva_required": bool(rep.get("re_viva_required", False)),
        })

    scores = [s["average_score"] for s in timeline]
    effs = [s["efficiency_percent"] for s in timeline]
    latest_score = scores[-1]
    latest_eff = effs[-1]
    score_delta = round(latest_score - scores[-2], 2) if len(scores) >= 2 else 0.0
    eff_delta = round(latest_eff - effs[-2], 1) if len(effs) >= 2 else 0.0

    if len(scores) < 2:
        trend = "baseline"
    elif score_delta >= 0.3 or eff_delta >= 3.0:
        trend = "improving"
    elif score_delta <= -0.3 or eff_delta <= -3.0:
        trend = "declining"
    else:
        trend = "stable"

    mastered_lower = {m.lower() for m in mastered_set}
    recurring = [
        {"topic": t, "occurrences": count}
        for t, count in sorted(weak_history.items(), key=lambda kv: kv[1], reverse=True)
        if t.lower() not in mastered_lower
    ]

    return {
        "project_path": project_path,
        "total_sessions": len(timeline),
        "latest_score": latest_score,
        "best_score": max(scores),
        "average_score_overall": round(sum(scores) / len(scores), 2),
        "latest_efficiency": latest_eff,
        "best_efficiency": max(effs),
        "score_delta": score_delta,
        "efficiency_delta": eff_delta,
        "score_trend": trend,
        "criterion_averages": _compute_criterion_averages(all_qa),
        "recurring_weaknesses": recurring[:8],
        "mastered_concepts": mastered_set,
        "sessions": timeline,
    }


_CRITERION_DISPLAY = {
    "technicalCorrectness": "Technical Correctness",
    "relevance": "Relevance",
    "conceptualUnderstanding": "Conceptual Understanding",
    "reasoning": "Reasoning Ability",
    "completeness": "Completeness",
}


def _build_knowledge_gaps_analysis(
    weaknesses_analysis: List[Dict[str, Any]],
    qa_history: List[Dict[str, Any]],
    prior_history: Dict[str, Any],
    criterion_averages: Dict[str, float],
) -> Dict[str, Any]:
    """
    Build structured Knowledge-Gap Detection diagnostics combining:
    - Weak/unanswered concepts from the completed viva
    - Lowest-scoring 5-criterion rubric dimensions per topic
    - Cross-session recurrence from prior assessment history
    - Concrete 'how_to_counter' strategies and 'how_to_overcome' remediation steps
    """
    prior_weak_counts: Dict[str, int] = {}
    for rw in prior_history.get("recurring_weaknesses") or []:
        t = str(rw.get("topic", "")).strip().lower()
        if t:
            prior_weak_counts[t] = int(rw.get("occurrences", 1))

    # Collect per-topic criterion scores from qa_history
    topic_criteria: Dict[str, Dict[str, float]] = {}
    for item in qa_history:
        topic = (item.get("topic") or item.get("symbol_name") or item.get("file_path") or "").strip().lower()
        crit = item.get("criteria")
        if not topic or not isinstance(crit, dict):
            continue
        bucket = topic_criteria.setdefault(topic, {})
        for k in CRITERION_KEYS:
            val = crit.get(k)
            if isinstance(val, dict) and isinstance(val.get("score"), (int, float)):
                s = float(val["score"])
                bucket[k] = min(bucket[k], s) if k in bucket else s

    gaps: List[Dict[str, Any]] = []
    for w in weaknesses_analysis:
        topic = w["topic"]
        key = topic.lower()
        score = float(w.get("score", 0.0))
        mistakes = list(w.get("mistakes") or [])
        missing = list(w.get("missing_concepts") or [])
        refs = list(w.get("reference_files") or [])
        crit_scores = topic_criteria.get(key, {})

        prior_occ = prior_weak_counts.get(key, 0)
        occurrences = prior_occ + 1
        is_recurring = occurrences > 1

        # Determine root cause / gap type
        is_unattempted = score == 0.0 and any("not answered" in m.lower() for m in mistakes)
        if is_unattempted:
            gap_type = "Unattempted / Skipped"
        elif mistakes or (crit_scores.get("technicalCorrectness", 10.0) < 5.0):
            gap_type = "Technical Misconception"
        elif crit_scores.get("reasoning", 10.0) < 5.5:
            gap_type = "Missing Design Reasoning"
        elif crit_scores.get("conceptualUnderstanding", 10.0) < 6.0:
            gap_type = "Conceptual Understanding Gap"
        else:
            gap_type = "Incomplete Coverage"

        if score < 3.0 or (score < 6.0 and is_recurring):
            severity = "Critical"
        elif score < 5.0 or is_recurring:
            severity = "High"
        else:
            severity = "Moderate"

        weakest_criteria = [
            {"key": k, "label": _CRITERION_DISPLAY.get(k, k), "score": round(v, 2)}
            for k, v in sorted(crit_scores.items(), key=lambda kv: kv[1])
            if v < 7.0
        ][:3]

        how_to_counter: List[str] = []
        if gap_type == "Unattempted / Skipped":
            how_to_counter.append(
                f"Never leave {topic} blank—anchor your answer on the user-facing purpose first, then trace its code flow."
            )
            if refs:
                how_to_counter.append(
                    f"Open {', '.join(refs[:2])} and summarize inputs, core processing, and outputs in 3 clear sentences."
                )
        elif gap_type == "Technical Misconception":
            if mistakes:
                how_to_counter.append(
                    f"Correct the specific misconception ({mistakes[0]}) before explaining how {topic} actually works."
                )
            how_to_counter.append(
                f"Verify exact behavior directly in {', '.join(refs[:2]) if refs else 'your source code'} so you do not guess API or library details."
            )
        elif gap_type == "Missing Design Reasoning":
            how_to_counter.append(
                f"Structure your viva answer as: (1) problem solved by {topic}, (2) one alternative you rejected, and (3) concrete trade-offs."
            )
        elif gap_type == "Conceptual Understanding Gap":
            how_to_counter.append(
                f"Avoid memorized definitions—explain step-by-step how {topic} interacts with adjacent modules in your project."
            )
        else:
            how_to_counter.append(
                f"Cover all essential parts when asked about {topic}: {', '.join(missing[:3]) if missing else 'inputs, workflow, edge cases, and rationale'}."
            )

        if is_recurring:
            how_to_counter.append(
                f"This is a recurring gap across {occurrences} sessions—prioritize it first in a targeted Re-Viva before moving on."
            )

        gaps.append({
            "topic": topic,
            "category": w.get("category", "features"),
            "score": score,
            "severity": severity,
            "gap_type": gap_type,
            "occurrences": occurrences,
            "is_recurring": is_recurring,
            "diagnosis": w.get("weakness_analysis", ""),
            "missing_concepts": missing,
            "mistakes": mistakes,
            "weakest_criteria": weakest_criteria,
            "how_to_counter": how_to_counter[:3],
            "how_to_overcome": list(w.get("how_to_overcome") or []),
            "practice_question": w.get("practice_focus", ""),
            "reference_files": refs,
        })

    severity_rank = {"Critical": 0, "High": 1, "Moderate": 2}
    gaps.sort(key=lambda g: (severity_rank.get(g["severity"], 3), g["score"]))

    weakest_dims = [
        {"key": k, "label": _CRITERION_DISPLAY.get(k, k), "score": v}
        for k, v in sorted(criterion_averages.items(), key=lambda kv: kv[1])
        if v < 7.0
    ]

    return {
        "total_gaps": len(gaps),
        "critical_count": sum(1 for g in gaps if g["severity"] == "Critical"),
        "high_count": sum(1 for g in gaps if g["severity"] == "High"),
        "moderate_count": sum(1 for g in gaps if g["severity"] == "Moderate"),
        "recurring_count": sum(1 for g in gaps if g["is_recurring"]),
        "weakest_dimensions": weakest_dims,
        "gaps": gaps,
    }


def detect_knowledge_gaps(session_id: str) -> Dict[str, Any]:
    """
    Return the Knowledge-Gap Detection payload for an active or saved session,
    computing it on the fly if the session was saved before gap detection was added.
    """
    session = get_session(session_id)
    report = session.get("report") or {}
    if isinstance(report.get("knowledge_gaps"), dict):
        return {
            "session_id": session_id,
            "project_path": session.get("project_path", ""),
            "efficiency_percent": report.get("efficiency_percent", 0.0),
            "re_viva_required": report.get("re_viva_required", False),
            "difficulty": report.get("difficulty", "Medium"),
            **report["knowledge_gaps"],
        }

    qa_history = session.get("qa_history", [])
    weak_detail = report.get("weak_concepts_detail")
    if weak_detail is None:
        weak_detail = _extract_weak_concepts(qa_history, session.get("viva_questions"))
    weaknesses = report.get("weaknesses_analysis")
    if weaknesses is None:
        weaknesses = _build_weaknesses_with_remediation(weak_detail, qa_history)
    crit_avgs = report.get("criterion_averages") or _compute_criterion_averages(qa_history)
    prior_hist = get_performance_history(project_path=session.get("project_path"))
    gap_payload = _build_knowledge_gaps_analysis(weaknesses, qa_history, prior_hist, crit_avgs)
    return {
        "session_id": session_id,
        "project_path": session.get("project_path", ""),
        "efficiency_percent": report.get("efficiency_percent", 0.0),
        "re_viva_required": report.get("re_viva_required", False),
        "difficulty": report.get("difficulty", "Medium"),
        **gap_payload,
    }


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
    denominator = max(int(configured_total or 0), stats["total_questions"], 1)
    total_points = sum(_entry_score(item) for item in qa_history)
    efficiency_percent = round((total_points / (denominator * 10.0)) * 100.0, 1) if (configured_total or stats["total_questions"]) else 0.0
    passed_ratio = round((stats["correct_answers"] / denominator) * 100.0, 1) if (configured_total or stats["total_questions"]) else 0.0

    weak_concepts_detail = _extract_weak_concepts(qa_history, session.get("viva_questions"))
    re_viva_required = bool(weak_concepts_detail) and (
        efficiency_percent < EFFICIENCY_THRESHOLD or passed_ratio < EFFICIENCY_THRESHOLD
    )
    if re_viva_required:
        re_viva_reason = (
            f"Efficiency is {efficiency_percent}% ({stats['correct_answers']}/{denominator} questions passed, "
            f"below the {int(EFFICIENCY_THRESHOLD)}% threshold). A targeted Re-Viva is required for {len(weak_concepts_detail)} weak concept(s)."
        )
    elif weak_concepts_detail:
        re_viva_reason = (
            f"Passed with {efficiency_percent}% efficiency, with {len(weak_concepts_detail)} optional concept(s) available for practice."
        )
    else:
        re_viva_reason = "All concepts met the 70% mastery threshold. No Re-Viva needed."

    # Formal strengths, weaknesses + "how to overcome", criterion averages, and progress comparison
    criterion_averages = _compute_criterion_averages(qa_history)
    performance_grade = _compute_performance_grade(efficiency_percent)
    strengths_analysis = _build_strengths_analysis(qa_history)
    weaknesses_analysis = _build_weaknesses_with_remediation(
        weak_concepts_detail,
        qa_history,
        provider_id=preferred_provider,
    )

    prior_history = get_performance_history(project_path=session.get("project_path"))
    parent_sid = session.get("parent_session_id") or viva_cfg.get("parent_session_id")
    prev_session = None
    if parent_sid:
        prev_session = next((s for s in prior_history["sessions"] if s["session_id"] == parent_sid), None)
    if prev_session is None and prior_history["sessions"]:
        candidates = [s for s in prior_history["sessions"] if s["session_id"] != session_id]
        prev_session = candidates[-1] if candidates else None

    newly_mastered: List[str] = []
    if prev_session:
        try:
            prev_full = get_session(prev_session["session_id"])
            prev_weak = {
                str(w.get("topic", "")).strip().lower()
                for w in (prev_full.get("report") or {}).get("weak_concepts_detail", [])
                if w.get("topic")
            }
            for s_item in strengths_analysis:
                if s_item["topic"].lower() in prev_weak:
                    newly_mastered.append(s_item["topic"])
        except Exception:
            pass

    progress_comparison = {
        "total_sessions_completed": prior_history["total_sessions"] + 1,
        "previous_session_id": prev_session["session_id"] if prev_session else None,
        "previous_score": prev_session["average_score"] if prev_session else None,
        "score_delta": round(stats["average_score"] - prev_session["average_score"], 2) if prev_session else None,
        "previous_efficiency": prev_session["efficiency_percent"] if prev_session else None,
        "efficiency_delta": round(efficiency_percent - prev_session["efficiency_percent"], 1) if prev_session else None,
        "newly_mastered_concepts": newly_mastered,
    }

    knowledge_gaps = _build_knowledge_gaps_analysis(
        weaknesses_analysis,
        qa_history,
        prior_history,
        criterion_averages,
    )

    report = {
        "total_questions": configured_total,
        "answered_questions": stats["total_questions"],
        "correct_answers": stats["correct_answers"],
        "average_score": stats["average_score"],
        "efficiency_percent": efficiency_percent,
        "passed_ratio": passed_ratio,
        "performance_grade": performance_grade,
        "criterion_averages": criterion_averages,
        "re_viva_required": re_viva_required,
        "re_viva_reason": re_viva_reason,
        "weak_concepts_detail": weak_concepts_detail,
        "strengths_analysis": strengths_analysis,
        "weaknesses_analysis": weaknesses_analysis,
        "knowledge_gaps": knowledge_gaps,
        "progress_comparison": progress_comparison,
        "difficulty": viva_cfg.get("difficulty", "Medium"),
        "provider_used": viva_cfg.get("provider_used", ""),
        "mode": session.get("mode") or viva_cfg.get("mode") or "viva",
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


def start_reviva_exam(
    source_session_id: str,
    difficulty: Optional[str] = None,
    provider_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Start a targeted Re-Viva session based on weak/unanswered concepts from a completed session.
    Generates fresh questions from different angles for only those weak concepts.
    """
    source = get_session(source_session_id)
    source_report = source.get("report") or {}
    weak_concepts = source_report.get("weak_concepts_detail")
    if weak_concepts is None:
        weak_concepts = _extract_weak_concepts(
            source.get("qa_history", []),
            source.get("viva_questions", []),
        )

    if not weak_concepts:
        raise ValueError("No weak concepts found in this session—no Re-Viva is needed.")

    col_name = source.get("collection_name")
    if not col_name:
        raise ValueError("Source session has no indexed project collection.")

    target_diff = difficulty or source_report.get("difficulty") or (source.get("viva_config") or {}).get("difficulty") or "Medium"
    preferred_provider = provider_id or (source.get("viva_config") or {}).get("provider_used")

    reviva_session_id = str(uuid.uuid4())[:12]
    exam = generate_reviva_question_set(
        collection_name=col_name,
        weak_concepts=weak_concepts,
        difficulty=target_diff,
        provider_id=preferred_provider,
        session_id=reviva_session_id,
    )

    reviva_session = {
        "session_id": reviva_session_id,
        "parent_session_id": source_session_id,
        "mode": "reviva",
        "status": "active",
        "project_path": source.get("project_path", col_name),
        "collection_name": col_name,
        "started_at": _now_iso(),
        "ended_at": None,
        "index_summary": source.get("index_summary"),
        "viva_config": {
            "mode": "reviva",
            "parent_session_id": source_session_id,
            "difficulty": exam["difficulty"],
            "requested_questions": exam["requested_questions"],
            "total_questions": exam["total_questions"],
            "distribution": exam["distribution"],
            "target_concepts": [wc["topic"] for wc in weak_concepts],
            "provider_used": exam["provider_used"],
            "model_used": exam["model_used"],
            "fallback_from": exam.get("fallback_from"),
            "fallback_reason": exam.get("fallback_reason"),
        },
        "viva_questions": exam["questions"],
        "qa_history": [],
        "average_score": 0.0,
        "report": None,
    }
    _SESSIONS[reviva_session_id] = reviva_session

    return {
        "session_id": reviva_session_id,
        "collection_name": col_name,
        **reviva_session["viva_config"],
        "questions": exam["questions"],
    }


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
