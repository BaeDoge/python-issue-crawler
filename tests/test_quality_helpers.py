import unittest

from verify.quality import detect_foreign_language_mixing, extract_json, has_noop_loop_code, _issue_progress, _diagnose_failure


class ReviewIssueProgressTests(unittest.TestCase):
    def test_tracks_resolved_persistent_and_new_feedback_independently_of_wording(self):
        progress = _issue_progress(
            [
                "현상 섹션에 재현 코드가 없습니다.",
                "원인 설명에 공식 문서 근거가 없습니다.",
                "공간 복잡도 설명이 잘못되었습니다.",
            ],
            [
                "원인 설명에 공식 문서 근거가 부족합니다.",
                "공간 복잡도 설명이 잘못되었습니다.",
                "핵심 근거 링크가 빠졌습니다.",
            ],
        )

        self.assertEqual(len(progress["resolved"]), 1)
        self.assertEqual(len(progress["persistent"]), 1)
        self.assertEqual(len(progress["introduced"]), 1)


class ReviewFailureDiagnosisTests(unittest.TestCase):
    def test_distinguishes_malformed_reviewer_verdict_from_system_error(self):
        result = _diagnose_failure([{
            "stage": "critic_format_error",
            "issues": ["검수 응답을 JSON으로 파싱하지 못했습니다."],
            "writer_call": {"model": "writer-model"},
            "critic_call": {
                "model": "reviewer-model",
                "finish_reason": "stop",
                "limitation_flags": [],
            },
        }])

        self.assertEqual(result["classification"], "reviewer_response_format_error")
        self.assertIsNone(result["system_error"])
        self.assertEqual(result["reviewer_model"], "reviewer-model")


    def test_identifies_reviewer_output_token_limit(self):
        result = _diagnose_failure([{
            "stage": "critic",
            "issues": ["검수 응답이 잘렸습니다."],
            "writer_call": {
                "model": "writer-model",
                "prompt_chars": 1200,
                "finish_reason": "stop",
            },
            "critic_call": {
                "model": "reviewer-model",
                "prompt_chars": 4200,
                "finish_reason": "length",
                "limitation_flags": ["output_limit_reached"],
            },
        }])

        self.assertEqual(result["classification"], "reviewer_output_truncated")
        self.assertEqual(result["reviewer_model"], "reviewer-model")
        self.assertEqual(result["reviewer_finish_reason"], "length")
        self.assertEqual(result["reviewer_limitation_flags"], ["output_limit_reached"])


class NoopLoopCodeTests(unittest.TestCase):
    def test_detects_empty_loop_in_a_solution(self):
        fence = chr(96) * 3
        text = "해결 방법\n" + fence + "python\nfor item in data:\n    pass\n" + fence
        self.assertTrue(has_noop_loop_code(text))

    def test_allows_loop_that_performs_an_operation(self):
        fence = chr(96) * 3
        text = "해결 방법\n" + fence + "python\nfor item in data:\n    print(item)\n" + fence
        self.assertFalse(has_noop_loop_code(text))

    def test_ignores_non_python_code_blocks(self):
        fence = chr(96) * 3
        text = fence + "text\nfor item in data:\n    pass\n" + fence
        self.assertFalse(has_noop_loop_code(text))


class ForeignLanguageMixingTests(unittest.TestCase):
    def test_korean_technical_terms_are_allowed(self):
        text = (
            "PS5의 ELF 실행 파일을 Linux와 Windows 환경에서 분석합니다. "
            "NID와 SPIR-V, AMD Zen, Vulkan을 함께 설명합니다."
        )
        self.assertEqual(detect_foreign_language_mixing(text), [])

    def test_repository_paths_and_inline_code_are_ignored(self):
        text = (
            "실제 구현은 core/libs/prx/와 libSceKernel에서 확인합니다. "
            "자세한 내용은 https://example.com/日本語 에서 확인할 수 있습니다."
        )
        self.assertEqual(detect_foreign_language_mixing(text), [])

    def test_fenced_code_is_ignored_even_when_unclosed(self):
        fence = chr(96) * 3
        text = "한국어 설명입니다.\n" + fence + "text\nこれは日本語です"
        self.assertEqual(detect_foreign_language_mixing(text), [])

    def test_japanese_prose_is_detected(self):
        self.assertTrue(detect_foreign_language_mixing("これは日本語の文章です。"))

    def test_chinese_prose_is_detected(self):
        self.assertTrue(detect_foreign_language_mixing("这个项目是一个用于处理数据的工具。"))

    def test_chinese_prose_with_spaces_is_detected(self):
        self.assertTrue(detect_foreign_language_mixing("这个项目 是一个 用于处理 数据的工具。"))

    def test_short_han_terms_are_not_detected(self):
        self.assertEqual(detect_foreign_language_mixing("중국어 용어인 中国과 日本을 비교합니다."), [])


class ReviewJsonTests(unittest.TestCase):
    def test_json_after_reasoning_and_code_fence_is_parsed(self):
        fence = chr(96) * 3
        raw = '<think>internal reasoning</think>\n' + fence + 'json\n{"passed": true, "issues": []}\n' + fence
        self.assertEqual(extract_json(raw), {"passed": True, "issues": []})

    def test_unescaped_quotes_inside_issue_are_repaired(self):
        raw = '{"passed": false, "issues": ["파일 "README.md" 경로를 확인해야 합니다"]}'
        self.assertEqual(
            extract_json(raw),
            {"passed": False, "issues": ['파일 "README.md" 경로를 확인해야 합니다']},
        )

    def test_truncated_json_is_not_accepted(self):
        self.assertIsNone(extract_json('{"passed": false, "issues": ["잘린 응답'))


if __name__ == "__main__":
    unittest.main()
