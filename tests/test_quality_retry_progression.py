import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import verify.quality as quality
from topics._common import _refine_with_retries


class QuietCrewAndRetryProgressionTests(unittest.TestCase):
    def test_sentence_length_feedback_repairs_only_the_quoted_sentence(self):
        sentence = "The implementation uses one pass over the input and updates the active interval."
        prompt = quality.build_revision_prompt(
            initial_prompt="Write the article.",
            previous_draft=f"## Alternative Approaches\n{sentence}\nAnother paragraph stays unchanged.",
            issues=[
                "'Alternative Approaches' 섹션의 4번째 문단의 1번째 한국어 문장이 "
                "124자로 너무 깁니다. 검사 대상 문장: \"가\". 문장 의미를 유지하며 나눌 것."
            ],
        )
        self.assertIn("검사 대상 문장", prompt)
        self.assertIn("해당 문장만", prompt)
        self.assertIn("문단 전체나 '다른 풀이 방법' 섹션 전체를 다시 쓰지 말고", prompt)

    def test_review_json_deduplicates_repeated_findings(self):
        raw = '{"passed": false, "issues": ["same finding", "same   finding", "different finding"]}'
        verdict = quality.extract_json(raw)
        self.assertEqual(verdict, {
            "passed": False,
            "issues": ["same finding", "different finding"],
        })

    def test_deterministic_revision_prompt_requires_concrete_machine_check_repairs(self):
        prompt = quality.build_revision_prompt(
            initial_prompt="original instructions",
            previous_draft="draft",
            issues=["공식 예시 객체에 source_example=true가 없습니다."],
            stage="deterministic",
        )
        self.assertIn("프로그램이 확인한 통과 조건", prompt)
        self.assertIn("source_example: true", prompt)
        self.assertIn("args/expected는 그대로 보존", prompt)
    def test_refine_loop_respects_crew_verbose_false_and_retries_changed_drafts(self):
        writer_outputs = iter([
            "draft version one",
            "draft version two",
            "draft version three",
        ])
        crew_verbose_values = []

        class FakeTask:
            def __init__(self, *, description, expected_output, agent):
                self.agent = agent
                self.output = None

        class FakeCrew:
            def __init__(self, *, agents, tasks, process, verbose):
                self.agent = agents[0]
                self.task = tasks[0]
                crew_verbose_values.append(verbose)

            def kickoff(self):
                if self.agent == "writer":
                    raw = next(writer_outputs)
                else:
                    raw = json.dumps({
                        "passed": False,
                        "issues": ["같은 핵심 검수 지적"],
                    })
                self.task.output = SimpleNamespace(raw=raw)

        with patch.object(quality, "CREW_VERBOSE", False), \
             patch.object(quality, "Task", FakeTask), \
             patch.object(quality, "Crew", FakeCrew):
            result = quality.refine_loop(
                writer_agent="writer",
                critic_agent="critic",
                initial_prompt="write",
                critique_instructions="review",
                expected_output="markdown",
                deterministic_check_fn=lambda raw: {"passed": True, "issues": []},
                max_rounds=3,
                stop_on_repeated_issues=True,
            )

        self.assertFalse(result["passed"])
        self.assertEqual(result["rounds"], 3)
        self.assertEqual(len(result["history"]), 3)
        self.assertEqual(crew_verbose_values, [False] * 6)
        self.assertEqual(result["final_issues"], ["같은 핵심 검수 지적"])

    def test_quality_attempts_stop_when_feedback_does_not_improve(self):
        calls = []

        def fake_refine_loop(**kwargs):
            index = len(calls) + 1
            calls.append(index)
            return {
                "raw": f"draft version {index}",
                "passed": False,
                "rounds": 1,
                "history": [{
                    "round": 1,
                    "stage": "critic",
                    "verdict": {"passed": False, "issues": ["same issue"]},
                }],
                "final_issues": ["same issue"],
            }

        with patch("topics._common.QUALITY_ATTEMPTS", 3), \
             patch("topics._common.refine_loop", side_effect=fake_refine_loop), \
             patch("topics._common.build_revision_prompt", return_value="retry"):
            result = _refine_with_retries(
                writer_agent=object(),
                critic_agent=object(),
                initial_prompt="initial",
                critique_instructions="review",
                expected_output="markdown",
                deterministic_check_fn=lambda raw: {"passed": True, "issues": []},
                max_rounds=3,
                log_prefix="[test] ",
                stop_on_repeated_issues=True,
            )

        # A changed draft is not sufficient evidence of progress: the review
        # issue itself must be resolved before another full quality cycle begins.
        self.assertEqual(calls, [1, 2])
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["best_attempt"], 2)
        self.assertEqual(result["final_issues"], ["same issue"])
        self.assertEqual(
            result["failure_analysis"]["classification"],
            "repair_feedback_not_applied",
        )

    def test_system_validation_exception_stops_without_rewriting(self):
        writer_calls = []

        class FakeTask:
            def __init__(self, *, description, expected_output, agent):
                self.agent = agent
                self.output = None

        class FakeCrew:
            def __init__(self, *, agents, tasks, process, verbose):
                self.agent = agents[0]
                self.task = tasks[0]

            def kickoff(self):
                if self.agent == "writer":
                    writer_calls.append(1)
                    self.task.output = SimpleNamespace(raw="valid draft")
                else:
                    self.task.output = SimpleNamespace(
                        raw=json.dumps({"passed": True, "issues": []})
                    )

        def broken_check(_raw):
            raise UnicodeEncodeError("utf-8", "\ud800", 0, 1, "surrogates not allowed")

        with patch.object(quality, "Task", FakeTask), patch.object(quality, "Crew", FakeCrew):
            result = quality.refine_loop(
                writer_agent="writer",
                critic_agent="critic",
                initial_prompt="write",
                critique_instructions="review",
                expected_output="markdown",
                deterministic_check_fn=broken_check,
                max_rounds=5,
                stop_on_repeated_issues=True,
            )

        self.assertEqual(writer_calls, [1])
        self.assertTrue(result["system_error"])
        self.assertEqual(
            result["failure_analysis"]["classification"],
            "pipeline_or_validation_system_error",
        )

    def test_quality_attempts_stop_when_output_and_issues_are_identical(self):
        calls = []

        def fake_refine_loop(**kwargs):
            calls.append(1)
            return {
                "raw": "identical draft",
                "passed": False,
                "rounds": 1,
                "history": [{
                    "round": 1,
                    "stage": "critic",
                    "verdict": {"passed": False, "issues": ["same issue"]},
                }],
                "final_issues": ["same issue"],
            }

        with patch("topics._common.QUALITY_ATTEMPTS", 3), \
             patch("topics._common.refine_loop", side_effect=fake_refine_loop), \
             patch("topics._common.build_revision_prompt", return_value="retry"):
            result = _refine_with_retries(
                writer_agent=object(),
                critic_agent=object(),
                initial_prompt="initial",
                critique_instructions="review",
                expected_output="markdown",
                deterministic_check_fn=lambda raw: {"passed": True, "issues": []},
                max_rounds=3,
                log_prefix="[test] ",
                stop_on_repeated_issues=True,
            )

        self.assertEqual(calls, [1, 1])
        self.assertEqual(result["attempts"], 2)


if __name__ == "__main__":
    unittest.main()
