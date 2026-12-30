import json
import os
import random
import re
import uuid
from typing import Any, Dict, List, Optional, Set

import chromadb
from dotenv import load_dotenv

from evaluation import (
    AnswerEvaluator,
    DifficultyLevel,
    EvaluationOutput,
    OllamaAnswerEvaluator,
    ProviderAnswerEvaluator,
    get_score_level,
    validate_evaluation_input,
)
from providers import generate_completion
from rag import retrieve, retrieve_project_context

load_dotenv()

CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

# In-memory tracking of asked chunk/question IDs per session
_ASKED_CHUNKS: Dict[str, Set[str]] = {}
# In-memory cache of generated questions by question_id for evaluation
_QUESTION_STORE: Dict[str, Dict[str, Any]] = {}
# In-memory cache of analyzed project Feature Inventory keyed by collection_name
_INVENTORY_CACHE: Dict[str, Dict[str, Any]] = {}

VALID_DIFFICULTIES = {"Easy", "Medium", "Hard"}
VALID_COUNTS = {10, 20, 30}

_STOPWORDS = {
    "the", "a", "an", "in", "on", "at", "to", "for", "of", "and", "or", "is", "are",
    "was", "were", "how", "what", "why", "does", "do", "did", "can", "could", "would",
    "your", "you", "this", "that", "these", "those", "with", "from", "into", "about",
    "project", "application", "system", "app", "platform", "explain", "describe", "used", "use",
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

_GENERIC_QUESTION_PATTERNS = [
    re.compile(r"\bprimary\s+purpose\s+of\s+this\s+(platform|project|application|app|system)\b", re.I),
    re.compile(r"\bmain\s+(purpose|objective|goal)\s+of\s+this\s+(platform|project|application|app|system)\b", re.I),
    re.compile(r"\bhelp\s+students\s+prepare\s+for\s+(their\s+)?viva\b", re.I),
    re.compile(r"\bwhat\s+is\s+this\s+(project|platform|application)\s+about\b", re.I),
    re.compile(r"\bexplain\s+(the\s+)?index\.html\b", re.I),
    re.compile(r"\bwhat\s+does\s+the\s+title\s+of\s+(the\s+)?project\b", re.I),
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
    if total <= 1:
        return {"features": 1, "implementation": 0, "technologies": 0, "architecture": 0}
    if total == 2:
        return {"features": 1, "implementation": 1, "technologies": 0, "architecture": 0}
    if total == 3:
        return {"features": 2, "implementation": 1, "technologies": 0, "architecture": 0}

    features = round(total * 0.50)
    implementation = round(total * 0.30)
    technologies = round(total * 0.10)
    architecture = total - (features + implementation + technologies)
    if architecture < 1:
        architecture = 1
        features = max(1, features - 1)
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


def _is_generic_question(question_text: str) -> bool:
    return any(pat.search(question_text or "") for pat in _GENERIC_QUESTION_PATTERNS)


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
        if union > 0 and (intersection / union) >= 0.45:
            return True
    return False


def _salvage_json_objects(cleaned: str) -> Optional[Dict[str, Any]]:
    """Recover complete JSON objects inside known list keys if a model hits token limit mid-JSON."""
    result: Dict[str, Any] = {}
    for list_key in ("implemented_features", "features", "questions"):
        m = re.search(rf'"{list_key}"\s*:\s*\[', cleaned)
        if not m:
            continue
        arr_text = cleaned[m.end():]
        items = []
        depth = 0
        start = None
        in_str = False
        esc = False
        for i, ch in enumerate(arr_text):
            if esc:
                esc = False
                continue
            if ch == "\\" and in_str:
                esc = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}":
                if depth > 0:
                    depth -= 1
                    if depth == 0 and start is not None:
                        try:
                            items.append(json.loads(arr_text[start:i + 1]))
                        except json.JSONDecodeError:
                            pass
                        start = None
            elif ch == "]" and depth == 0:
                break
        if items:
            result[list_key] = items
    sum_m = re.search(r'"project_summary"\s*:\s*"([^"]*)"', cleaned)
    if sum_m:
        result["project_summary"] = sum_m.group(1)
    return result if result else None


def _parse_json_safe(raw_text: str) -> Any:
    cleaned = (raw_text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
        salvaged = _salvage_json_objects(cleaned)
        if salvaged is not None:
            return salvaged
        raise


def _difficulty_guidance(difficulty: str) -> str:
    if difficulty == "Easy":
        return (
            "EASY difficulty: Focus on what each implemented feature does, how a user uses it in the UI, "
            "and which main technologies are used in the project."
        )
    if difficulty == "Hard":
        return (
            "HARD difficulty: Focus on architectural trade-offs, multi-component data flow, failure recovery "
            "(such as provider fallback or error handling), scalability, state synchronization, and design rationale."
        )
    return (
        "MEDIUM difficulty: Focus on how specific implemented features work end-to-end, why particular "
        "design approaches or libraries were chosen, how frontend interacts with backend/storage, and problems solved."
    )


def extract_project_feature_inventory(
    project_info: Dict[str, Any],
    provider_id: Optional[str] = None,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """
    Stage 1: Deeply understand the actual project from ChromaDB context
    and build a structured inventory of concrete implemented features, technologies, and architecture.
    """
    col_name = project_info.get("collection_name", "")
    cache_key = f"{col_name}:{project_info.get('chunk_count', 0)}" if col_name else ""
    if use_cache and cache_key and cache_key in _INVENTORY_CACHE:
        cached = dict(_INVENTORY_CACHE[cache_key])
        if provider_id:
            cached["provider_used"] = provider_id
        return cached

    effective_provider = (provider_id or os.getenv("DEFAULT_AI_PROVIDER", "ollama")).strip().lower()
    use_compact = effective_provider == "ollama"

    def _run_inventory(target_provider: Optional[str], compact_mode: bool) -> Dict[str, Any]:
        ctx_for_prompt = (
            project_info.get("compact_context_text") or project_info["context_text"][:5800]
            if compact_mode
            else project_info["context_text"]
        )
        if compact_mode:
            sys_p = (
                "Analyze this software project and return a SHORT JSON inventory of ONLY its real implemented features.\n"
                "Do NOT invent features or list index.html/boilerplate. Keep every text value under 14 words!\n\n"
                "Return JSON with exact keys:\n"
                '  "project_summary": 1 short sentence,\n'
                '  "implemented_features": 6 objects {"name":"...","what_it_does":"<=14 words","how_it_works":"<=14 words","evidence_files":["path"]},\n'
                '  "technologies": 5 strings ["React (UI)", ...],\n'
                '  "architecture_flows": 2 short strings.'
            )
            usr_p = f"Extract the concise JSON feature inventory from this project context:\n\n{ctx_for_prompt}"
        else:
            sys_p = (
                "You are analyzing a real software engineering project before conducting a college viva.\n"
                "Read the retrieved files, docs, components, and API routes carefully and build a concrete inventory "
                "of ONLY the features actually implemented in this codebase.\n\n"
                "RULES:\n"
                "1. Do NOT invent features, databases, or frameworks that are not present in the context.\n"
                "2. Do NOT list generic boilerplate like 'HTML Entry Point' or 'Project Purpose' as features.\n"
                "3. Every feature must describe a specific, real capability implemented in the project.\n\n"
                "Return a valid JSON object with EXACT top-level keys:\n"
                '  "project_summary": string (1-2 sentence factual description),\n'
                '  "implemented_features": array of 6-12 concise objects, each with:\n'
                '    {"name": "...", "what_it_does": "...", "how_it_works": "...", "user_workflow": "...", "evidence_files": ["..."]},\n'
                '  "technologies": array of {"name": "...", "role": "...", "why_used": "..."},\n'
                '  "architecture_flows": array of concise strings explaining frontend-backend-database/AI integration.'
            )
            usr_p = f"Analyze this retrieved project context and extract the real implemented features:\n\n{ctx_for_prompt}"

        return generate_completion(
            messages=[
                {"role": "system", "content": sys_p},
                {"role": "user", "content": usr_p},
            ],
            provider_id=target_provider,
            json_mode=True,
            max_tokens=1500 if compact_mode else 2400,
            temperature=0.2,
            allow_fallback=False if not compact_mode else True,
        )

    if use_compact:
        llm_res = _run_inventory(provider_id, compact_mode=True)
    else:
        try:
            llm_res = _run_inventory(provider_id, compact_mode=False)
        except Exception as exc:
            # If cloud API is busy (e.g. 503) or times out, fall back cleanly with compact Ollama prompt
            llm_res = _run_inventory("ollama", compact_mode=True)
            llm_res["fallback_from"] = effective_provider
            llm_res["fallback_reason"] = str(exc)

    parsed = _parse_json_safe(llm_res["text"])
    if not isinstance(parsed, dict):
        raise RuntimeError("Failed to parse project feature inventory.")

    valid_files = set(project_info.get("file_list", []))
    raw_features = (
        parsed.get("implemented_features")
        or parsed.get("features")
        or parsed.get("key_features")
        or parsed.get("core_features")
        or []
    )
    cleaned_features = []

    for feat in raw_features:
        if isinstance(feat, str) and feat.strip():
            feat = {"name": feat.strip(), "what_it_does": feat.strip()}
        if not isinstance(feat, dict):
            continue
        name = str(feat.get("name") or feat.get("feature") or feat.get("title") or "").strip()
        what = str(feat.get("what_it_does") or feat.get("description") or feat.get("purpose") or "").strip()
        if not name or not what:
            continue
        if any(bad in name.lower() for bad in ("project purpose", "html entry", "index.html", "boilerplate")):
            continue
        refs = [str(r) for r in (feat.get("evidence_files") or feat.get("files") or []) if str(r)]
        matched_refs = [r for r in refs if r in valid_files or any(vf.endswith(r) for vf in valid_files)]
        cleaned_features.append({
            "name": name,
            "what_it_does": what,
            "how_it_works": str(feat.get("how_it_does") or feat.get("how_it_works") or "").strip(),
            "user_workflow": str(feat.get("user_workflow") or "").strip(),
            "evidence_files": matched_refs or refs[:3],
        })

    if len(cleaned_features) < 2:
        print(f"[Viva Inventory Error] provider={llm_res['provider_used']} raw={llm_res['text'][:400]}", flush=True)
        raise ValueError(
            "Insufficient verifiable project features found in the indexed materials. "
            "Make sure your project folder contains source code or documentation."
        )

    result = {
        "project_summary": str(parsed.get("project_summary", "")).strip(),
        "implemented_features": cleaned_features,
        "technologies": parsed.get("technologies", []),
        "architecture_flows": parsed.get("architecture_flows", []),
        "provider_used": llm_res["provider_used"],
        "model_used": llm_res["model_used"],
        "fallback_from": llm_res.get("fallback_from"),
        "fallback_reason": llm_res.get("fallback_reason"),
    }
    if cache_key:
        _INVENTORY_CACHE[cache_key] = result
    return result


def _format_inventory_for_prompt(
    inventory: Dict[str, Any],
    target_features: List[Dict[str, Any]],
    compact: bool = False,
) -> str:
    feat_lines = []
    for i, f in enumerate(target_features, start=1):
        files_str = ", ".join(f.get("evidence_files") or [])
        if compact:
            feat_lines.append(
                f"{i}. {f['name']} [{files_str}]: {f['what_it_does']} | How: {f['how_it_works']}"
            )
        else:
            feat_lines.append(
                f"{i}. {f['name']} (Files: {files_str})\n"
                f"   - What it does: {f['what_it_does']}\n"
                f"   - How it works: {f['how_it_works']}\n"
                f"   - User workflow: {f['user_workflow']}"
            )

    tech_lines = []
    for t in (inventory.get("technologies") or [])[: (6 if compact else 10)]:
        if isinstance(t, dict):
            tech_lines.append(f"- {t.get('name', '')}: {t.get('role', '')}" + ("" if compact else f" ({t.get('why_used', '')})"))
        elif isinstance(t, str) and t.strip():
            tech_lines.append(f"- {t.strip()}")

    arch_lines = [f"- {a}" for a in (inventory.get("architecture_flows") or [])[: (5 if compact else 8)]]

    return (
        f"Project Summary: {inventory.get('project_summary', '')}\n\n"
        f"Implemented Features to Cover:\n" + "\n".join(feat_lines) + "\n\n"
        f"Technologies Used:\n" + "\n".join(tech_lines) + "\n\n"
        f"Architecture & Data Flows:\n" + "\n".join(arch_lines)
    )


def _request_question_batch(
    inventory: Dict[str, Any],
    target_features: List[Dict[str, Any]],
    project_context_excerpt: str,
    counts: Dict[str, int],
    difficulty: str,
    existing_questions: List[str],
    provider_id: Optional[str],
) -> Dict[str, Any]:
    total_batch = sum(counts.values())
    avoid_block = ""
    if existing_questions:
        avoid_lines = "\n".join(f"- {q}" for q in existing_questions[-25:])
        avoid_block = f"\nAlready generated questions (DO NOT repeat or paraphrase):\n{avoid_lines}\n"

    is_local = provider_id == "ollama"
    inventory_text = _format_inventory_for_prompt(inventory, target_features, compact=is_local)

    system_prompt = (
        "You are a friendly, experienced college external viva examiner talking directly to a student about their software project.\n"
        "Generate feature-specific viva questions based strictly on the verified Feature Inventory and Project Context below.\n\n"
        "STRICT RULES:\n"
        "1. LANGUAGE: Write every question in clear, simple, everyday standard English so the student understands immediately when reading it. "
        "Use simple, direct words (for example: 'How does the app save...', 'Why did you use...', 'What happens when a user clicks...') "
        "and avoid heavy academic jargon or complex vocabulary (no words like 'utilize', 'orchestrate', 'nomenclature', 'elucidate', 'leverage', 'facilitate').\n"
        "2. Every `features` and `implementation` question MUST focus on a DIFFERENT concrete implemented feature from the inventory "
        "(ask what the feature does, how it works, what problem it solves, or how features work together).\n"
        "3. NEVER ask generic project-title questions such as 'What is the primary purpose of this platform?', "
        "'How does this help students prepare for viva?', or questions about `index.html`.\n"
        "4. NEVER ask low-level code syntax questions ('why is this loop used', 'why this if condition', 'explain line X').\n"
        "5. NEVER invent features, tools, or databases not present in the inventory/context.\n"
        f"6. {_difficulty_guidance(difficulty)}\n\n"
        "Return a valid JSON object with a single key `questions` containing an array of objects, each with:\n"
        '  "category": one of "features", "implementation", "technologies", "architecture",\n'
        '  "topic": the exact implemented feature or architecture topic name (2-6 words in simple English),\n'
        '  "question": the viva question text in clear simple English,\n'
        '  "reference_files": array of 1-3 actual project file paths supporting the question.'
    )

    token_limit = 1400 if is_local else 3000
    context_section = (
        f"\n\n### SUPPORTING PROJECT CONTEXT\n{project_context_excerpt[:5200]}"
        if not is_local
        else ""
    )

    user_prompt = (
        f"Generate EXACTLY {total_batch} unique {difficulty}-level viva questions (1-2 clear sentences each) distributed across the features below:\n"
        f"- {counts['features']} questions on `features` (how a specific implemented feature works, user workflow, problem solved, feature interactions)\n"
        f"- {counts['implementation']} questions on `implementation` (design decisions & end-to-end mechanics behind specific features)\n"
        f"- {counts['technologies']} questions on `technologies` (why specific frontend/backend/AI/embedding tech was chosen)\n"
        f"- {counts['architecture']} questions on `architecture` (frontend-backend API flow, vector DB/storage design, multi-provider architecture)\n"
        f"{avoid_block}\n"
        f"### VERIFIED FEATURE INVENTORY\n{inventory_text}"
        f"{context_section}"
    )

    return generate_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider_id=provider_id,
        json_mode=True,
        max_tokens=token_limit,
        temperature=0.35,
        allow_fallback=True,
    )


def _validate_questions_against_project(
    candidates: List[Dict[str, Any]],
    inventory: Dict[str, Any],
    valid_files: Set[str],
) -> List[Dict[str, Any]]:
    """
    Strictly validate each candidate question against the verified Feature Inventory
    and indexed project files in <1ms (no extra LLM round-trips or RPM spikes).
    Rejects generic, code-line, boilerplate, and ungrounded questions.
    """
    if not candidates:
        return []

    # Build token pool from real inventory features, technologies & architecture
    inventory_text_parts = [inventory.get("project_summary", "")]
    for feat in inventory.get("implemented_features", []):
        inventory_text_parts.extend([
            feat.get("name", ""),
            feat.get("what_it_does", ""),
            feat.get("how_it_works", ""),
            feat.get("user_workflow", ""),
        ])
    for tech in inventory.get("technologies", []):
        if isinstance(tech, dict):
            inventory_text_parts.extend([tech.get("name", ""), tech.get("role", "")])
        elif isinstance(tech, str):
            inventory_text_parts.append(tech)
    for flow in inventory.get("architecture_flows", []):
        inventory_text_parts.append(str(flow))

    inventory_tokens = _normalize_tokens(" ".join(inventory_text_parts))
    validated: List[Dict[str, Any]] = []

    for c in candidates:
        q_text = c["question"]
        if _is_code_level_question(q_text) or _is_generic_question(q_text):
            continue

        # Must reference at least one real project concept/technology OR an actual indexed file
        q_tokens = _normalize_tokens(f"{c['topic']} {q_text}")
        has_concept_match = len(q_tokens & inventory_tokens) >= 1
        has_file_match = any(
            rf in valid_files or any(vf.endswith(rf) for vf in valid_files)
            for rf in (c.get("reference_files") or [])
        )
        if not (has_concept_match or has_file_match):
            continue

        validated.append(c)

    return validated


def generate_viva_question_set(
    collection_name: str,
    num_questions: int = 10,
    difficulty: str = "Medium",
    provider_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    2-Stage Project-Oriented Viva Generation:
    1. Retrieve broad project context from ChromaDB and extract concrete Feature Inventory.
    2. Generate questions evenly across distinct features, validate against context, and deduplicate.
    """
    diff = difficulty if difficulty in VALID_DIFFICULTIES else "Medium"
    target_count = max(1, min(40, int(num_questions)))
    session_key = session_id or collection_name

    project_info = retrieve_project_context(collection_name)
    if not project_info["sufficient_info"]:
        raise ValueError(
            "Insufficient project information indexed in ChromaDB. "
            "Please open a project folder containing source code or documentation first."
        )

    # Stage 1: Build concrete Feature Inventory from the actual project
    inventory = extract_project_feature_inventory(project_info, provider_id=provider_id)
    active_provider = inventory["provider_used"]
    model_used = inventory["model_used"]
    fallback_from = inventory.get("fallback_from")
    fallback_reason = inventory.get("fallback_reason")

    features_pool = inventory["implemented_features"]
    valid_files = set(project_info.get("file_list", []))
    project_context = project_info["context_text"]
    total_dist = compute_distribution(target_count)

    accepted: List[Dict[str, Any]] = []
    seen_texts: List[str] = []
    remaining_dist = dict(total_dist)

    max_rounds = 4 if target_count > 13 else 3
    round_num = 0
    feature_cursor = 0

    while len(accepted) < target_count and round_num < max_rounds:
        round_num += 1
        needed = target_count - len(accepted)
        cap = 10 if active_provider == "ollama" else 13
        batch_size = min(cap, needed + (2 if needed >= 3 else 1))

        # Allocate category counts proportionally from remaining_dist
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

        # Rotate across distinct features from inventory so no single feature dominates
        slice_size = min(len(features_pool), max(6, batch_size))
        rotated_features = [
            features_pool[(feature_cursor + idx) % len(features_pool)]
            for idx in range(slice_size)
        ]
        feature_cursor = (feature_cursor + slice_size) % len(features_pool)

        llm_res = _request_question_batch(
            inventory=inventory,
            target_features=rotated_features,
            project_context_excerpt=project_context,
            counts=batch_counts,
            difficulty=diff,
            existing_questions=seen_texts,
            provider_id=active_provider,
        )

        active_provider = llm_res["provider_used"]
        model_used = llm_res["model_used"]
        if llm_res.get("fallback_from") and not fallback_from:
            fallback_from = llm_res["fallback_from"]
            fallback_reason = llm_res.get("fallback_reason")

        try:
            parsed = _parse_json_safe(llm_res["text"])
            raw_list = parsed.get("questions", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        except Exception:
            raw_list = []

        # Deterministic filter first
        det_candidates: List[Dict[str, Any]] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            q_text = str(item.get("question", "")).strip()
            if len(q_text) < 15:
                continue
            if _is_code_level_question(q_text) or _is_generic_question(q_text):
                continue
            if _is_duplicate_question(q_text, seen_texts + [c["question"] for c in det_candidates]):
                continue

            cat = str(item.get("category", "features")).strip().lower()
            if cat not in ("features", "implementation", "technologies", "architecture"):
                cat = "features"
            topic = str(item.get("topic", "Project Feature")).strip()[:60]
            refs = item.get("reference_files", [])
            if not isinstance(refs, list):
                refs = [str(refs)] if refs else []
            refs = [str(r) for r in refs[:4] if str(r).lower() != "index.html"]
            # Fallback to inventory evidence files if only index.html was listed
            if not refs and rotated_features:
                refs = rotated_features[len(det_candidates) % len(rotated_features)].get("evidence_files", [])[:2]

            det_candidates.append({
                "category": cat,
                "topic": topic,
                "question": q_text,
                "reference_files": [r for r in refs if not valid_files or r in valid_files or any(vf.endswith(r) for vf in valid_files)] or refs,
            })

        # Grounding & anti-generic validation gate
        validated_candidates = _validate_questions_against_project(
            det_candidates,
            inventory=inventory,
            valid_files=valid_files,
        )

        # Quota-preserving selection
        deferred: List[Dict[str, Any]] = []
        for cand in validated_candidates:
            if len(accepted) >= target_count:
                break
            cat = cand["category"]
            if remaining_dist.get(cat, 0) <= 0:
                deferred.append(cand)
                continue

            qid = str(uuid.uuid4())[:8]
            q_record = {
                "question_id": qid,
                "index": len(accepted) + 1,
                "session_id": session_key,
                "collection_name": collection_name,
                "category": cat,
                "topic": cand["topic"],
                "difficulty": diff,
                "question": cand["question"],
                "reference_files": cand["reference_files"],
                "project_context": project_context[:6500],
            }
            accepted.append(q_record)
            seen_texts.append(cand["question"])
            _QUESTION_STORE[qid] = q_record
            remaining_dist[cat] -= 1

        if round_num == max_rounds and len(accepted) < target_count:
            for cand in deferred:
                if len(accepted) >= target_count:
                    break
                if _is_duplicate_question(cand["question"], seen_texts):
                    continue
                qid = str(uuid.uuid4())[:8]
                q_record = {
                    "question_id": qid,
                    "index": len(accepted) + 1,
                    "session_id": session_key,
                    "collection_name": collection_name,
                    "category": cand["category"],
                    "topic": cand["topic"],
                    "difficulty": diff,
                    "question": cand["question"],
                    "reference_files": cand["reference_files"],
                    "project_context": project_context[:6500],
                }
                accepted.append(q_record)
                seen_texts.append(cand["question"])
                _QUESTION_STORE[qid] = q_record

    if not accepted:
        raise RuntimeError(
            "Unable to generate validated feature-specific questions from the indexed project."
        )

    return {
        "session_id": session_key,
        "collection_name": collection_name,
        "difficulty": diff,
        "requested_questions": target_count,
        "total_questions": len(accepted),
        "identified_features": [f["name"] for f in features_pool],
        "distribution": {
            cat: sum(1 for q in accepted if q["category"] == cat)
            for cat in ("features", "implementation", "technologies", "architecture")
        },
        "provider_used": active_provider,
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
    Generate one feature-grounded viva question using centralized provider management
    (used if calling GET /viva/question directly outside batch start).
    """
    session_key = session_id or collection_name
    project_info = retrieve_project_context(collection_name, max_chars=9000)
    inventory = extract_project_feature_inventory(project_info, provider_id=provider_id)
    feat = random.choice(inventory["implemented_features"])

    system_prompt = (
        "You are a friendly college external viva examiner. Ask ONE clear viva question about the "
        "implemented project feature described below (what it does, how it works, or how a user uses it). "
        "Use simple, everyday English words that are easy for any student to read and understand. "
        "NEVER ask generic project-purpose questions or code-line syntax questions. Output ONLY the question text."
    )
    user_prompt = (
        f"Difficulty: {difficulty}\n"
        f"Feature: {feat['name']}\n"
        f"What it does: {feat['what_it_does']}\n"
        f"How it works: {feat['how_it_works']}\n"
        f"Files: {', '.join(feat.get('evidence_files', []))}"
    )

    llm_res = generate_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider_id=inventory["provider_used"],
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
        "topic": feat["name"],
        "difficulty": difficulty,
        "question": llm_res["text"],
        "reference_files": feat.get("evidence_files", [])[:3],
        "project_context": project_info["context_text"][:6000],
        "provider_used": llm_res["provider_used"],
        "model_used": llm_res["model_used"],
        "fallback_from": llm_res.get("fallback_from"),
    }
    _QUESTION_STORE[question_id] = record
    return record




def _request_reviva_question_batch(
    project_context: str,
    weak_concepts: List[Dict[str, Any]],
    target_count: int,
    difficulty: str,
    existing_questions: List[str],
    provider_id: Optional[str],
) -> Dict[str, Any]:
    concept_blocks = []
    for idx, wc in enumerate(weak_concepts, start=1):
        prev_qs = wc.get("previous_questions") or (
            [wc["previous_question"]] if wc.get("previous_question") else []
        )
        missing = wc.get("missing_concepts") or []
        mistakes = wc.get("mistakes") or []
        refs = wc.get("reference_files") or []
        lines = [
            f"{idx}. Concept/Topic: {wc.get('topic', 'Project Concept')} (category: {wc.get('category', 'features')}, score: {wc.get('score', 0)}/10)"
        ]
        if prev_qs:
            lines.append("   Previous question(s) DO NOT REPEAT OR PARAPHRASE: " + " | ".join(prev_qs))
        if missing:
            lines.append("   Concepts student missed: " + "; ".join(str(m) for m in missing[:4]))
        if mistakes:
            lines.append("   Student misconceptions: " + "; ".join(str(m) for m in mistakes[:3]))
        if refs:
            lines.append("   Relevant files: " + ", ".join(str(r) for r in refs[:3]))
        concept_blocks.append("\n".join(lines))

    avoid_block = ""
    if existing_questions:
        avoid_lines = "\n".join(f"- {q}" for q in existing_questions[-30:])
        avoid_block = f"\nAlready asked/generated questions (STRICTLY FORBIDDEN to repeat or paraphrase):\n{avoid_lines}\n"

    system_prompt = (
        "You are a senior college external viva examiner conducting a targeted RE-VIVA reassessment.\n"
        "The student struggled on specific concepts in their previous viva and must be re-tested ONLY on those concepts.\n\n"
        "STRICT RULES:\n"
        "1. Generate questions ONLY for the listed weak concepts—do NOT introduce unrelated topics.\n"
        "2. NEVER repeat, reword trivially, or ask the same question from `Previous question(s)`.\n"
        "3. Ask from a DIFFERENT angle on the SAME concept! For example:\n"
        "   - If the previous question asked 'Why did you use X?', ask about key features of X, how X differs from alternatives, "
        "what purpose/role X serves in this project, or how X interacts with other components.\n"
        "   - Directly probe any concepts or misconceptions the student missed previously.\n"
        "4. Stay strictly grounded in the provided project context; never invent technologies.\n"
        f"5. {_difficulty_guidance(difficulty)}\n\n"
        "Return a valid JSON object with a single key `questions` containing an array of objects, each with:\n"
        '  "category": one of "features", "implementation", "technologies", "architecture",\n'
        '  "topic": the exact weak concept/topic name being reassessed,\n'
        '  "question": the fresh, different-angle viva question text,\n'
        '  "expected_concepts": array of 2-4 concise concepts expected in a strong answer,\n'
        '  "reference_files": array of 1-3 relevant file paths from the project.'
    )

    user_prompt = (
        f"Generate EXACTLY {target_count} unique {difficulty}-level RE-VIVA questions covering ALL of these weak concepts:\n\n"
        + "\n\n".join(concept_blocks)
        + f"\n{avoid_block}\n"
        f"### ACTUAL PROJECT CONTEXT\n{project_context}"
    )

    return generate_completion(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        provider_id=provider_id,
        json_mode=True,
        max_tokens=3000,
        temperature=0.4,
        allow_fallback=True,
    )


def generate_reviva_question_set(
    collection_name: str,
    weak_concepts: List[Dict[str, Any]],
    difficulty: str = "Medium",
    provider_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate a targeted Re-Viva question set covering ONLY the student's weak concepts,
    asking fresh questions from different angles and strictly avoiding previous questions.
    """
    if not weak_concepts:
        raise ValueError("No weak concepts provided for Re-Viva.")

    diff = difficulty if difficulty in VALID_DIFFICULTIES else "Medium"
    session_key = session_id or collection_name

    project_info = retrieve_project_context(collection_name)
    if not project_info["sufficient_info"]:
        raise ValueError(
            "Insufficient project information indexed in ChromaDB. "
            "Please open the project folder again before starting Re-Viva."
        )

    project_context = project_info["context_text"]
    concepts_pool = weak_concepts[:10]
    target_count = 2 if len(concepts_pool) == 1 else min(10, len(concepts_pool))

    prior_questions: List[str] = []
    for wc in concepts_pool:
        for pq in wc.get("previous_questions") or []:
            if isinstance(pq, str) and pq.strip():
                prior_questions.append(pq.strip())
        if isinstance(wc.get("previous_question"), str) and wc["previous_question"].strip():
            prior_questions.append(wc["previous_question"].strip())

    accepted: List[Dict[str, Any]] = []
    seen_texts: List[str] = []
    provider_used = None
    model_used = None
    fallback_from = None
    fallback_reason = None

    max_rounds = 3
    round_num = 0
    while len(accepted) < target_count and round_num < max_rounds:
        round_num += 1
        needed = target_count - len(accepted)
        llm_res = _request_reviva_question_batch(
            project_context=project_context,
            weak_concepts=concepts_pool,
            target_count=min(12, needed + 2),
            difficulty=diff,
            existing_questions=prior_questions + seen_texts,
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

        for item in raw_list:
            if len(accepted) >= target_count:
                break
            if not isinstance(item, dict):
                continue
            q_text = str(item.get("question", "")).strip()
            if (
                len(q_text) < 15
                or _is_code_level_question(q_text)
                or _is_duplicate_question(q_text, prior_questions + seen_texts)
            ):
                continue

            cat = str(item.get("category", "features")).strip().lower()
            if cat not in ("features", "implementation", "technologies", "architecture"):
                cat = "features"
            topic = str(item.get("topic", "Weak Concept")).strip()[:60]
            refs = item.get("reference_files", [])
            if not isinstance(refs, list):
                refs = [str(refs)] if refs else []
            refs = [str(r) for r in refs[:4]]
            exp_concepts = item.get("expected_concepts", [])
            if not isinstance(exp_concepts, list):
                exp_concepts = []
            exp_concepts = [str(c).strip() for c in exp_concepts if str(c).strip()][:5]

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
                "expected_concepts": exp_concepts,
                "project_context": project_context[:6000],
                "is_reviva": True,
            }
            accepted.append(q_record)
            seen_texts.append(q_text)
            _QUESTION_STORE[qid] = q_record

    if not accepted:
        raise RuntimeError("Failed to generate fresh non-duplicate Re-Viva questions.")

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
                "is_reviva": True,
            }
            for q in accepted
        ],
    }




def _derive_verdict(overall_score: float) -> str:
    if overall_score >= 7.0:
        return "Correct"
    if overall_score >= 4.0:
        return "Partially Correct"
    return "Incorrect"


def _summarize_feedback(output: EvaluationOutput) -> str:
    parts: List[str] = []
    if output.strengths:
        parts.append("Strengths: " + "; ".join(output.strengths[:2]))
    if output.mistakes:
        parts.append("Mistakes: " + "; ".join(output.mistakes[:2]))
    if output.missingConcepts:
        parts.append("Missing: " + "; ".join(output.missingConcepts[:2]))
    if not parts:
        parts.append(output.criteria.technicalCorrectness.feedback)
    return " | ".join(parts)


def _normalize_difficulty(value: Optional[str]) -> DifficultyLevel:
    raw = (value or "medium").strip().lower()
    if raw in ("easy", "medium", "hard"):
        return raw  # type: ignore[return-value]
    return "medium"


def _build_project_context(
    *,
    code_chunk: Optional[str],
    file_path: str,
    symbol_name: str,
    collection_name: Optional[str],
    question: str,
    explicit_context: Optional[str],
) -> Optional[str]:
    sections: List[str] = []
    if explicit_context and explicit_context.strip():
        sections.append(explicit_context.strip())

    if code_chunk and code_chunk.strip():
        sections.append(
            f"Target Code ({file_path or 'unknown'} | {symbol_name or 'unknown'}):\n"
            f"```\n{code_chunk.strip()}\n```"
        )

    if collection_name and question:
        try:
            related = retrieve(query=question, collection_name=collection_name, top_k=3)
            added = 0
            for item in related:
                text = (item.get("text") or "").strip()
                if not text or (code_chunk and text == code_chunk.strip()):
                    continue
                sections.append(
                    f"Related Context ({item.get('file_path', 'unknown')} | {item.get('name', 'symbol')}):\n"
                    f"```\n{text}\n```"
                )
                added += 1
                if added >= 2:
                    break
        except Exception:
            pass

    combined = "\n\n".join(sections) if sections else ""
    return combined[:5000] if combined else None


def evaluate_answer(
    question: Optional[str] = None,
    student_answer: str = "",
    code_chunk: Optional[str] = None,
    question_id: Optional[str] = None,
    session_id: Optional[str] = None,
    file_path: str = "",
    symbol_name: str = "",
    provider_id: Optional[str] = None,
    expected_concepts: Optional[List[str]] = None,
    project_context: Optional[str] = None,
    difficulty: str = "medium",
    evaluator: Optional[AnswerEvaluator] = None,
) -> Dict[str, Any]:
    """
    Evaluate a student's typed or spoken viva answer using the Phase 2
    Technical Examiner rubric, multi-provider LLM routing, and deterministic
    backend weighted scoring.
    """
    topic = "Project Concept"
    category = "features"
    display_difficulty = difficulty or "Medium"
    collection_name: Optional[str] = None
    stored_context: Optional[str] = None
    reference_files: List[str] = []

    stored_expected: Optional[List[str]] = None
    if question_id and question_id in _QUESTION_STORE:
        stored = _QUESTION_STORE[question_id]
        question = question or stored["question"]
        session_id = session_id or stored.get("session_id")
        collection_name = stored.get("collection_name")
        topic = stored.get("topic", topic)
        category = stored.get("category", category)
        display_difficulty = stored.get("difficulty", display_difficulty)
        reference_files = stored.get("reference_files", [])
        stored_context = stored.get("project_context")
        stored_expected = stored.get("expected_concepts")
        if not code_chunk:
            code_chunk = stored.get("chunk", {}).get("code")
        if not file_path:
            file_path = (
                ", ".join(reference_files)
                if reference_files
                else stored.get("chunk", {}).get("file_path", "")
            )
        if not symbol_name:
            symbol_name = topic or stored.get("chunk", {}).get("name", "")

    if not question:
        raise ValueError("Provide a valid `question_id` or `question`.")

    resolved_context = _build_project_context(
        code_chunk=code_chunk,
        file_path=file_path,
        symbol_name=symbol_name,
        collection_name=collection_name,
        question=question,
        explicit_context=project_context or stored_context,
    )

    concepts = [
        c.strip()
        for c in (expected_concepts or stored_expected or [])
        if isinstance(c, str) and c.strip()
    ]
    if not concepts:
        target_label = symbol_name or topic or "the project feature"
        file_label = file_path or "the project workspace"
        concepts = [
            f"Purpose and workflow of {target_label}",
            f"Implementation and design reasoning in {file_label}",
        ]

    normalized_difficulty = _normalize_difficulty(display_difficulty)
    eval_input = validate_evaluation_input(
        {
            "question": question,
            "studentAnswer": student_answer,
            "expectedConcepts": concepts,
            "projectContext": resolved_context,
            "difficulty": normalized_difficulty,
        }
    )

    active_evaluator = evaluator or ProviderAnswerEvaluator(provider_id=provider_id)
    eval_output = active_evaluator.evaluate(eval_input)
    output_dict = eval_output.model_dump()
    meta = getattr(active_evaluator, "last_meta", None) or {}

    return {
        **output_dict,
        "score": eval_output.overallScore,
        "verdict": _derive_verdict(eval_output.overallScore),
        "feedback": _summarize_feedback(eval_output),
        "scoreLevel": get_score_level(eval_output.overallScore),
        "expectedConcepts": eval_input.expectedConcepts,
        "question_id": question_id,
        "session_id": session_id,
        "question": question,
        "file_path": file_path,
        "symbol_name": symbol_name,
        "topic": topic,
        "category": category,
        "difficulty": normalized_difficulty,
        "provider_used": meta.get("provider_used", "ollama"),
        "model_used": meta.get("model_used", ""),
        "fallback_from": meta.get("fallback_from"),
        "fallback_reason": meta.get("fallback_reason"),
    }
