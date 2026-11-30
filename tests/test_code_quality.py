import unittest

from verify.code_quality import validate_python_code_blocks, validate_code_languages
from verify.quality import has_noop_loop_code
from topics._common import has_real_code


class PythonCodeQualityTests(unittest.TestCase):
    def test_detects_top_level_return_syntax_error(self):
        fence = chr(96) * 3
        source = fence + "python\nreturn 3\n" + fence
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("문법" in issue for issue in issues))

    def test_repl_prompt_and_traceback_are_not_reported_as_python_syntax_errors(self):
        fence = chr(96) * 3
        source = (
            fence + "python\n"
            "class D:\n"
            "    def __getattribute__(self, name):\n"
            "        return self.__dict__[name]\n"
            ">>> print(D().value)\n"
            "RuntimeError: maximum recursion depth exceeded\n"
            + fence
        )
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("REPL 프롬프트" in issue for issue in issues))

    def test_pycon_repl_and_text_traceback_are_valid_non_python_fences(self):
        fence = chr(96) * 3
        source = (
            fence + "pycon\n"
            ">>> print(1 + 1)\n"
            "2\n"
            + fence + "\n"
            + fence + "text\n"
            "RuntimeError: maximum recursion depth exceeded\n"
            + fence
        )

        self.assertEqual(validate_python_code_blocks(source), [])
        self.assertEqual(validate_code_languages(source), [])
        self.assertFalse(has_real_code(source))

    def test_flow_arrows_are_not_treated_as_python(self):
        fence = chr(96) * 3
        source = fence + "python\nself.__dict__ 접근 → __getattribute__ 호출 → 재귀\n" + fence
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("흐름도/의사코드" in issue for issue in issues))

    def test_required_python_code_does_not_accept_only_repl_or_text(self):
        fence = chr(96) * 3
        source = (
            fence + "pycon\n>>> print(1)\n1\n" + fence
            + "\n"
            + fence + "text\n1\n" + fence
        )
        self.assertFalse(has_real_code(source, allowed_languages={"python", "py", "python3"}))

    def test_detects_missing_typing_import(self):
        fence = chr(96) * 3
        source = (
            fence + "python\n"
            "class Solution:\n"
            "    def values(self, items: List[int]) -> List[int]:\n"
            "        return items\n"
            + fence
        )
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("List" in issue and "typing" in issue for issue in issues))

    def test_detects_missing_deque_import(self):
        fence = chr(96) * 3
        source = (
            fence + "python\n"
            "def breadth_first(items):\n"
            "    queue = deque(items)\n"
            "    return queue\n"
            + fence
        )
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("deque" in issue and "collections" in issue for issue in issues))

    def test_accepts_imported_typing_and_standard_library_names(self):
        fence = chr(96) * 3
        source = (
            fence + "python\n"
            "from collections import deque\n"
            "from typing import List\n"
            "def breadth_first(items: List[int]) -> List[int]:\n"
            "    return list(deque(items))\n"
            + fence
        )
        self.assertEqual(validate_python_code_blocks(source), [])

    def test_accepts_platform_provided_tree_node_with_forward_reference(self):
        fence = chr(96) * 3
        source = (
            fence + "python\n"
            "from typing import Optional\n"
            "def depth(root: Optional['TreeNode']) -> int:\n"
            "    return 0 if root is None else 1\n"
            + fence
        )
        self.assertEqual(validate_python_code_blocks(source), [])

    def test_detects_pass_only_function_stub(self):
        fence = chr(96) * 3
        source = (
            fence + "python\n"
            "class Solution:\n"
            "    def reverseBits(self, n: int) -> int:\n"
            "        pass\n"
            + fence
        )
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("미완성 함수" in issue for issue in issues))

    def test_detects_ellipsis_only_function_stub(self):
        fence = chr(96) * 3
        source = (
            fence + "python\n"
            "def not_finished(value):\n"
            "    ...\n"
            + fence
        )
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("미완성 함수" in issue for issue in issues))

    def test_detects_tilde_fenced_python_too(self):
        source = "~~~~python\ndef example():\n    pass\n~~~~"
        issues = validate_python_code_blocks(source)

        self.assertTrue(any("미완성 함수" in issue for issue in issues))

    def test_noop_loop_detection_supports_tilde_fences(self):
        source = "~~~python\nfor item in values:\n    pass\n~~~"
        self.assertTrue(has_noop_loop_code(source))

    def test_language_validator_rejects_java_in_python_algorithm_section(self):
        source = "~~~java\nclass Solution {}\n~~~"
        issues = validate_code_languages(source)

        self.assertTrue(any("java" in issue for issue in issues))

    def test_language_validator_accepts_python_and_text_examples(self):
        source = (
            "~~~python\ndef solve():\n    return 1\n~~~\n"
            "~~~text\nInput: [1, 2, 3]\n~~~"
        )
        self.assertEqual(validate_code_languages(source), [])

    def test_language_validator_flags_unlabeled_solution_code(self):
        source = "~~~\ndef solve():\n    return 1\n~~~"
        issues = validate_code_languages(source)

        self.assertTrue(any("언어 정보가 없습니다" in issue for issue in issues))

    def test_text_output_block_does_not_satisfy_required_code(self):
        source = "~~~text\nInput: [1, 2, 3]\nOutput: [1, 3, 2]\n~~~"
        self.assertFalse(has_real_code(source))

    def test_python_solution_block_satisfies_required_code(self):
        source = "~~~python\ndef solve():\n    return 1\n~~~"
        self.assertTrue(has_real_code(source))


if __name__ == "__main__":
    unittest.main()
