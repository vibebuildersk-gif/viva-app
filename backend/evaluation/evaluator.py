"""
Phase 2 Ollama-backed AI Answer Evaluator implementing the AnswerEvaluator protocol.
"""

import json
import os
import re
from typing import Any, Dict, List, Optional

import ollama
from dotenv import load_dotenv

from .contracts import (
    EvaluationInput,
    EvaluationOutput,
    validate_evaluation_input,
    validate_evaluation_output,
)
from .prompts import VIVA_EXAMINER_SYSTEM_PROMPT, build_evaluation_user_prompt
from .rubric import CRITERION_KEYS

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:8b")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "60"))


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Parse a JSON object from raw LLM output, stripping optional markdown fences."""
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            raise ValueError("LLM response did not contain a valid JSON object.")
        parsed = json.loads(match.group(0))

    if not isinstance(parsed, dict):
        raise ValueError("LLM evaluation output must be a JSON object.")
    return parsed


def _normalize_string_items(value: Any) -> List[str]:
    """Clean list entries returned by the LLM by dropping empty strings."""
    if not isinstance(value, list):
        return []
    items: List[str] = []
    for entry in value:
        if isinstance(entry, str):
            text = entry.strip()
            if text:
                items.append(text)
    return items


def _normalize_llm_payload(raw_dict: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize minor LLM formatting quirks before strict EvaluationOutput validation:
    - Drop any LLM-supplied `overallScore` so backend always computes it
    - Coerce missing/empty list items safely
    - Keep criterion scores/feedback intact for strict validation
    """
    raw_criteria = raw_dict.get("criteria")
    criteria: Dict[str, Any] = {}
    if isinstance(raw_criteria, dict):
        for key in CRITERION_KEYS:
            item = raw_criteria.get(key)
            if isinstance(item, dict):
                score = item.get("score")
                if isinstance(score, str):
                    try:
                        score = float(score.strip())
                    except ValueError:
                        pass
                feedback = item.get("feedback")
                if isinstance(feedback, str) and not feedback.strip():
                    feedback = "No specific feedback provided."
                criteria[key] = {
                    "score": score,
                    "feedback": feedback,
                }

    return {
        "criteria": criteria,
        "strengths": _normalize_string_items(raw_dict.get("strengths")),
        "mistakes": _normalize_string_items(raw_dict.get("mistakes")),
        "missingConcepts": _normalize_string_items(raw_dict.get("missingConcepts")),
        "improvementSuggestions": _normalize_string_items(raw_dict.get("improvementSuggestions")),
    }


class OllamaAnswerEvaluator:
    """Evaluates viva answers using the Viva Examiner prompt via Ollama."""

    def __init__(
        self,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        client: Optional[Any] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self.model = model or os.getenv("LLM_MODEL", LLM_MODEL)
        self.base_url = base_url or os.getenv("OLLAMA_BASE_URL", OLLAMA_BASE_URL)
        self.timeout = timeout if timeout is not None else float(os.getenv("OLLAMA_TIMEOUT", OLLAMA_TIMEOUT))
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = ollama.Client(host=self.base_url, timeout=self.timeout)
        return self._client

    def evaluate(self, payload: EvaluationInput) -> EvaluationOutput:
        validated_input = validate_evaluation_input(payload)
        user_prompt = build_evaluation_user_prompt(validated_input)

        client = self._get_client()
        resp = client.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": VIVA_EXAMINER_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            format="json",
            stream=False,
        )

        msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
        raw_content = (
            msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")
        )
        if not raw_content or not str(raw_content).strip():
            raise ValueError("LLM returned an empty evaluation response.")

        parsed = _extract_json_object(str(raw_content))
        normalized = _normalize_llm_payload(parsed)
        return validate_evaluation_output(normalized)


class ProviderAnswerEvaluator:
    """
    Multi-provider AnswerEvaluator backed by `providers.generate_completion`
    (Ollama, Gemini, OpenAI, DeepSeek with automatic fallback).
    """

    def __init__(self, provider_id: Optional[str] = None, max_tokens: int = 800) -> None:
        self.provider_id = provider_id
        self.max_tokens = max_tokens
        self.last_meta: Dict[str, Any] = {}

    def evaluate(self, payload: EvaluationInput) -> EvaluationOutput:
        from providers import generate_completion

        validated_input = validate_evaluation_input(payload)
        user_prompt = build_evaluation_user_prompt(validated_input)

        llm_res = generate_completion(
            messages=[
                {"role": "system", "content": VIVA_EXAMINER_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            provider_id=self.provider_id,
            json_mode=True,
            max_tokens=self.max_tokens,
            temperature=0.2,
            allow_fallback=True,
        )
        self.last_meta = {
            "provider_used": llm_res.get("provider_used", ""),
            "model_used": llm_res.get("model_used", ""),
            "fallback_from": llm_res.get("fallback_from"),
            "fallback_reason": llm_res.get("fallback_reason"),
        }
        raw_content = llm_res.get("text", "")
        if not raw_content or not str(raw_content).strip():
            raise ValueError("LLM returned an empty evaluation response.")

        parsed = _extract_json_object(str(raw_content))
        normalized = _normalize_llm_payload(parsed)
        return validate_evaluation_output(normalized)
