"""
Phase 1 Automated Answer Evaluation Foundation package.
"""

from .contracts import (
    MAX_CONCEPT_LENGTH,
    MAX_EXPECTED_CONCEPTS,
    MAX_FEEDBACK_LENGTH,
    MAX_LIST_ITEM_LENGTH,
    MAX_LIST_ITEMS,
    MAX_PROJECT_CONTEXT_LENGTH,
    MAX_QUESTION_LENGTH,
    MAX_STUDENT_ANSWER_LENGTH,
    AnswerEvaluator,
    CriterionEvaluation,
    DifficultyLevel,
    EvaluationCriteria,
    EvaluationInput,
    EvaluationOutput,
    validate_evaluation_input,
    validate_evaluation_output,
)
from .evaluator import OllamaAnswerEvaluator, ProviderAnswerEvaluator
from .prompts import VIVA_EXAMINER_SYSTEM_PROMPT, build_evaluation_user_prompt
from .rubric import (
    CRITERION_KEYS,
    EVALUATION_CRITERIA,
    EVALUATION_WEIGHTS,
    MAX_SCORE,
    MIN_SCORE,
    SCORING_SCALE,
    CriterionDefinition,
    get_rubric_metadata,
    get_score_level,
    validate_weights,
)
from .scoring import calculate_overall_score, validate_criterion_score

__all__ = [
    "AnswerEvaluator",
    "CRITERION_KEYS",
    "CriterionDefinition",
    "CriterionEvaluation",
    "DifficultyLevel",
    "EVALUATION_CRITERIA",
    "EVALUATION_WEIGHTS",
    "EvaluationCriteria",
    "EvaluationInput",
    "EvaluationOutput",
    "MAX_CONCEPT_LENGTH",
    "MAX_EXPECTED_CONCEPTS",
    "MAX_FEEDBACK_LENGTH",
    "MAX_LIST_ITEM_LENGTH",
    "MAX_LIST_ITEMS",
    "MAX_PROJECT_CONTEXT_LENGTH",
    "MAX_QUESTION_LENGTH",
    "MAX_SCORE",
    "MAX_STUDENT_ANSWER_LENGTH",
    "MIN_SCORE",
    "OllamaAnswerEvaluator",
    "ProviderAnswerEvaluator",
    "SCORING_SCALE",
    "VIVA_EXAMINER_SYSTEM_PROMPT",
    "build_evaluation_user_prompt",
    "calculate_overall_score",
    "get_rubric_metadata",
    "get_score_level",
    "validate_criterion_score",
    "validate_evaluation_input",
    "validate_evaluation_output",
    "validate_weights",
]
