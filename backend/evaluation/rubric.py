"""
Centralized evaluation rubric and scoring scale configuration for Phase 1
Automated Answer Evaluation.
"""

from dataclasses import dataclass
from typing import Dict, List, Mapping, Tuple

CRITERION_KEYS: Tuple[str, ...] = (
    "technicalCorrectness",
    "relevance",
    "conceptualUnderstanding",
    "reasoning",
    "completeness",
)


@dataclass(frozen=True)
class CriterionDefinition:
    key: str
    label: str
    weight: float
    weight_percent: int
    description: str
    checks: Tuple[str, ...]


EVALUATION_CRITERIA: Dict[str, CriterionDefinition] = {
    "technicalCorrectness": CriterionDefinition(
        key="technicalCorrectness",
        label="Technical Correctness",
        weight=0.25,
        weight_percent=25,
        description="Evaluate whether the student's answer is technically accurate.",
        checks=(
            "Factual correctness.",
            "Correct technical terminology.",
            "Accuracy of explanations.",
            "Correct understanding of technologies.",
            "Absence of incorrect technical statements.",
        ),
    ),
    "relevance": CriterionDefinition(
        key="relevance",
        label="Relevance",
        weight=0.15,
        weight_percent=15,
        description="Evaluate whether the student actually answers the question.",
        checks=(
            "Directness.",
            "Alignment with the question.",
            "Avoidance of irrelevant information.",
            "Focus on the requested concept.",
        ),
    ),
    "conceptualUnderstanding": CriterionDefinition(
        key="conceptualUnderstanding",
        label="Conceptual Understanding",
        weight=0.25,
        weight_percent=25,
        description="Evaluate whether the student genuinely understands the underlying concept.",
        checks=(
            "Understanding rather than memorization.",
            "Ability to explain in their own words.",
            "Understanding of how something works.",
            "Relationships between technical components.",
        ),
    ),
    "reasoning": CriterionDefinition(
        key="reasoning",
        label="Reasoning Ability",
        weight=0.20,
        weight_percent=20,
        description="Evaluate whether the student can justify technical decisions.",
        checks=(
            "Why a technology was selected.",
            "Why a particular implementation was used.",
            "Cause-and-effect reasoning.",
            "Technical trade-offs and alternatives where relevant.",
        ),
    ),
    "completeness": CriterionDefinition(
        key="completeness",
        label="Completeness",
        weight=0.15,
        weight_percent=15,
        description="Evaluate whether the student covers the essential points.",
        checks=(
            "Expected concept coverage.",
            "Absence of missing essential information.",
            "Adequacy of explanation.",
            "Suitability for the question's difficulty.",
        ),
    ),
}

EVALUATION_WEIGHTS: Dict[str, float] = {
    key: definition.weight for key, definition in EVALUATION_CRITERIA.items()
}

MIN_SCORE: float = 0.0
MAX_SCORE: float = 10.0

SCORING_SCALE: Tuple[Dict[str, object], ...] = (
    {
        "min": 0.0,
        "max": 0.0,
        "range": "0",
        "level": "No meaningful response",
        "interpretation": "Empty or unrelated",
    },
    {
        "min": 1.0,
        "max": 2.0,
        "range": "1-2",
        "level": "Very Poor",
        "interpretation": "Mostly incorrect",
    },
    {
        "min": 3.0,
        "max": 4.0,
        "range": "3-4",
        "level": "Poor",
        "interpretation": "Limited understanding",
    },
    {
        "min": 5.0,
        "max": 6.0,
        "range": "5-6",
        "level": "Average",
        "interpretation": "Partially correct",
    },
    {
        "min": 7.0,
        "max": 8.0,
        "range": "7-8",
        "level": "Good",
        "interpretation": "Correct with minor gaps",
    },
    {
        "min": 9.0,
        "max": 10.0,
        "range": "9-10",
        "level": "Excellent",
        "interpretation": "Accurate and sufficiently comprehensive",
    },
)


def validate_weights(weights: Mapping[str, float]) -> None:
    """Ensure the weights mapping covers the exact five criteria and sums to 1.0 (100%)."""
    if set(weights.keys()) != set(CRITERION_KEYS):
        missing = sorted(set(CRITERION_KEYS) - set(weights.keys()))
        extra = sorted(set(weights.keys()) - set(CRITERION_KEYS))
        raise ValueError(
            f"Weights must match exact evaluation criteria. Missing={missing}, Extra={extra}"
        )

    for key, value in weights.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Weight for '{key}' must be a finite number.")
        if value < 0 or value > 1:
            raise ValueError(f"Weight for '{key}' must be between 0 and 1, got {value}.")

    total = sum(float(v) for v in weights.values())
    if abs(total - 1.0) > 1e-9:
        raise ValueError(f"Evaluation weights must sum to 1.0 (100%), got {total}.")


def get_score_level(score: float) -> Dict[str, str]:
    """Map a score in [0, 10] to its rubric level and interpretation."""
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise ValueError("Score must be a number.")
    if score < MIN_SCORE or score > MAX_SCORE:
        raise ValueError(f"Score must be between {MIN_SCORE} and {MAX_SCORE}, got {score}.")

    if score == 0:
        return {"range": "0", "level": "No meaningful response", "interpretation": "Empty or unrelated"}
    if score <= 2:
        return {"range": "1-2", "level": "Very Poor", "interpretation": "Mostly incorrect"}
    if score <= 4:
        return {"range": "3-4", "level": "Poor", "interpretation": "Limited understanding"}
    if score <= 6:
        return {"range": "5-6", "level": "Average", "interpretation": "Partially correct"}
    if score <= 8:
        return {"range": "7-8", "level": "Good", "interpretation": "Correct with minor gaps"}
    return {
        "range": "9-10",
        "level": "Excellent",
        "interpretation": "Accurate and sufficiently comprehensive",
    }


def get_rubric_metadata() -> Dict[str, object]:
    """Return a JSON-serializable snapshot of the Phase 1 rubric and scoring scale."""
    return {
        "criteria": [
            {
                "key": d.key,
                "label": d.label,
                "weight": d.weight,
                "weightPercent": d.weight_percent,
                "description": d.description,
                "checks": list(d.checks),
            }
            for d in EVALUATION_CRITERIA.values()
        ],
        "totalWeightPercent": sum(d.weight_percent for d in EVALUATION_CRITERIA.values()),
        "scoreRange": {"min": MIN_SCORE, "max": MAX_SCORE},
        "scale": [
            {"range": item["range"], "level": item["level"], "interpretation": item["interpretation"]}
            for item in SCORING_SCALE
        ],
    }


validate_weights(EVALUATION_WEIGHTS)
