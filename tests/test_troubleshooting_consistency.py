import json
import unittest
from unittest.mock import patch

from topics.note_format import parse_note_text
from topics.troubleshooting import SPEC
from topics._common import _deterministic_check
from verify.troubleshooting_quality import (
    validate_troubleshooting_consistency, normalize_troubleshooting_manifest,
    prepare_troubleshooting_manifest,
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
    cause = (
        "A dictionary lookup raises an exception when the requested **key is missing**. "
        '<Callout type="warning" title="Missing-key condition">'
        "The lookup must define how an absent key is handled."
        "</Callout>"
    )
    solution = (
        "Use **get()** to handle the missing key while keeping the original data variable.\n\n"
        "<Steps><Step title=\"Read the optional key\">Check for the key without raising an exception.</Step>"
        "<Step title=\"Choose the default\">Return a value that matches the application's behavior.</Step></Steps>\n\n"
        + FENCE + "python\n"
        + fix_code + "\n"
        + FENCE
    )
    sections = {
        "현상": symptom,
        "원인": cause,
        "해결 방법": solution,
        "다른 해결 방법": "Check key membership before indexing when a separate branch is needed.",
        "추가 참고사항": "Choose a **default value** only when it matches the application's intended behavior.",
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

        self.assertTrue(any("실제로 수집한 질문/답변/공식 문서" in issue for issue in issues))

    def test_allows_semantically_valid_fix_with_a_new_variable_name(self):
        raw, sections, context = make_draft(
            shared_terms=["data", "referenceElement"],
            fix_code="value = payload.get('username')",
        )
        self.assertEqual(
            validate_troubleshooting_consistency(raw, sections, review_context=context),
            [],
        )

    def test_allows_fix_that_uses_a_new_variable_name(self):
        raw, sections, context = make_draft(fix_code="value = payload.get('username')")
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertEqual(issues, [])

    def test_manifest_requires_the_original_nginx_error_text_in_symptom(self):
        context = (
            "원문 질문/이슈 본문:\n"
            "The browser returns 502 Bad Gateway. nginx error log: connect() failed (111: Connection refused) while connecting to upstream.\n"
            "upstream: fastcgi://127.0.0.1:9000"
        )
        draft = (
            "제목: [트러블슈팅] nginx 업스트림 연결 거부 오류\n"
            "요약: nginx가 PHP-FPM 업스트림에 연결하지 못할 때 발생하는 502 오류를 해결합니다.\n\n"
            "## 현상\n브라우저에서 502 Bad Gateway가 반환됩니다.\n\n"
            "```nginx\nfastcgi_pass 127.0.0.1:9000;\n```\n\n"
            "## 원인\nPHP-FPM이 해당 포트에서 대기하지 않습니다.\n\n"
            "## 해결 방법\n```bash\nsudo systemctl restart php-fpm\n```\n\n"
            "## 다른 해결 방법\nUnix socket을 사용합니다.\n\n"
            "## 추가 참고사항\nNginx 설정과 PHP-FPM 리스너를 일치시킵니다."
        )
        prepared = prepare_troubleshooting_manifest(draft, context)
        payload = prepared.split("TROUBLESHOOTING_CHECKS ", 1)[1].split(" */", 1)[0]
        manifest = json.loads(payload)
        self.assertIn("connect() failed (111: Connection refused)", manifest["required_error_signatures"])
        sections = {
            "현상": "브라우저에서 502 Bad Gateway가 반환됩니다.\n\n```nginx\nfastcgi_pass 127.0.0.1:9000;\n```",
            "원인": "PHP-FPM이 해당 포트에서 대기하지 않습니다.",
            "해결 방법": "```bash\nsudo systemctl restart php-fpm\n```",
            "다른 해결 방법": "Unix socket을 사용합니다.",
            "추가 참고사항": "Nginx 설정과 PHP-FPM 리스너를 일치시킵니다.",
        }
        issues = validate_troubleshooting_consistency(prepared, sections, review_context=context)
        self.assertTrue(any("실제 오류 문구가 빠졌습니다" in issue for issue in issues), issues)

    def test_rejects_error_signature_missing_from_symptom(self):
        raw, sections, context = make_draft(error_signature="IndexError")
        issues = validate_troubleshooting_consistency(raw, sections, review_context=context)

        self.assertTrue(any("오류 서명이 수집된 원문 근거" in issue for issue in issues))

    def test_allows_korean_explanation_of_source_supported_english_cause(self):
        raw, sections, context = make_draft(cause_terms=["dictionary", "missing"])
        sections["원인"] = "딕셔너리에서 요청한 키가 존재하지 않으면 조회에 실패합니다."

        self.assertEqual(
            validate_troubleshooting_consistency(raw, sections, review_context=context),
            [],
        )

    def test_allows_semantically_valid_fix_when_keyword_differs(self):
        raw, sections, context = make_draft(
            fix_terms=["get"],
            fix_code="value = payload.get('username')",
        )
        sections["해결 방법"] = (
            "누락된 키에 기본값을 반환하려면 조회 메서드를 사용합니다.\n\n"
            + FENCE + "python\n"
            + "value = payload.get('username')\n"
            + FENCE
        )

        self.assertEqual(
            validate_troubleshooting_consistency(raw, sections, review_context=context),
            [],
        )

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

    def test_system_builds_manifest_from_primary_source_instead_of_model_metadata(self):
        question = "How do I implement attribute access without triggering recursive lookup?"
        answer = (
            "Accessing self.__dict__ inside __getattribute__ calls the same method again "
            "and can raise RuntimeError when recursion continues."
        )
        context = (
            "1차 출처 플랫폼: StackOverflow\n"
            "1차 출처 제목: How do I implement attribute access?\n"
            "1차 출처 URL: https://stackoverflow.com/questions/123/example\n"
            "원문 질문/이슈 본문:\n" + question + "\n"
            "채택 답변/해결 코멘트:\n" + answer
        )
        raw = (
            "/* TROUBLESHOOTING_CHECKS { \\\"source_quote\\\": \\\"invented quote\\\" } */\n"
            "제목: [트러블슈팅] 속성 접근 중 재귀 오류 해결\n"
            "요약: 속성 조회 메서드 안에서 내부 속성에 접근할 때 발생하는 재귀를 방지합니다.\n\n"
            "## 현상\n오류 출력은 RuntimeError: maximum recursion depth exceeded 입니다.\n\n```python\nclass Item:\n    def __getattribute__(self, name):\n        return self.__dict__[name]\n```\n\n"
            "## 원인\n내부 속성 조회도 같은 메서드를 다시 실행하기 때문입니다.\n\n"
            "## 해결 방법\n```python\nreturn object.__getattribute__(self, name)\n```\n\n"
            "## 다른 해결 방법\n속성 조회 실패 시에만 동작하는 별도 훅을 고려할 수 있습니다.\n\n"
            "## 추가 참고사항\n내부 조회와 외부 조회의 호출 경로를 구분합니다."
        )
        prepared = prepare_troubleshooting_manifest(raw, context)
        self.assertTrue(prepared.startswith("{/* TROUBLESHOOTING_CHECKS"))
        self.assertNotIn("invented quote", prepared)

        sections = {
            "현상": "RuntimeError가 발생합니다.\n```python\nclass Item:\n    def __getattribute__(self, name):\n        return self.__dict__[name]\n```",
            "원인": "내부 속성 조회도 같은 메서드를 다시 실행하기 때문입니다.",
            "해결 방법": "```python\nreturn object.__getattribute__(self, name)\n```",
            "다른 해결 방법": "속성 조회 실패 시에만 동작하는 별도 훅을 고려할 수 있습니다.",
            "추가 참고사항": "내부 조회와 외부 조회의 호출 경로를 구분합니다.",
        }
        self.assertEqual(
            validate_troubleshooting_consistency(prepared, sections, review_context=context),
            [],
        )

    def test_text_output_before_python_does_not_change_reproduction_block_selection(self):
        manifest = {
            "source_quote": SOURCE_QUOTE,
            "error_signature": "KeyError",
            "reproduction_block_index": 0,
            "fix_block_index": 0,
            "environment": {},
        }
        raw = "{/* TROUBLESHOOTING_CHECKS " + json.dumps(manifest) + " */}"
        sections = {
            "현상": "```text\nKeyError: username\n```\n\n```python\ndata = {}\nvalue = data['username']\n```",
            "원인": "키가 없어서 조회가 실패합니다.",
            "해결 방법": "```python\nvalue = data.get('username')\n```",
        }
        self.assertEqual(
            validate_troubleshooting_consistency(raw, sections, review_context=SOURCE_QUOTE),
            [],
        )
    def test_full_troubleshooting_article_with_separate_repl_and_traceback_passes(self):
        context = (
            "원문 질문/이슈 본문:\n"
            "How do I implement __getattribute__ without an infinite recursion error?\n\n"
            "채택 답변/해결 코멘트:\n"
            "Accessing self.__dict__ inside __getattribute__ invokes the same method again and raises RuntimeError: maximum recursion depth exceeded."
        )
        raw = (
            "제목: [트러블슈팅] __getattribute__ 재귀 오류 해결\n"
            "요약: __getattribute__ 내부에서 속성을 조회할 때 발생하는 재귀 호출을 방지하는 방법을 설명합니다.\n\n"
            "## 현상\n"
            "속성 조회를 가로채는 메서드 안에서 self.__dict__에 접근하면 같은 메서드가 다시 호출됩니다.\n\n"
            + FENCE + "python\n"
            + "class D:\n    def __init__(self):\n        self.value = 1\n"
            + "    def __getattribute__(self, name):\n        return self.__dict__[name]\n"
            + FENCE + "\n\n"
            + FENCE + "text\nRuntimeError: maximum recursion depth exceeded\n" + FENCE + "\n\n"
            + "## 원인\n"
            + "self.__dict__ 역시 일반 속성 조회이므로 __getattribute__를 다시 호출하고, 이 과정이 반복되며 **재귀 깊이 제한**에 도달합니다.\n"
            + '<Callout type="warning" title="재귀 호출의 원인">self.__dict__ 조회가 같은 메서드에 다시 진입합니다.</Callout>\n\n'
            + "## 해결 방법\n"
            + "기본 속성 조회가 필요할 때는 object.__getattribute__를 직접 호출해 재진입을 피합니다.\n\n"
            + FENCE + "python\n"
            + "class D:\n    def __init__(self):\n        self.value = 1\n"
            + "    def __getattribute__(self, name):\n        return object.__getattribute__(self, name)\n"
            + FENCE + "\n\n"
            + FENCE + "pycon\n>>> D().value\n1\n" + FENCE + "\n\n"
            + "## 다른 해결 방법\n"
            + "존재하지 않는 속성에 대해서만 기본 동작을 추가하고 싶다면 __getattr__을 사용할 수 있습니다.\n\n"
            + FENCE + "python\n"
            + "class D:\n    def __init__(self):\n        self.value = 1\n"
            + "    def __getattr__(self, name):\n        if name == 'other':\n            return 0\n        raise AttributeError(name)\n"
            + FENCE + "\n\n"
            + "## 추가 참고사항\n"
            + "__getattribute__는 모든 일반 속성 조회에서 호출되지만 __getattr__은 기본 조회가 실패했을 때만 호출됩니다. **두 메서드의 호출 시점**을 구분해 사용해야 합니다.\n"
            + '<Steps><Step title="일반 속성 조회">object.__getattribute__로 기본 조회를 수행합니다.</Step>'
            + '<Step title="누락 속성 처리">__getattr__에서 존재하지 않는 속성만 처리합니다.</Step></Steps>'
        )
        checker = _deterministic_check(SPEC, review_context=context)
        result = checker(raw)
        self.assertTrue(result["passed"], result["issues"])
    def test_quality_gate_runs_troubleshooting_consistency_check(self):
        raw, _, context = make_draft()
        checker = _deterministic_check(SPEC, review_context=context)
        result = checker(raw)

        self.assertTrue(result["passed"], result["issues"])



    def test_resolver_accepts_domain_code_command_and_config_languages(self):
        from verify.code_blocks import iter_fenced_code_blocks
        from verify.troubleshooting_quality import _resolve_code_block

        for language in ("python", "bash", "powershell", "sql", "yaml", "properties", "gdb", "asm"):
            with self.subTest(language=language):
                block_text = FENCE + language + "\n" + "valid_command_or_setting\n" + FENCE
                block, _ = _resolve_code_block(list(iter_fenced_code_blocks(block_text)))
                self.assertIsNotNone(block)

    def test_resolver_rejects_output_repl_and_diagram_languages(self):
        from verify.code_blocks import iter_fenced_code_blocks
        from verify.troubleshooting_quality import _resolve_code_block

        for language in ("text", "console", "pycon", "flow", "mermaid"):
            with self.subTest(language=language):
                block_text = FENCE + language + "\n" + "an output line\n" + FENCE
                block, _ = _resolve_code_block(list(iter_fenced_code_blocks(block_text)))
                self.assertIsNone(block)

    def test_full_gdb_troubleshooting_article_passes_without_python_blocks(self):
        context = (
            "원문 질문/이슈 본문:\n"
            "Why does until *<addr> fail with a memory error while tbreak *<addr> works in GDB?\n\n"
            "채택 답변/해결 코멘트:\n"
            "until sets a temporary breakpoint at the requested location and another at the caller return address. "
            "GDB must unwind the stack to find that caller address; the outermost _start frame has no caller. "
            "tbreak only sets the requested address breakpoint."
        )
        raw = (
            "제목: [트러블슈팅] GDB until 주소 중단점 오류 해결\n"
            "요약: 최외곽 프레임에서 until 명령이 잘못된 주소에 중단점을 삽입하는 원인과 GDB 명령 대안을 설명합니다.\n\n"
            "## 현상\n"
            "GDB 17.2에서 최외곽 _start 프레임을 디버깅할 때 주소 지정 until이 잘못된 주소에 중단점을 삽입하려고 실패합니다. "
            "동일한 목표 주소를 지정한 tbreak는 정상적으로 설정됩니다.\n\n"
            + FENCE + "gdb\n"
            + "until *0x40100a\n"
            + FENCE + "\n\n"
            + FENCE + "text\n"
            + "Cannot insert breakpoint. Cannot access memory at address 0x1\n"
            + FENCE + "\n\n"
            + "## 원인\n"
            + "주소를 잘못 입력한 문제가 아니라 until의 추가 중단점 처리에서 발생합니다. "
            + "GDB는 목표 위치에 도달하기 전에 현재 프레임이 반환하는 경우도 처리하려고 **호출자 반환 주소**에 중단점을 하나 더 설정합니다. "
            + "최외곽 _start 프레임에는 유효한 호출자 프레임이 없습니다.\n"
            + '<Callout type="warning" title="최외곽 프레임의 한계">호출자 반환 주소를 얻을 프레임이 없는 상태에서는 until의 보조 중단점 설정이 실패할 수 있습니다.</Callout>\n\n'
            + "## 해결 방법\n"
            + "목표 주소에서 한 번만 멈추면 되는 경우에는 **주소 기반 임시 중단점**인 tbreak를 사용합니다. "
            + "이는 until이 추가로 설정하는 호출자 반환 주소 중단점을 요구하지 않습니다.\n\n"
            + FENCE + "gdb\n"
            + "tbreak *0x40100a\n"
            + "continue\n"
            + FENCE + "\n\n"
            + '<Steps><Step title="주소 확인">disassemble 명령으로 현재 코드의 목표 주소를 확인합니다.</Step>'
            + '<Step title="임시 중단점 설정">확인한 주소를 tbreak에 전달합니다.</Step>'
            + '<Step title="실행 재개">continue로 실행하고 목표 주소에서 멈추는지 확인합니다.</Step></Steps>\n\n'
            + "## 다른 해결 방법\n"
            + "현재 프레임 안에서 소스 위치까지 진행하려는 경우와 임의 주소에서 중단하려는 경우를 구분합니다. "
            + "유효한 호출자 프레임이 있는 함수 내부라면 until의 프레임 반환 처리도 정상적으로 의미를 가질 수 있습니다.\n"
            + '<Compare><ComparePanel title="tbreak" tone="good">정확한 주소에 한 번만 멈추려는 최외곽 프레임 디버깅에 적합합니다.</ComparePanel>'
            + '<ComparePanel title="until" tone="info">현재 프레임의 종료도 함께 감지해야 하는 함수 내부 실행에 적합합니다.</ComparePanel></Compare>\n\n'
            + "## 추가 참고사항\n"
            + "이 현상은 모든 until 사용에서 발생한다고 일반화하면 안 됩니다. **현재 프레임이 최외곽인지**와 디버깅 대상의 호출 구조를 함께 확인해야 합니다. "
            + "0x40100a는 해당 실행 예시의 주소이므로 실제 바이너리에서는 disassemble 결과를 사용합니다."
        )
        checker = _deterministic_check(SPEC, review_context=context)
        with patch("topics._common.MDX_ALLOWED_COMPONENTS", {
            "Callout", "Steps", "Step", "Compare", "ComparePanel"
        }):
            result = checker(raw)
        self.assertTrue(result["passed"], result["issues"])
        self.assertNotIn(FENCE + "python", raw)

    def test_text_only_logs_do_not_satisfy_troubleshooting_code_requirements(self):
        context = (
            "원문 질문/이슈 본문:\n"
            "A GDB until command fails at the outermost _start frame while tbreak works."
        )
        raw = (
            "제목: [트러블슈팅] GDB until 주소 중단점 오류 해결\n"
            "요약: 최외곽 프레임에서 GDB 중단점을 설정하는 방법을 설명합니다.\n\n"
            "## 현상\n"
            + FENCE + "text\nCannot access memory at address 0x1\n" + FENCE + "\n\n"
            + "## 원인\nGDB는 until 명령의 위치 외에도 현재 프레임의 반환 위치를 처리합니다.\n\n"
            + "## 해결 방법\n"
            + FENCE + "text\nTemporary breakpoint 1 at 0x40100a\n" + FENCE + "\n\n"
            + "## 다른 해결 방법\n다른 명령을 적용할 때에는 현재 프레임 조건을 확인합니다.\n\n"
            + "## 추가 참고사항\n로그 출력과 실행 명령은 별도의 펜스로 구분해야 합니다."
        )
        checker = _deterministic_check(SPEC, review_context=context)
        result = checker(raw)
        self.assertFalse(result["passed"])
        symptom_findings = [
            issue for issue in result["issues"]
            if "현상 섹션에 문제 입력을 재현하는 실행 코드·명령·설정 블록" in issue
        ]
        solution_findings = [
            issue for issue in result["issues"]
            if "해결 방법 섹션에 해당 기술에 맞는 수정 코드·명령·설정 블록" in issue
        ]
        self.assertEqual(len(symptom_findings), 1, result["issues"])
        self.assertEqual(len(solution_findings), 1, result["issues"])
        self.assertFalse(
            any("해당 주제의 실제 코드·명령·설정 블록" in issue for issue in result["issues"]),
            result["issues"],
        )

if __name__ == "__main__":
    unittest.main()
