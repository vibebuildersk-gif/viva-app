# Automated Answer Evaluation — Phase 1 Foundation

## 1. Purpose

The Automated Answer Evaluation module provides a structured, deterministic foundation for grading student viva answers against their own software projects.

Phase 1 establishes the rubric, weighted scoring configuration, runtime-validated input/output contracts, and unit tests **without** yet implementing Phase 2 AI evaluation, RAG-based answer grading, or knowledge-gap detection pipelines.

---

## 2. Five Evaluation Criteria

Every student response is evaluated independently across exactly five criteria defined in `backend/evaluation/rubric.py`:

| Key | Criterion | Weight | Focus |
|---|---|---:|---|
| `technicalCorrectness` | Technical Correctness | 25% | Factual accuracy, terminology, explanation accuracy, absence of misconceptions |
| `relevance` | Relevance | 15% | Direct alignment with the question without off-topic padding |
| `conceptualUnderstanding` | Conceptual Understanding | 25% | Understanding in own words, how components work and relate |
| `reasoning` | Reasoning Ability | 20% | Justifying design/technology choices, cause-and-effect, trade-offs |
| `completeness` | Completeness | 15% | Coverage of essential concepts proportional to difficulty (never rewarding length alone) |

---

## 3. Scoring Weights

Weights are centralized in `EVALUATION_WEIGHTS` (`backend/evaluation/rubric.py`) and validated on module load via `validate_weights()` to ensure:

- Exact 5 criterion keys are present
- Each weight is a finite number in `[0, 1]`
- Total weight equals `1.0` (`100%`)

Frontend clients can query `GET /evaluation/rubric` to read this single source of truth.

---

## 4. Scoring Interpretation (`0–10`)

Each criterion score must fall within `[0, 10]`:

| Score | Level | Interpretation |
|---|---|---|
| `0` | No meaningful response | Empty or unrelated |
| `1–2` | Very Poor | Mostly incorrect |
| `3–4` | Poor | Limited understanding |
| `5–6` | Average | Partially correct |
| `7–8` | Good | Correct with minor gaps |
| `9–10` | Excellent | Accurate and sufficiently comprehensive |

Use `get_score_level(score)` to map numeric scores to levels and interpretations.

---

## 5. Weighted Scoring Formula

$$\text{Overall Score} = (TC \times 0.25) + (R \times 0.15) + (CU \times 0.25) + (RE \times 0.20) + (C \times 0.15)$$

Example (`TC=8, R=9, CU=7, RE=8, C=9`):
- `(8 × 0.25) + (9 × 0.15) + (7 × 0.25) + (8 × 0.20) + (9 × 0.15) = 8.05 / 10`

The overall score is always calculated on the backend and rounded to 2 decimal places. Frontend- or LLM-supplied overall scores are never trusted.

---

## 6. Input Contract (`EvaluationInput`)

Defined in `backend/evaluation/contracts.py` (and mirrored via JSDoc in `antigravity-clone/src/utils/api.js`):

```json
{
  "question": "string",
  "studentAnswer": "string",
  "expectedConcepts": ["string"],
  "projectContext": "string (optional)",
  "difficulty": "easy | medium | hard"
}
```

Use `validate_evaluation_input(payload)` to validate inputs at runtime.

---

## 7. Output Contract (`EvaluationOutput`)

Defined in `backend/evaluation/contracts.py`:

```json
{
  "overallScore": 8.05,
  "criteria": {
    "technicalCorrectness": { "score": 8, "feedback": "string" },
    "relevance": { "score": 9, "feedback": "string" },
    "conceptualUnderstanding": { "score": 7, "feedback": "string" },
    "reasoning": { "score": 8, "feedback": "string" },
    "completeness": { "score": 9, "feedback": "string" }
  },
  "strengths": ["string"],
  "mistakes": ["string"],
  "missingConcepts": ["string"],
  "improvementSuggestions": ["string"]
}
```

Use `validate_evaluation_output(payload)` to validate criterion scores, feedback, arrays, and deterministically recompute `overallScore`.

---

## 8. Scoring Utility

`calculate_overall_score(criteria_scores, weights=None)` in `backend/evaluation/scoring.py` is a pure function that:

- Requires all 5 exact criterion keys (rejects missing or extra keys)
- Rejects `bool`, non-numeric types, `NaN`, `Infinity`, `< 0`, and `> 10`
- Multiplies by centralized weights and rounds to 2 decimal places

---

## 9. Validation Rules

- **Strings**: Must be `str`, non-empty after stripping whitespace (except optional `projectContext`, which normalizes empty strings to `None`), and within length bounds (`MAX_QUESTION_LENGTH=2000`, `MAX_STUDENT_ANSWER_LENGTH=10000`, `MAX_PROJECT_CONTEXT_LENGTH=50000`, `MAX_CONCEPT_LENGTH=200`, `MAX_FEEDBACK_LENGTH=4000`, `MAX_LIST_ITEM_LENGTH=1000`).
- **Lists**: `expectedConcepts` requires 1–25 non-empty strings; output feedback lists (`strengths`, `mistakes`, `missingConcepts`, `improvementSuggestions`) accept 0–25 non-empty strings.
- **Difficulty**: Strictly `"easy"`, `"medium"`, or `"hard"`.
- **Extra fields**: Forbidden (`extra="forbid"`) on contracts.
- **Overall score recalculation**: If a numeric `overallScore` is omitted or differs from the weighted sum, `EvaluationOutput` overwrites it with `calculate_overall_score(...)`. Non-numeric or non-finite (`NaN`/`Infinity`) values raise `ValidationError`.

---

## 10. Running Tests

From `backend/`:

```powershell
python -m unittest discover -s tests -v
```

Or using the explicit Python 3.12 interpreter:

```powershell
& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" -m unittest discover -s backend\tests -v
```

---

## 11. Integration Points for Future Phases

- **`AnswerEvaluator` Protocol (`backend/evaluation/contracts.py`)**: Defines `evaluate(payload: EvaluationInput) -> EvaluationOutput` for Phase 2 AI evaluators (Ollama/Gemini).
- **`backend/viva.py`**: Phase 2 will update `evaluate_answer()` to assemble `EvaluationInput` (with RAG `projectContext` and `expectedConcepts`), call the AI model, and pass raw JSON through `validate_evaluation_output()`.
- **`backend/main.py`**: `EvaluateRequest` already accepts optional `expected_concepts`, `project_context`, and `difficulty`; `GET /evaluation/rubric` exposes rubric configuration.
- **`backend/session.py`**: `record_answer()` and `_compute_stats()` already preserve and read `overallScore`, `criteria`, `strengths`, `mistakes`, `missingConcepts`, and `improvementSuggestions` while remaining backward compatible with legacy `score`/`verdict`/`feedback` entries.
- **`antigravity-clone/src/utils/api.js`**: Exports JSDoc contract typedefs, `getEvaluationRubric()`, and forwards optional Phase 1 fields in `evaluateVivaAnswer()`.
