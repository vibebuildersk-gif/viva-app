"""
Strongly typed input/output contracts and runtime validators for Phase 1
Automated Answer Evaluation.
"""

import math
from typing import Any, List, Literal, Mapping, Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .rubric import CRITERION_KEYS
from .scoring import calculate_overall_score, validate_criterion_score

DifficultyLevel = Literal["easy", "medium", "hard"]

MAX_QUESTION_LENGTH = 2000
MAX_STUDENT_ANSWER_LENGTH = 10000
MAX_PROJECT_CONTEXT_LENGTH = 50000
MAX_EXPECTED_CONCEPTS = 25
MAX_CONCEPT_LENGTH = 200
MAX_FEEDBACK_LENGTH = 4000
MAX_LIST_ITEMS = 25
MAX_LIST_ITEM_LENGTH = 1000


def _require_non_empty_str(value: Any, field_name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"'{field_name}' must be a string.")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"'{field_name}' cannot be empty.")
    if len(stripped) > max_length:
        raise ValueError(f"'{field_name}' exceeds maximum length of {max_length} characters.")
    return stripped


def _validate_string_list(
    value: Any,
    field_name: str,
    *,
    min_items: int = 0,
    max_items: int = MAX_LIST_ITEMS,
    max_item_length: int = MAX_LIST_ITEM_LENGTH,
) -> List[str]:
    if not isinstance(value, list):
        raise ValueError(f"'{field_name}' must be a list of strings.")
    if len(value) < min_items:
        raise ValueError(f"'{field_name}' must contain at least {min_items} item(s).")
    if len(value) > max_items:
        raise ValueError(f"'{field_name}' cannot contain more than {max_items} items.")

    cleaned: List[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str):
            raise ValueError(f"'{field_name}[{idx}]' must be a string.")
        text = item.strip()
        if not text:
            raise ValueError(f"'{field_name}[{idx}]' cannot be empty.")
        if len(text) > max_item_length:
            raise ValueError(
                f"'{field_name}[{idx}]' exceeds maximum length of {max_item_length} characters."
            )
        cleaned.append(text)
    return cleaned


class EvaluationInput(BaseModel):
    """Typed and runtime-validated input contract for answer evaluation."""

    model_config = ConfigDict(extra="forbid")

    question: str
    studentAnswer: str
    expectedConcepts: List[str]
    projectContext: Optional[str] = None
    difficulty: DifficultyLevel

    @field_validator("question", mode="before")
    @classmethod
    def _validate_question(cls, value: Any) -> str:
        return _require_non_empty_str(value, "question", MAX_QUESTION_LENGTH)

    @field_validator("studentAnswer", mode="before")
    @classmethod
    def _validate_student_answer(cls, value: Any) -> str:
        return _require_non_empty_str(value, "studentAnswer", MAX_STUDENT_ANSWER_LENGTH)

    @field_validator("expectedConcepts", mode="before")
    @classmethod
    def _validate_expected_concepts(cls, value: Any) -> List[str]:
        return _validate_string_list(
            value,
            "expectedConcepts",
            min_items=1,
            max_items=MAX_EXPECTED_CONCEPTS,
            max_item_length=MAX_CONCEPT_LENGTH,
        )

    @field_validator("projectContext", mode="before")
    @classmethod
    def _validate_project_context(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("'projectContext' must be a string or null.")
        stripped = value.strip()
        if not stripped:
            return None
        if len(stripped) > MAX_PROJECT_CONTEXT_LENGTH:
            raise ValueError(
                f"'projectContext' exceeds maximum length of {MAX_PROJECT_CONTEXT_LENGTH} characters."
            )
        return stripped

    @field_validator("difficulty", mode="before")
    @classmethod
    def _validate_difficulty(cls, value: Any) -> DifficultyLevel:
        if not isinstance(value, str) or value not in ("easy", "medium", "hard"):
            raise ValueError("'difficulty' must be one of: 'easy', 'medium', 'hard'.")
        return value  # type: ignore[return-value]


class CriterionEvaluation(BaseModel):
    """Score and feedback for a single rubric criterion."""

    model_config = ConfigDict(extra="forbid")

    score: float
    feedback: str

    @field_validator("score", mode="before")
    @classmethod
    def _validate_score(cls, value: Any) -> float:
        return validate_criterion_score(value, criterion_name="score")

    @field_validator("feedback", mode="before")
    @classmethod
    def _validate_feedback(cls, value: Any) -> str:
        return _require_non_empty_str(value, "feedback", MAX_FEEDBACK_LENGTH)


class EvaluationCriteria(BaseModel):
    """Exact five evaluation criteria required by the rubric."""

    model_config = ConfigDict(extra="forbid")

    technicalCorrectness: CriterionEvaluation
    relevance: CriterionEvaluation
    conceptualUnderstanding: CriterionEvaluation
    reasoning: CriterionEvaluation
    completeness: CriterionEvaluation


class EvaluationOutput(BaseModel):
    """
    Typed and runtime-validated evaluation result contract.

    Always recalculates `overallScore` deterministically from the five criterion
    scores so untrusted frontend or LLM-supplied totals are never relied upon.
    """

    model_config = ConfigDict(extra="forbid")

    overallScore: float = Field(default=0.0)
    criteria: EvaluationCriteria
    strengths: List[str]
    mistakes: List[str]
    missingConcepts: List[str]
    improvementSuggestions: List[str]

    @field_validator("overallScore", mode="before")
    @classmethod
    def _validate_supplied_overall_score(cls, value: Any) -> float:
        if value is None:
            return 0.0
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("'overallScore' must be a finite number.")
        numeric = float(value)
        if math.isnan(numeric) or math.isinf(numeric):
            raise ValueError("'overallScore' cannot be NaN or Infinity.")
        return numeric

    @field_validator("strengths", mode="before")
    @classmethod
    def _validate_strengths(cls, value: Any) -> List[str]:
        return _validate_string_list(value, "strengths")

    @field_validator("mistakes", mode="before")
    @classmethod
    def _validate_mistakes(cls, value: Any) -> List[str]:
        return _validate_string_list(value, "mistakes")

    @field_validator("missingConcepts", mode="before")
    @classmethod
    def _validate_missing_concepts(cls, value: Any) -> List[str]:
        return _validate_string_list(value, "missingConcepts")

    @field_validator("improvementSuggestions", mode="before")
    @classmethod
    def _validate_improvement_suggestions(cls, value: Any) -> List[str]:
        return _validate_string_list(value, "improvementSuggestions")

    @model_validator(mode="after")
    def _recalculate_overall_score(self) -> "EvaluationOutput":
        scores_map = {
            key: getattr(self.criteria, key).score for key in CRITERION_KEYS
        }
        self.overallScore = calculate_overall_score(scores_map)
        return self


class AnswerEvaluator(Protocol):
    """Extension contract for Phase 2 AI-powered evaluator implementations."""

    def evaluate(self, payload: EvaluationInput) -> EvaluationOutput:
        ...


def validate_evaluation_input(payload: Mapping[str, Any] | EvaluationInput) -> EvaluationInput:
    """Validate and return a typed EvaluationInput model."""
    if isinstance(payload, EvaluationInput):
        return EvaluationInput.model_validate(payload.model_dump())
    if not isinstance(payload, Mapping):
        raise ValueError("Evaluation input must be a mapping or EvaluationInput instance.")
    return EvaluationInput.model_validate(dict(payload))


def validate_evaluation_output(payload: Mapping[str, Any] | EvaluationOutput) -> EvaluationOutput:
    """
    Validate an EvaluationOutput payload and recalculate `overallScore`
    on the backend from the five criterion scores.
    """
    if isinstance(payload, EvaluationOutput):
        return EvaluationOutput.model_validate(payload.model_dump())
    if not isinstance(payload, Mapping):
        raise ValueError("Evaluation output must be a mapping or EvaluationOutput instance.")
    return EvaluationOutput.model_validate(dict(payload))
