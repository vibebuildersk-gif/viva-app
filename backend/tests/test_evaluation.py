import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from evaluation import (  # noqa: E402
    CRITERION_KEYS,
    EVALUATION_CRITERIA,
    EVALUATION_WEIGHTS,
    MAX_QUESTION_LENGTH,
    OllamaAnswerEvaluator,
    VIVA_EXAMINER_SYSTEM_PROMPT,
    build_evaluation_user_prompt,
    calculate_overall_score,
    get_rubric_metadata,
    get_score_level,
    validate_evaluation_input,
    validate_evaluation_output,
    validate_weights,
)
from main import app  # noqa: E402
from session import _SESSIONS, _compute_stats, _extract_weak_concepts, end_session, get_performance_history, start_reviva_exam  # noqa: E402
from viva import evaluate_answer, generate_reviva_question_set  # noqa: E402


def _valid_criteria_payload():
    return {
        "technicalCorrectness": {"score": 8, "feedback": "Accurate explanation of FastAPI routing."},
        "relevance": {"score": 9, "feedback": "Directly addressed the question."},
        "conceptualUnderstanding": {"score": 7, "feedback": "Understands request/response lifecycle."},
        "reasoning": {"score": 8, "feedback": "Justified dependency injection choice clearly."},
        "completeness": {"score": 9, "feedback": "Covered validation and serialization steps."},
    }


def _valid_output_payload():
    return {
        "overallScore": 8.05,
        "criteria": _valid_criteria_payload(),
        "strengths": ["Clear explanation of Pydantic validation."],
        "mistakes": [],
        "missingConcepts": ["Error status code customization"],
        "improvementSuggestions": ["Mention HTTPException handling for invalid payloads."],
    }


class TestRubricConfiguration(unittest.TestCase):
    def test_all_five_criteria_exist(self):
        expected = {
            "technicalCorrectness",
            "relevance",
            "conceptualUnderstanding",
            "reasoning",
            "completeness",
        }
        self.assertEqual(set(CRITERION_KEYS), expected)
        self.assertEqual(set(EVALUATION_CRITERIA.keys()), expected)
        self.assertEqual(set(EVALUATION_WEIGHTS.keys()), expected)

    def test_exact_criterion_weights_and_total(self):
        self.assertEqual(EVALUATION_WEIGHTS["technicalCorrectness"], 0.25)
        self.assertEqual(EVALUATION_WEIGHTS["relevance"], 0.15)
        self.assertEqual(EVALUATION_WEIGHTS["conceptualUnderstanding"], 0.25)
        self.assertEqual(EVALUATION_WEIGHTS["reasoning"], 0.20)
        self.assertEqual(EVALUATION_WEIGHTS["completeness"], 0.15)
        self.assertAlmostEqual(sum(EVALUATION_WEIGHTS.values()), 1.0, places=9)

        metadata = get_rubric_metadata()
        self.assertEqual(metadata["totalWeightPercent"], 100)
        validate_weights(EVALUATION_WEIGHTS)

    def test_validate_weights_rejects_invalid_configurations(self):
        with self.assertRaises(ValueError):
            validate_weights({"technicalCorrectness": 1.0})

        bad_sum = dict(EVALUATION_WEIGHTS)
        bad_sum["completeness"] = 0.25
        with self.assertRaises(ValueError):
            validate_weights(bad_sum)

    def test_score_level_interpretation(self):
        self.assertEqual(get_score_level(0)["level"], "No meaningful response")
        self.assertEqual(get_score_level(2)["level"], "Very Poor")
        self.assertEqual(get_score_level(4)["level"], "Poor")
        self.assertEqual(get_score_level(5.5)["level"], "Average")
        self.assertEqual(get_score_level(8.05)["level"], "Excellent")
        self.assertEqual(get_score_level(7.5)["level"], "Good")
        with self.assertRaises(ValueError):
            get_score_level(10.5)


class TestWeightedScoringUtility(unittest.TestCase):
    def test_perfect_score(self):
        scores = {key: 10 for key in CRITERION_KEYS}
        self.assertEqual(calculate_overall_score(scores), 10.0)

    def test_zero_score(self):
        scores = {key: 0 for key in CRITERION_KEYS}
        self.assertEqual(calculate_overall_score(scores), 0.0)

    def test_mixed_scores_example(self):
        scores = {
            "technicalCorrectness": 8,
            "relevance": 9,
            "conceptualUnderstanding": 7,
            "reasoning": 8,
            "completeness": 9,
        }
        self.assertEqual(calculate_overall_score(scores), 8.05)

    def test_decimal_scores_and_rounding(self):
        scores = {
            "technicalCorrectness": 7.33,
            "relevance": 8.11,
            "conceptualUnderstanding": 6.77,
            "reasoning": 7.55,
            "completeness": 8.44,
        }
        # 7.33*0.25 + 8.11*0.15 + 6.77*0.25 + 7.55*0.20 + 8.44*0.15 = 7.5175 -> 7.52
        self.assertEqual(calculate_overall_score(scores), 7.52)

    def test_rejects_negative_and_above_ten_scores(self):
        low = {key: 5 for key in CRITERION_KEYS}
        low["relevance"] = -0.1
        with self.assertRaises(ValueError):
            calculate_overall_score(low)

        high = {key: 5 for key in CRITERION_KEYS}
        high["reasoning"] = 10.01
        with self.assertRaises(ValueError):
            calculate_overall_score(high)

    def test_rejects_missing_or_extra_criteria(self):
        missing = {
            "technicalCorrectness": 8,
            "relevance": 8,
            "conceptualUnderstanding": 8,
            "reasoning": 8,
        }
        with self.assertRaises(ValueError):
            calculate_overall_score(missing)

        extra = {key: 8 for key in CRITERION_KEYS}
        extra["bonus"] = 10
        with self.assertRaises(ValueError):
            calculate_overall_score(extra)

    def test_rejects_nan_infinity_and_non_numeric(self):
        for bad_val in (float("nan"), float("inf"), float("-inf"), True, "8", None):
            scores = {key: 7 for key in CRITERION_KEYS}
            scores["completeness"] = bad_val
            with self.assertRaises(ValueError):
                calculate_overall_score(scores)


class TestEvaluationInputValidation(unittest.TestCase):
    def test_valid_input_with_and_without_project_context(self):
        model = validate_evaluation_input(
            {
                "question": "How does FastAPI validate request bodies?",
                "studentAnswer": "It uses Pydantic BaseModel schemas to parse and validate JSON.",
                "expectedConcepts": ["Pydantic", "BaseModel", "JSON validation"],
                "projectContext": "backend/main.py uses BaseModel subclasses.",
                "difficulty": "medium",
            }
        )
        self.assertEqual(model.difficulty, "medium")
        self.assertEqual(len(model.expectedConcepts), 3)

        minimal = validate_evaluation_input(
            {
                "question": "What is a Python generator?",
                "studentAnswer": "A function that yields values lazily.",
                "expectedConcepts": ["yield", "lazy evaluation"],
                "difficulty": "easy",
            }
        )
        self.assertIsNone(minimal.projectContext)

    def test_missing_or_empty_question_fails(self):
        with self.assertRaises(ValidationError):
            validate_evaluation_input(
                {
                    "studentAnswer": "Some answer.",
                    "expectedConcepts": ["concept"],
                    "difficulty": "easy",
                }
            )
        with self.assertRaises(ValidationError):
            validate_evaluation_input(
                {
                    "question": "   ",
                    "studentAnswer": "Some answer.",
                    "expectedConcepts": ["concept"],
                    "difficulty": "easy",
                }
            )

    def test_empty_answer_fails(self):
        with self.assertRaises(ValidationError):
            validate_evaluation_input(
                {
                    "question": "Explain indexing.",
                    "studentAnswer": "   ",
                    "expectedConcepts": ["Tree-sitter"],
                    "difficulty": "medium",
                }
            )

    def test_invalid_difficulty_fails(self):
        with self.assertRaises(ValidationError):
            validate_evaluation_input(
                {
                    "question": "Explain indexing.",
                    "studentAnswer": "It parses ASTs.",
                    "expectedConcepts": ["AST"],
                    "difficulty": "expert",
                }
            )

    def test_invalid_expected_concepts_fails(self):
        for bad_concepts in ([], "AST", ["AST", ""], ["AST", 123]):
            with self.assertRaises(ValidationError):
                validate_evaluation_input(
                    {
                        "question": "Explain indexing.",
                        "studentAnswer": "It parses ASTs.",
                        "expectedConcepts": bad_concepts,
                        "difficulty": "hard",
                    }
                )

    def test_invalid_field_types_and_length_limits_fail(self):
        with self.assertRaises(ValidationError):
            validate_evaluation_input(
                {
                    "question": 12345,
                    "studentAnswer": "Valid answer",
                    "expectedConcepts": ["AST"],
                    "difficulty": "easy",
                }
            )
        with self.assertRaises(ValidationError):
            validate_evaluation_input(
                {
                    "question": "q" * (MAX_QUESTION_LENGTH + 1),
                    "studentAnswer": "Valid answer",
                    "expectedConcepts": ["AST"],
                    "difficulty": "easy",
                }
            )


class TestEvaluationOutputValidation(unittest.TestCase):
    def test_valid_evaluation_result(self):
        out = validate_evaluation_output(_valid_output_payload())
        self.assertEqual(out.overallScore, 8.05)
        self.assertEqual(out.criteria.technicalCorrectness.score, 8.0)

    def test_missing_criterion_fails(self):
        payload = _valid_output_payload()
        del payload["criteria"]["reasoning"]
        with self.assertRaises(ValidationError):
            validate_evaluation_output(payload)

    def test_invalid_criterion_score_fails(self):
        for bad_score in (-1, 11, float("nan"), float("inf"), "8", True):
            payload = _valid_output_payload()
            payload["criteria"]["technicalCorrectness"]["score"] = bad_score
            with self.assertRaises(ValidationError):
                validate_evaluation_output(payload)

    def test_missing_or_empty_feedback_fails(self):
        payload = _valid_output_payload()
        payload["criteria"]["relevance"]["feedback"] = "   "
        with self.assertRaises(ValidationError):
            validate_evaluation_output(payload)

        payload2 = _valid_output_payload()
        del payload2["criteria"]["completeness"]["feedback"]
        with self.assertRaises(ValidationError):
            validate_evaluation_output(payload2)

    def test_invalid_arrays_fail(self):
        for field_name in ("strengths", "mistakes", "missingConcepts", "improvementSuggestions"):
            payload = _valid_output_payload()
            payload[field_name] = "not-a-list"
            with self.assertRaises(ValidationError):
                validate_evaluation_output(payload)

            payload2 = _valid_output_payload()
            payload2[field_name] = ["valid", ""]
            with self.assertRaises(ValidationError):
                validate_evaluation_output(payload2)

            payload3 = _valid_output_payload()
            payload3[field_name] = [42]
            with self.assertRaises(ValidationError):
                validate_evaluation_output(payload3)

    def test_invalid_overall_score_handling(self):
        # Untrusted/mismatched numeric overallScore is always recalculated on backend
        tampered = _valid_output_payload()
        tampered["overallScore"] = 9.99
        validated = validate_evaluation_output(tampered)
        self.assertEqual(validated.overallScore, 8.05)

        out_of_range_supplied = _valid_output_payload()
        out_of_range_supplied["overallScore"] = 100
        validated2 = validate_evaluation_output(out_of_range_supplied)
        self.assertEqual(validated2.overallScore, 8.05)

        # Non-finite or non-numeric overallScore is rejected
        for bad_overall in (float("nan"), float("inf"), "8.05", True):
            corrupt = _valid_output_payload()
            corrupt["overallScore"] = bad_overall
            with self.assertRaises(ValidationError):
                validate_evaluation_output(corrupt)


class TestExistingProjectCompatibility(unittest.TestCase):
    def test_rubric_endpoint(self):
        client = TestClient(app)
        resp = client.get("/evaluation/rubric")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["totalWeightPercent"], 100)
        self.assertEqual(len(data["criteria"]), 5)

    def test_session_stats_supports_legacy_and_phase1_entries(self):
        stats = _compute_stats(
            [
                {"file_path": "a.py", "symbol_name": "fn_a", "score": 8},
                {"file_path": "b.py", "symbol_name": "fn_b", "overallScore": 5.5},
            ]
        )
        self.assertEqual(stats["total_questions"], 2)
        self.assertEqual(stats["average_score"], 6.75)
        self.assertEqual(stats["strong_topics"], ["fn_a"])
        self.assertEqual(stats["weak_topics"], ["fn_b"])


class _FakeOllamaClient:
    def __init__(self, response_content: str):
        self.response_content = response_content
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return {"message": {"content": self.response_content}}


class TestPhase2EvaluatorAndVivaIntegration(unittest.TestCase):
    def test_system_and_user_prompts(self):
        self.assertIn("Viva Simulator AI Technical Examiner", VIVA_EXAMINER_SYSTEM_PROMPT)
        self.assertIn("Do not calculate or return the overall score", VIVA_EXAMINER_SYSTEM_PROMPT)
        eval_in = validate_evaluation_input(
            {
                "question": "Why does calculate_overall_score reject NaN?",
                "studentAnswer": "Because NaN would silently corrupt the weighted average.",
                "expectedConcepts": ["NaN check", "input validation"],
                "projectContext": "scoring.py checks math.isnan",
                "difficulty": "medium",
            }
        )
        prompt = build_evaluation_user_prompt(eval_in)
        self.assertIn("Question:", prompt)
        self.assertIn("Expected Concepts:", prompt)
        self.assertIn("Difficulty: medium", prompt)

    def test_ollama_evaluator_recalculates_score_and_strips_fences(self):
        raw_llm_json = (
            "```json\n"
            + json.dumps(
                {
                    "overallScore": 9.99,  # Must be ignored in favor of backend calculation
                    "criteria": _valid_criteria_payload(),
                    "strengths": ["Clear explanation", "  "],
                    "mistakes": [],
                    "missingConcepts": ["Edge case handling"],
                    "improvementSuggestions": ["Mention NaN guards."],
                }
            )
            + "\n```"
        )
        fake_client = _FakeOllamaClient(raw_llm_json)
        evaluator = OllamaAnswerEvaluator(model="test-model", client=fake_client)
        result = evaluator.evaluate(
            validate_evaluation_input(
                {
                    "question": "How does FastAPI validate request bodies?",
                    "studentAnswer": "It uses Pydantic models to validate JSON payloads.",
                    "expectedConcepts": ["Pydantic", "BaseModel"],
                    "difficulty": "medium",
                }
            )
        )
        self.assertEqual(result.overallScore, 8.05)
        self.assertEqual(result.strengths, ["Clear explanation"])
        self.assertEqual(len(fake_client.calls), 1)
        self.assertEqual(fake_client.calls[0]["format"], "json")

    def test_ollama_evaluator_rejects_empty_or_malformed_json(self):
        bad_client = _FakeOllamaClient("not valid json at all")
        evaluator = OllamaAnswerEvaluator(client=bad_client)
        eval_in = validate_evaluation_input(
            {
                "question": "Explain RAG.",
                "studentAnswer": "Retrieving chunks for LLM context.",
                "expectedConcepts": ["embeddings", "vector search"],
                "difficulty": "easy",
            }
        )
        with self.assertRaises(ValueError):
            evaluator.evaluate(eval_in)

    def test_viva_evaluate_answer_and_endpoint_integration(self):
        fake_client = _FakeOllamaClient(
            json.dumps(
                {
                    "criteria": _valid_criteria_payload(),
                    "strengths": ["Understands validation flow."],
                    "mistakes": [],
                    "missingConcepts": ["Status codes"],
                    "improvementSuggestions": ["Mention HTTP 400 handling."],
                }
            )
        )
        direct_res = evaluate_answer(
            question="How does evaluation validation work?",
            student_answer="Pydantic validates inputs and the backend computes the weighted score.",
            code_chunk="def calculate_overall_score(scores): pass",
            file_path="evaluation/scoring.py",
            symbol_name="calculate_overall_score",
            evaluator=OllamaAnswerEvaluator(client=fake_client),
        )
        self.assertEqual(direct_res["overallScore"], 8.05)
        self.assertEqual(direct_res["score"], 8.05)
        self.assertEqual(direct_res["verdict"], "Correct")
        self.assertEqual(direct_res["scoreLevel"]["level"], "Excellent")
        self.assertIn("criteria", direct_res)

        client = TestClient(app)
        with patch("viva.ProviderAnswerEvaluator", return_value=OllamaAnswerEvaluator(client=fake_client)):
            resp = client.post(
                "/viva/evaluate",
                json={
                    "question": "How does evaluation validation work?",
                    "student_answer": "Pydantic validates inputs and computes weighted scores.",
                    "code_chunk": "def calculate_overall_score(scores): pass",
                    "difficulty": "hard",
                },
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["overallScore"], 8.05)
        self.assertEqual(body["difficulty"], "hard")
        self.assertEqual(body["verdict"], "Correct")


class TestReVivaWorkflow(unittest.TestCase):
    def test_extract_weak_concepts_captures_low_scores_and_skipped(self):
        qa_history = [
            {
                "question_id": "q1",
                "topic": "MySQL Database Choice",
                "category": "technologies",
                "question": "Why did you use MySQL in this project?",
                "overallScore": 3.5,
                "missingConcepts": ["ACID transactions", "relational schema"],
                "mistakes": ["Confused MySQL with Redis"],
                "file_path": "backend/db.py",
            },
            {
                "question_id": "q2",
                "topic": "JWT Auth",
                "category": "implementation",
                "question": "How does JWT verification work?",
                "overallScore": 8.5,
                "file_path": "backend/auth.py",
            },
        ]
        viva_questions = [
            {"question_id": "q1", "topic": "MySQL Database Choice", "category": "technologies", "question": "Why did you use MySQL in this project?"},
            {"question_id": "q2", "topic": "JWT Auth", "category": "implementation", "question": "How does JWT verification work?"},
            {"question_id": "q3", "topic": "Caching Layer", "category": "architecture", "question": "How does Redis caching reduce DB load?", "reference_files": ["backend/cache.py"]},
        ]
        weak = _extract_weak_concepts(qa_history, viva_questions)
        topics = {w["topic"]: w for w in weak}
        self.assertEqual(set(topics.keys()), {"MySQL Database Choice", "Caching Layer"})
        self.assertIn("Why did you use MySQL in this project?", topics["MySQL Database Choice"]["previous_questions"])
        self.assertEqual(topics["Caching Layer"]["score"], 0.0)

    def test_end_session_triggers_reviva_below_70_percent_and_starts_reviva(self):
        sid = "test-reviva-src"
        _SESSIONS[sid] = {
            "session_id": sid,
            "status": "active",
            "project_path": "/tmp/demo",
            "collection_name": "demo_col",
            "started_at": "2026-01-01T00:00:00Z",
            "ended_at": None,
            "index_summary": {"total_files": 5, "chunks_indexed": 20},
            "viva_config": {"difficulty": "Medium", "total_questions": 4, "provider_used": "ollama"},
            "viva_questions": [
                {"question_id": "q1", "topic": "MySQL Choice", "category": "technologies", "question": "Why did you use MySQL?"},
                {"question_id": "q2", "topic": "REST API", "category": "architecture", "question": "How are API routes structured?"},
                {"question_id": "q3", "topic": "Error Handling", "category": "implementation", "question": "How are errors handled?"},
                {"question_id": "q4", "topic": "Deployment", "category": "features", "question": "How do users run the app?"},
            ],
            "qa_history": [
                {"question_id": "q1", "topic": "MySQL Choice", "category": "technologies", "question": "Why did you use MySQL?", "score": 3.0, "overallScore": 3.0, "verdict": "Incorrect", "file_path": "db.py"},
                {"question_id": "q2", "topic": "REST API", "category": "architecture", "question": "How are API routes structured?", "score": 8.0, "overallScore": 8.0, "verdict": "Correct", "file_path": "main.py"},
                {"question_id": "q3", "topic": "Error Handling", "category": "implementation", "question": "How are errors handled?", "score": 4.0, "overallScore": 4.0, "verdict": "Partially Correct", "file_path": "main.py"},
                {"question_id": "q4", "topic": "Deployment", "category": "features", "question": "How do users run the app?", "score": 8.0, "overallScore": 8.0, "verdict": "Correct", "file_path": "README.md"},
            ],
            "average_score": 0.0,
            "report": None,
        }

        try:
            with tempfile.TemporaryDirectory() as tmpdir, patch("session.SESSIONS_DIR", Path(tmpdir)), patch(
                "session._generate_summary_and_suggestions",
                return_value={"recommendation": "Practice weak topics.", "suggestions": ["Review MySQL"]},
            ):
                ended = end_session(sid)

            report = ended["report"]
            self.assertEqual(report["efficiency_percent"], 57.5)
            self.assertTrue(report["re_viva_required"])
            weak_topics = [w["topic"] for w in report["weak_concepts_detail"]]
            self.assertEqual(weak_topics, ["MySQL Choice", "Error Handling"])

            mock_llm_payload = {
                "questions": [
                    {
                        "category": "technologies",
                        "topic": "MySQL Choice",
                        "question": "Why did you use MySQL?",  # Exact repeat -> must be filtered out!
                        "expected_concepts": ["MySQL"],
                        "reference_files": ["db.py"],
                    },
                    {
                        "category": "technologies",
                        "topic": "MySQL Choice",
                        "question": "What features of MySQL make it different from NoSQL databases for your project's data?",
                        "expected_concepts": ["relational tables", "ACID", "SQL joins"],
                        "reference_files": ["db.py"],
                    },
                    {
                        "category": "implementation",
                        "topic": "Error Handling",
                        "question": "How does your backend differentiate validation failures from server crashes when returning HTTP responses?",
                        "expected_concepts": ["HTTPException", "status codes"],
                        "reference_files": ["main.py"],
                    },
                ]
            }

            with patch(
                "viva.retrieve_project_context",
                return_value={"sufficient_info": True, "context_text": "Uses MySQL and FastAPI.", "file_list": ["db.py", "main.py"]},
            ), patch(
                "viva.generate_completion",
                return_value={"text": json.dumps(mock_llm_payload), "provider_used": "ollama", "model_used": "qwen3:4b"},
            ):
                client = TestClient(app)
                resp = client.post("/viva/reviva/start", json={"source_session_id": sid})

            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["mode"], "reviva")
            self.assertEqual(data["parent_session_id"], sid)
            self.assertEqual(data["target_concepts"], ["MySQL Choice", "Error Handling"])
            qs = [q["question"] for q in data["questions"]]
            self.assertNotIn("Why did you use MySQL?", qs)
            self.assertEqual(len(qs), 2)
            self.assertTrue(all(q.get("is_reviva") for q in data["questions"]))
            _SESSIONS.pop(data["session_id"], None)
        finally:
            _SESSIONS.pop(sid, None)

    def test_generate_reviva_requires_weak_concepts(self):
        with self.assertRaises(ValueError):
            generate_reviva_question_set(collection_name="demo", weak_concepts=[])


class TestPerformanceTrackingAndFormalReport(unittest.TestCase):
    def test_formal_report_and_cross_session_progress_tracking(self):
        s1 = "perf-s1"
        s2 = "perf-s2"
        _SESSIONS[s1] = {
            "session_id": s1,
            "mode": "viva",
            "status": "active",
            "project_path": "/tmp/viva-app",
            "collection_name": "viva_col",
            "started_at": "2026-12-01T10:00:00Z",
            "ended_at": None,
            "viva_config": {"difficulty": "Medium", "total_questions": 2, "provider_used": "ollama"},
            "viva_questions": [
                {"question_id": "q1", "topic": "MySQL Choice", "category": "technologies", "question": "Why did you use MySQL?"},
                {"question_id": "q2", "topic": "RAG Pipeline", "category": "architecture", "question": "How does RAG work?"},
            ],
            "qa_history": [
                {
                    "question_id": "q1",
                    "topic": "MySQL Choice",
                    "category": "technologies",
                    "question": "Why did you use MySQL?",
                    "score": 3.5,
                    "overallScore": 3.5,
                    "verdict": "Incorrect",
                    "criteria": _valid_criteria_payload(),
                    "mistakes": ["Confused relational tables with key-value cache"],
                    "missingConcepts": ["ACID transactions", "SQL joins"],
                    "improvementSuggestions": ["Review MySQL schema and ACID properties."],
                    "file_path": "backend/db.py",
                },
                {
                    "question_id": "q2",
                    "topic": "RAG Pipeline",
                    "category": "architecture",
                    "question": "How does RAG work?",
                    "score": 8.5,
                    "overallScore": 8.5,
                    "verdict": "Correct",
                    "criteria": _valid_criteria_payload(),
                    "strengths": ["Clearly explained ChromaDB retrieval and prompt grounding."],
                    "file_path": "backend/rag.py",
                },
            ],
            "average_score": 6.0,
            "report": None,
        }
        _SESSIONS[s2] = {
            "session_id": s2,
            "parent_session_id": s1,
            "mode": "reviva",
            "status": "active",
            "project_path": "/tmp/viva-app",
            "collection_name": "viva_col",
            "started_at": "2026-12-01T10:15:00Z",
            "ended_at": None,
            "viva_config": {"mode": "reviva", "parent_session_id": s1, "difficulty": "Medium", "total_questions": 1, "provider_used": "ollama"},
            "viva_questions": [
                {"question_id": "q3", "topic": "MySQL Choice", "category": "technologies", "question": "What features of MySQL differentiate it from NoSQL?"},
            ],
            "qa_history": [
                {
                    "question_id": "q3",
                    "topic": "MySQL Choice",
                    "category": "technologies",
                    "question": "What features of MySQL differentiate it from NoSQL?",
                    "score": 8.5,
                    "overallScore": 8.5,
                    "verdict": "Correct",
                    "criteria": _valid_criteria_payload(),
                    "strengths": ["Explained ACID transactions, joins, and structured schemas accurately."],
                    "file_path": "backend/db.py",
                },
            ],
            "average_score": 8.5,
            "report": None,
        }

        try:
            with tempfile.TemporaryDirectory() as tmpdir, patch("session.SESSIONS_DIR", Path(tmpdir)), patch(
                "session._generate_summary_and_suggestions",
                return_value={"recommendation": "Formal summary.", "suggestions": ["Keep practicing."]},
            ), patch(
                "session.generate_completion",
                side_effect=RuntimeError("use deterministic fallback"),
            ):
                ended1 = end_session(s1)
                rep1 = ended1["report"]
                self.assertEqual(rep1["performance_grade"], "Developing / Needs Improvement")
                self.assertEqual(len(rep1["strengths_analysis"]), 1)
                self.assertEqual(rep1["strengths_analysis"][0]["topic"], "RAG Pipeline")
                self.assertEqual(len(rep1["weaknesses_analysis"]), 1)
                w1 = rep1["weaknesses_analysis"][0]
                self.assertEqual(w1["topic"], "MySQL Choice")
                self.assertTrue(len(w1["how_to_overcome"]) >= 1)
                self.assertIn("MySQL", w1["practice_focus"])
                self.assertIn("technicalCorrectness", rep1["criterion_averages"])

                ended2 = end_session(s2)
                rep2 = ended2["report"]
                self.assertEqual(rep2["performance_grade"], "Distinction / Excellent")
                self.assertEqual(rep2["progress_comparison"]["previous_session_id"], s1)
                self.assertGreater(rep2["progress_comparison"]["score_delta"], 0)
                self.assertIn("MySQL Choice", rep2["progress_comparison"]["newly_mastered_concepts"])

                client = TestClient(app)
                resp = client.get("/performance/history", params={"project_path": "/tmp/viva-app"})
                self.assertEqual(resp.status_code, 200)
                hist = resp.json()
                self.assertEqual(hist["total_sessions"], 2)
                self.assertEqual(hist["score_trend"], "improving")
                self.assertEqual(hist["best_score"], 8.5)
                self.assertIn("MySQL Choice", hist["mastered_concepts"])
                self.assertEqual(hist["recurring_weaknesses"], [])

                gaps_resp = client.get(f"/session/{s1}/gaps")
                self.assertEqual(gaps_resp.status_code, 200)
                gaps_body = gaps_resp.json()
                self.assertEqual(gaps_body["total_gaps"], 1)
                self.assertEqual(gaps_body["high_count"], 1)
                gap_item = gaps_body["gaps"][0]
                self.assertEqual(gap_item["topic"], "MySQL Choice")
                self.assertEqual(gap_item["severity"], "High")
                self.assertEqual(gap_item["gap_type"], "Technical Misconception")
                self.assertTrue(len(gap_item["how_to_counter"]) >= 1)
                self.assertTrue(len(gap_item["how_to_overcome"]) >= 1)
                self.assertTrue(bool(gap_item["practice_question"]))
        finally:
            _SESSIONS.pop(s1, None)
            _SESSIONS.pop(s2, None)


if __name__ == "__main__":
    unittest.main()
