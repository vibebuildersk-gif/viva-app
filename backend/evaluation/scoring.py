"""
Deterministic weighted scoring utility for Phase 1 Automated Answer Evaluation.
"""

import math
from typing import Mapping, Optional

from .rubric import (
    CRITERION_KEYS,
    EVALUATION_WEIGHTS,
    MAX_SCORE,
    MIN_SCORE,
    validate_weights,
)


def validate_criterion_score(value: object, criterion_name: str = "score") -> float:
    """
    Validate a single criterion score:
    - Rejects bools and non-numeric values
    - Rejects NaN and Infinity
    - Enforces inclusive range [0, 10]
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"Score for '{criterion_name}' must be a finite number between {MIN_SCORE} and {MAX_SCORE}."
        )
    numeric = float(value)
    if math.isnan(numeric) or math.isinf(numeric):
        raise ValueError(f"Score for '{criterion_name}' cannot be NaN or Infinity.")
    if numeric < MIN_SCORE or numeric > MAX_SCORE:
        raise ValueError(
            f"Score for '{criterion_name}' must be between {MIN_SCORE} and {MAX_SCORE}, got {numeric}."
        )
    return numeric


def calculate_overall_score(
    criteria_scores: Mapping[str, object],
    weights: Optional[Mapping[str, float]] = None,
) -> float:
    """
    Pure function calculating the weighted overall score out of 10,
    rounded to 2 decimal places.

    Formula:
        (TC * 0.25) + (R * 0.15) + (CU * 0.25) + (RE * 0.20) + (C * 0.15)
    """
    if not isinstance(criteria_scores, Mapping):
        raise ValueError("criteria_scores must be a mapping of criterion keys to numeric scores.")

    active_weights = EVALUATION_WEIGHTS if weights is None else weights
    validate_weights(active_weights)

    provided_keys = set(criteria_scores.keys())
    required_keys = set(CRITERION_KEYS)
    if provided_keys != required_keys:
        missing = sorted(required_keys - provided_keys)
        extra = sorted(provided_keys - required_keys)
        raise ValueError(
            f"Criteria scores must include exact five criteria. Missing={missing}, Extra={extra}"
        )

    weighted_sum = 0.0
    for key in CRITERION_KEYS:
        score = validate_criterion_score(criteria_scores[key], criterion_name=key)
        weighted_sum += score * float(active_weights[key])

    return round(weighted_sum, 2)
