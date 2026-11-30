import json
import unittest

from topics.note_format import parse_note_text
from topics.troubleshooting import SPEC
from topics._common import _deterministic_check
from verify.troubleshooting_quality import (
    validate_troubleshooting_consistency, normalize_troubleshooting_manifest,
)


SOURCE_QUOTE = (
    "In Python 3.11, reading data['username'] in a dictionary raises KeyError when the key is missing."
)
FENCE = chr(96) * 3


def make_draft(*, source_quote=SOURCE_QUOTE, shared_terms=None, cause_terms=None, fix_terms=None,
               error_signature="KeyError", reproduction_block_index=0, fix_block_index=0,
               environment=None, fix_code=None):
    manifest = {
        "source_quote": source_quote,
        "error_signature": error_signature,
        "reproduction_block_index": reproduction_block_index,
        "fix_block_index": fix_block_index,
        "shared_terms": shared_terms if shared_terms is not None else ["data", "username"],
        "cause_terms": cause_terms if cause_terms is not None else ["dictionary", "key"],
        "fix_terms": fix_terms if fix_terms is not None else ["get"],
        "environment": environment if environment is not None else {"Python": "3.11"},
    }
    fix_code = fix_code or "value = data.get('username')"
    symptom = (
        "In Python 3.11, the original operation raises KeyError when the username key is absent.\n\n"
        + FENCE + "python\n"
        + "value = data['username']\n"
        + FENCE
    )
    cause = "A dictionary lookup raises an exception when the requested key is not present."
    solution = (
        "Use get to handle the missing key while keeping the original data variable.\n\n"
        + FENCE + "python\n"
        + fix_code + "\n"
        + FENCE
    )
    sections = {
        "현상": symptom,
        "원인": cause,
        "해결 방법": solution,
        "다른 해결 방법": "Check key membership before indexing when a separate branch is needed.",
        "추가 참고사항": "Choose a default value only when it matches the application's intended behavior.",
    }
    raw = (
        "{/* TROUBLESHOOTING_CHECKS\n"
        + json.dumps(manifest, ensure_ascii=False)
        + "\n*/}\n"
        + "제목: [트러블슈팅] Python KeyError 해결\n"
        + "요약: Python dictionary에서 없는 키를 조회할 때 발생하는 오류와 수정 방법을 정리합니다.\n\n"
        + "## 현상\n" + symptom + "\n\n"
        + "## 원인\n" + cause + "\n\n"
        + "## 해결 방법\n" + solution + "\n\n"
        + "## 다른 해결 방법\n" + sections["다른 해결 방법"] + "\n\n"
        + "## 추가 참고사항\n" + sections["추가 참고사항"]
    )
    context = (
        "StackOverflow question excerpt:\n"
        + SOURCE_QUOTE
        + "\nAccepted answer: Use dict.get when a missing key should return a default."
    )
    return raw, sections, context


class TroubleshootingConsistencyTests(unittest.TestCase):
    def test_accepts_source_linked_symptom_cause_and_fix(self):
        raw, sections, context = make_draft()

        self.assertEqual(
            validate_troubleshooting_consistency(raw, sections, review_context=context),
            [],
        )

    def test_requires_a_source_backed_quote(self):
        raw, sections, context = make_draft(source_quote="This invented explanation is not in source evidence.")
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("실제 질문/답변/공식 문서 근거" in issue for issue in issues))

    def test_rejects_invented_identifier_in_fix(self):
        raw, sections, context = make_draft(
            shared_terms=["data", "referenceElement"],
            fix_code="value = referenceElement.get('username')",
        )
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("현상 재현 블록에 원문 핵심 식별자 'referenceElement'" in issue for issue in issues))

    def test_rejects_fix_that_does_not_share_source_identifiers(self):
        raw, sections, context = make_draft(fix_code="value = payload.get('username')")
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("해결 코드에 원문 핵심 식별자 'data'" in issue for issue in issues))

    def test_rejects_error_signature_missing_from_symptom(self):
        raw, sections, context = make_draft(error_signature="IndexError")
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("현상 섹션에 원문 오류 서명" in issue for issue in issues))

    def test_rejects_source_supported_cause_term_missing_from_explanation(self):
        raw, sections, context = make_draft(cause_terms=["dictionary"])
        sections["원인"] = "A lookup fails when a requested key is absent."

        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("원인 설명에 원문 근거 키워드 'dictionary'" in issue for issue in issues))

    def test_rejects_source_supported_fix_term_missing_from_solution(self):
        raw, sections, context = make_draft(
            fix_terms=["get"],
            fix_code="value = data['username']",
        )

        sections["해결 방법"] = (
            "Keep the original data variable and handle the absent key with an explicit fallback.\n\n"
            + FENCE + "python\n"
            + "value = data['username']\n"
            + FENCE
        )
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("해결 방법에 원문 근거 키워드 'get'" in issue for issue in issues))

    def test_unsupported_keyword_hints_do_not_block_equivalent_explanations(self):
        raw, sections, context = make_draft(
            cause_terms=["boolean"],
            fix_terms=["bitwise"],
        )

        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertEqual(issues, [])

    def test_version_can_be_evidenced_elsewhere_in_source_context(self):
        raw, sections, context = make_draft(
            source_quote="reading data['username'] in a dictionary raises KeyError when the key is missing."
        )

        self.assertEqual(
            validate_troubleshooting_consistency(raw, sections, review_context=context),
            [],
        )

    def test_rejects_unsupported_version_claim(self):
        raw, sections, context = make_draft(environment={"pandas": "3.0"})
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("버전 주장 'pandas 3.0'" in issue for issue in issues))

    def test_accepts_legacy_html_manifest_for_existing_drafts(self):
        raw, sections, context = make_draft()
        legacy = raw.replace("{/* TROUBLESHOOTING_CHECKS", "<!-- TROUBLESHOOTING_CHECKS").replace("*/}", "-->")

        self.assertEqual(
            validate_troubleshooting_consistency(raw=legacy, sections=sections, review_context=context),
            [],
        )

    def test_rejects_manifest_after_first_heading(self):
        raw, sections, context = make_draft()
        start = raw.index("{/* TROUBLESHOOTING_CHECKS")
        end = raw.index("*/}", start) + 3
        manifest = raw[start:end]
        misplaced = raw[:start] + raw[end:]
        misplaced = misplaced.replace("## 현상", "## 현상\n\n" + manifest, 1)

        issues = validate_troubleshooting_consistency(misplaced, sections, review_context=context)

        self.assertTrue(any("TROUBLESHOOTING_CHECKS JSON 주석" in issue for issue in issues))

    def test_note_parser_keeps_hidden_manifest_out_of_public_sections(self):
        raw, _, _ = make_draft()
        parsed = parse_note_text(raw, SPEC.section_names)

        self.assertIsNotNone(parsed)
        self.assertNotIn("TROUBLESHOOTING_CHECKS", "\n".join(parsed["sections"].values()))

    def test_accepts_legacy_bare_comment_and_recovers_code_block_indexes(self):
        source_quote = (
            "ValueError: The truth value of an array with more than one element is ambiguous. "
            "Use a.any() or a.all()"
        )
        manifest = {
            "source_quote": source_quote,
            "error_signature": "ValueError",
            # The model points at the text error output (index 1), not Python code (index 0).
            "reproduction_block_index": 1,
            "fix_block_index": 0,
            # Names occur in the two code blocks, not necessarily in the error-message quote.
            "shared_terms": ["foo", "mask"],
            "cause_terms": ["boolean"],
            "fix_terms": ["bitwise", "or"],
            "environment": {},
        }
        symptom = (
            "The array expression raises ValueError when Python evaluates its truth value.\n\n"
            + FENCE + "python\n"
            + "foo = np.asanyarray(range(100))\n"
            + "mask = (foo < 40) or (foo > 60)\n"
            + FENCE + "\n\n"
            + FENCE + "text\n"
            + source_quote + "\n"
            + FENCE
        )
        cause = "NumPy arrays contain multiple values, so their truth value is ambiguous."
        solution = (
            "Use an element-wise operator instead of Python's scalar boolean operator.\n\n"
            + FENCE + "python\n"
            + "mask = (foo < 40) | (foo > 60)\n"
            + FENCE
        )
        sections = {
            "현상": symptom,
            "원인": cause,
            "해결 방법": solution,
            "다른 해결 방법": "Use numpy.logical_or to combine the boolean arrays.",
            "추가 참고사항": "Use parentheses around each comparison.",
        }
        raw = (
            "/* TROUBLESHOOTING_CHECKS "
            + json.dumps(manifest, ensure_ascii=False)
            + " */\n"
            + "제목: [트러블슈팅] NumPy 배열 원소별 논리 연산 오류\n"
            + "요약: NumPy 배열에서 원소별 논리 연산을 수행하는 방법을 정리합니다.\n\n"
            + "\n\n".join(f"## {name}\n{body}" for name, body in sections.items())
        )
        context = "StackOverflow answer: " + source_quote + " NumPy array comparisons use the | operator."

        normalized = normalize_troubleshooting_manifest(raw)
        self.assertTrue(normalized.startswith("{/* TROUBLESHOOTING_CHECKS"))
        self.assertEqual(
            validate_troubleshooting_consistency(normalized, sections, review_context=context),
            [],
        )

    def test_quality_gate_runs_troubleshooting_consistency_check(self):
        raw, _, context = make_draft()
        checker = _deterministic_check(SPEC, review_context=context)
        result = checker(raw)

        self.assertTrue(result["passed"], result["issues"])


if __name__ == "__main__":
    unittest.main()
