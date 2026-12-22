import json
import unittest

from topics.note_format import parse_note_text
from verify.algorithm_runtime import (
    _validate_solution_source,
    parse_algorithm_test_manifest,
    validate_and_run_algorithm_tests,
)


def _draft(section: str, source: str, entrypoint: str, cases: list[dict]) -> tuple[str, dict[str, str]]:
    manifest = {
        "solutions": [{
            "section": section,
            "block_index": 0,
            "entrypoint": entrypoint,
            "cases": cases,
        }]
    }
    raw = (
        "{/* ALGORITHM_TESTS\n"
        + json.dumps(manifest, ensure_ascii=False)
        + "\n*/}\n"
        + "제목: [코딩테스트] 테스트\n"
        + "요약: 실행 테스트\n"
        + "## 풀이\n"
        + "~~~python\n"
        + source
        + "\n~~~\n"
    )
    return raw, {"풀이": "~~~python\n" + source + "\n~~~"}


class AlgorithmRuntimeTests(unittest.TestCase):
    def test_parses_nested_json_objects_in_hidden_manifest(self):
        cases = [
            {
                "args": [{"values": [1, 2], "nested": {"key": "a } b"}}],
                "expected": {"ok": True},
                "source_example": True,
            },
            {"args": [[], 0], "expected": [], "comparison": "exact"},
            {"args": [[1], 1], "expected": [1]},
        ]
        raw, sections = _draft("풀이", "def solve(value):\n    return value", "solve", cases)

        specs, issues = parse_algorithm_test_manifest(raw, sections)

        self.assertEqual(issues, [])
        self.assertEqual(len(specs), 1)
        self.assertEqual(len(specs[0].cases), 3)

    def test_accepts_legacy_html_manifest_for_existing_drafts(self):
        cases = [
            {"args": [1], "expected": 1, "source_example": True},
            {"args": [2], "expected": 2},
            {"args": [3], "expected": 3},
        ]
        raw, sections = _draft("풀이", "def solve(value):\\n    return value", "solve", cases)
        legacy = raw.replace("{/* ALGORITHM_TESTS", "<!-- ALGORITHM_TESTS").replace("*/}", "-->")

        specs, issues = parse_algorithm_test_manifest(legacy, sections)

        self.assertEqual(issues, [])
        self.assertEqual(len(specs), 1)

    def test_rejects_manifest_after_first_section_heading(self):
        cases = [
            {"args": [1], "expected": 1, "source_example": True},
            {"args": [2], "expected": 2},
            {"args": [3], "expected": 3},
        ]
        raw, sections = _draft("풀이", "def solve(value):\n    return value", "solve", cases)
        marker_start = raw.index("{/* ALGORITHM_TESTS")
        marker_end = raw.index("*/}", marker_start) + 3
        manifest = raw[marker_start:marker_end]
        without_manifest = raw[:marker_start] + raw[marker_end:]
        misplaced = without_manifest.replace("## 풀이", "## 풀이\n" + manifest, 1)

        specs, issues = parse_algorithm_test_manifest(misplaced, sections)

        self.assertEqual(specs, [])
        self.assertTrue(any("ALGORITHM_TESTS" in issue for issue in issues))

    def test_requires_at_least_one_official_example_case(self):
        cases = [
            {"args": [1], "expected": 1},
            {"args": [2], "expected": 2},
            {"args": [3], "expected": 3},
        ]
        raw, sections = _draft("풀이", "def solve(value):\n    return value", "solve", cases)

        _, issues = parse_algorithm_test_manifest(raw, sections)

        source_example_issues = [issue for issue in issues if "source_example" in issue]
        self.assertEqual(len(source_example_issues), 1)
        self.assertIn("JSON Boolean", source_example_issues[0])
        self.assertIn("args/expected", source_example_issues[0])

    def test_runs_class_method_against_exact_and_unordered_cases(self):
        source = (
            "class Solution:\n"
            "    def twoSum(self, nums, target):\n"
            "        seen = {}\n"
            "        for i, value in enumerate(nums):\n"
            "            if target - value in seen:\n"
            "                return [seen[target - value], i]\n"
            "            seen[value] = i\n"
        )
        cases = [
            {"args": [[2, 7, 11, 15], 9], "expected": [0, 1], "comparison": "unordered_list", "source_example": True},
            {"args": [[3, 2, 4], 6], "expected": [1, 2], "comparison": "unordered_list"},
            {"args": [[3, 3], 6], "expected": [0, 1], "comparison": "unordered_list"},
        ]
        raw, sections = _draft("풀이", source, "Solution.twoSum", cases)

        issues = validate_and_run_algorithm_tests(raw, sections)

        self.assertEqual(issues, [])

    def test_hidden_manifest_is_not_rendered_as_a_note_section(self):
        cases = [
            {"args": [1], "expected": 1, "source_example": True},
            {"args": [2], "expected": 2},
            {"args": [3], "expected": 3},
        ]
        raw, _ = _draft("풀이", "def solve(value):\n    return value", "solve", cases)

        parsed = parse_note_text(raw, ["풀이"])

        self.assertIsNotNone(parsed)
        self.assertNotIn("ALGORITHM_TESTS", parsed["sections"]["풀이"])
        self.assertNotIn("solutions", parsed["sections"]["풀이"])

    def test_runs_list_node_inputs_and_outputs(self):
        source = (
            "class Solution:\n"
            "    def middleNode(self, head):\n"
            "        slow = fast = head\n"
            "        while fast and fast.next:\n"
            "            slow = slow.next\n"
            "            fast = fast.next.next\n"
            "        return slow\n"
        )
        cases = [
            {"args": [{"__type__": "ListNode", "values": [1, 2, 3, 4, 5]}], "expected": [3, 4, 5], "source_example": True},
            {"args": [{"__type__": "ListNode", "values": [1, 2]}], "expected": [2]},
            {"args": [{"__type__": "ListNode", "values": [9]}], "expected": [9]},
        ]
        raw, sections = _draft("풀이", source, "Solution.middleNode", cases)

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_runs_tree_node_inputs(self):
        source = (
            "from typing import Optional\n"
            "class Solution:\n"
            "    def maxDepth(self, root: Optional[TreeNode]) -> int:\n"
            "        if root is None:\n"
            "            return 0\n"
            "        return 1 + max(self.maxDepth(root.left), self.maxDepth(root.right))\n"
        )
        cases = [
            {"args": [{"__type__": "TreeNode", "level_order": [3, 9, 20, None, None, 15, 7]}], "expected": 3, "source_example": True},
            {"args": [{"__type__": "TreeNode", "level_order": [1]}], "expected": 1},
            {"args": [{"__type__": "TreeNode", "level_order": []}], "expected": 0},
        ]
        raw, sections = _draft("풀이", source, "Solution.maxDepth", cases)

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_runs_nary_tree_node_inputs(self):
        primary = (
            "class Solution:\n"
            "    def maxDepth(self, root: 'Node'):\n"
            "        if root is None:\n"
            "            return 0\n"
            "        return 1 + max((self.maxDepth(child) for child in root.children), default=0)\n"
        )
        alternative = (
            "from collections import deque\n"
            "def maxDepth_bfs(root):\n"
            "    if root is None:\n"
            "        return 0\n"
            "    queue = deque([root])\n"
            "    depth = 0\n"
            "    while queue:\n"
            "        for _ in range(len(queue)):\n"
            "            node = queue.popleft()\n"
            "            queue.extend(node.children)\n"
            "        depth += 1\n"
            "    return depth\n"
        )
        official_tree = {
            "__type__": "NaryTreeNode",
            "val": 1,
            "children": [
                {"val": 3, "children": [{"val": 5, "children": []}, {"val": 6, "children": []}]},
                {"val": 2, "children": []},
                {"val": 4, "children": []},
            ],
        }
        primary_cases = [
            {"args": [official_tree], "expected": 3, "source_example": True},
            {
                "args": [{"__type__": "NaryTreeNode", "val": 1, "children": [{"val": 2, "children": []}]}],
                "expected": 2,
            },
            {"args": [None], "expected": 0},
        ]
        alternative_cases = [
            {"args": [official_tree], "expected": 3, "source_example": True},
            {
                "args": [{"__type__": "NaryTreeNode", "val": 1, "children": [{"val": 2, "children": []}]}],
                "expected": 2,
            },
            {"args": [None], "expected": 0},
        ]
        manifest = {
            "solutions": [
                {"section": "풀이", "block_index": 0, "entrypoint": "Solution.maxDepth", "cases": primary_cases},
                {"section": "다른 풀이 방법", "block_index": 0, "entrypoint": "maxDepth_bfs", "cases": alternative_cases},
            ]
        }
        raw = (
            "{/* ALGORITHM_TESTS\n"
            + json.dumps(manifest, ensure_ascii=False)
            + "\n*/}\n"
            + "제목: [코딩테스트] N-ary tree depth\n"
            + "요약: N-ary tree depth runtime tests\n"
            + "## 풀이\n~~~python\n" + primary + "~~~\n"
            + "## 다른 풀이 방법\n~~~python\n" + alternative + "~~~\n"
        )
        sections = {
            "풀이": "~~~python\n" + primary + "~~~",
            "다른 풀이 방법": "~~~python\n" + alternative + "~~~",
        }

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_runs_clone_graph_with_graph_node_adapter(self):
        primary = (
            "from collections import deque\n"
            "class Solution:\n"
            "    def cloneGraph(self, node):\n"
            "        if node is None:\n"
            "            return None\n"
            "        clones = {node: Node(node.val)}\n"
            "        queue = deque([node])\n"
            "        while queue:\n"
            "            current = queue.popleft()\n"
            "            for neighbor in current.neighbors:\n"
            "                if neighbor not in clones:\n"
            "                    clones[neighbor] = Node(neighbor.val)\n"
            "                    queue.append(neighbor)\n"
            "                clones[current].neighbors.append(clones[neighbor])\n"
            "        return clones[node]\n"
        )
        alternative = (
            "class Solution:\n"
            "    def cloneGraph_dfs(self, node):\n"
            "        clones = {}\n"
            "        def dfs(current):\n"
            "            if current is None:\n"
            "                return None\n"
            "            if current in clones:\n"
            "                return clones[current]\n"
            "            copy = Node(current.val)\n"
            "            clones[current] = copy\n"
            "            for neighbor in current.neighbors:\n"
            "                copy.neighbors.append(dfs(neighbor))\n"
            "            return copy\n"
            "        return dfs(node)\n"
        )
        graph_cases = [
            {
                "args": [{"__type__": "GraphNode", "adjacency_list": [[2, 4], [1, 3], [2, 4], [1, 3]]}],
                "expected": [[2, 4], [1, 3], [2, 4], [1, 3]],
                "source_example": True,
            },
            {
                "args": [{"__type__": "GraphNode", "adjacency_list": [[]]}],
                "expected": [[]],
            },
            {
                "args": [{"__type__": "GraphNode", "adjacency_list": [[2], [1, 3], [2]]}],
                "expected": [[2], [1, 3], [2]],
            },
        ]
        manifest = {
            "solutions": [
                {"section": "풀이", "block_index": 0, "entrypoint": "Solution.cloneGraph", "cases": graph_cases},
                {"section": "다른 풀이 방법", "block_index": 0, "entrypoint": "Solution.cloneGraph_dfs", "cases": graph_cases},
            ]
        }
        raw = (
            "{/* ALGORITHM_TESTS\n"
            + json.dumps(manifest, ensure_ascii=False)
            + "\n*/}\n"
            + "제목: [코딩테스트] 그래프 복제\n"
            + "요약: GraphNode의 연결 관계를 깊은 복사합니다.\n"
            + "## 풀이\n~~~python\n" + primary + "~~~\n"
            + "## 다른 풀이 방법\n~~~python\n" + alternative + "~~~\n"
        )
        sections = {
            "풀이": "~~~python\n" + primary + "~~~",
            "다른 풀이 방법": "~~~python\n" + alternative + "~~~",
        }

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_runs_tree_node_identity_reference_paths(self):
        source = (
            "class Solution:\n"
            "    def getTargetCopy(self, original, cloned, target):\n"
            "        if original is None:\n"
            "            return None\n"
            "        stack = [(original, cloned)]\n"
            "        while stack:\n"
            "            original_node, cloned_node = stack.pop()\n"
            "            if original_node is target:\n"
            "                return cloned_node\n"
            "            if original_node.right:\n"
            "                stack.append((original_node.right, cloned_node.right))\n"
            "            if original_node.left:\n"
            "                stack.append((original_node.left, cloned_node.left))\n"
            "        return None\n"
        )
        cases = [
            {
                "args": [
                    {"__type__": "TreeNode", "level_order": [7, 4, 3, None, None, 6, 19]},
                    {"__type__": "TreeNode", "level_order": [7, 4, 3, None, None, 6, 19]},
                    {"__type__": "TreeNodeRef", "path": "R"},
                ],
                "expected": None,
                "expected_node_path": "R",
                "source_example": True,
            },
            {
                "args": [
                    {"__type__": "TreeNode", "level_order": [1, 2, 2, 3]},
                    {"__type__": "TreeNode", "level_order": [1, 2, 2, 3]},
                    {"__type__": "TreeNodeRef", "path": "LL"},
                ],
                "expected": None,
                "expected_node_path": "LL",
            },
            {
                "args": [
                    {"__type__": "TreeNode", "level_order": [1, 2, 3]},
                    {"__type__": "TreeNode", "level_order": [1, 2, 3]},
                    {"__type__": "TreeNodeRef", "path": ""},
                ],
                "expected": None,
                "expected_node_path": "",
            },
        ]
        raw, sections = _draft("풀이", source, "Solution.getTargetCopy", cases)

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_checks_in_place_mutations(self):
        source = (
            "class Solution:\n"
            "    def moveZeroes(self, nums):\n"
            "        write = 0\n"
            "        for value in nums:\n"
            "            if value != 0:\n"
            "                nums[write] = value\n"
            "                write += 1\n"
            "        for index in range(write, len(nums)):\n"
            "            nums[index] = 0\n"
        )
        cases = [
            {"args": [[0, 1, 0, 3, 12]], "expected": None, "expected_args": [[1, 3, 12, 0, 0]], "source_example": True},
            {"args": [[0]], "expected": None, "expected_args": [[0]]},
            {"args": [[1, 2, 3]], "expected": None, "expected_args": [[1, 2, 3]]},
        ]
        raw, sections = _draft("풀이", source, "Solution.moveZeroes", cases)

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_runs_alternative_solution_when_python_code_is_present(self):
        primary = "def solve(value):\n    return value * 2"
        alternative = "def solve_alt(value):\n    return sum([value, value])"
        cases_primary = [
            {"args": [2], "expected": 4, "source_example": True},
            {"args": [0], "expected": 0},
            {"args": [-3], "expected": -6},
        ]
        cases_alternative = [
            {"args": [2], "expected": 4, "source_example": True},
            {"args": [0], "expected": 0},
            {"args": [-3], "expected": -6},
        ]
        manifest = {
            "solutions": [
                {"section": "풀이", "block_index": 0, "entrypoint": "solve", "cases": cases_primary},
                {"section": "다른 풀이 방법", "block_index": 0, "entrypoint": "solve_alt", "cases": cases_alternative},
            ]
        }
        raw = (
            "{/* ALGORITHM_TESTS\n"
            + json.dumps(manifest, ensure_ascii=False)
            + "\n*/}\n"
            + "제목: [코딩테스트] 테스트\n"
            + "요약: 실행 테스트\n"
            + "## 풀이\n~~~python\n" + primary + "\n~~~\n"
            + "## 다른 풀이 방법\n~~~python\n" + alternative + "\n~~~\n"
        )
        sections = {
            "풀이": "~~~python\n" + primary + "\n~~~",
            "다른 풀이 방법": "~~~python\n" + alternative + "\n~~~",
        }

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_round_trips_unpaired_unicode_surrogates_through_runner(self):
        # Some model outputs can contain isolated surrogate code points. They must
        # not crash UTF-8 stdin/stdout while passing test data to the child runner.
        surrogate = "\ud800"
        source = "def echo(value):\n    return value"
        cases = [
            {"args": [surrogate], "expected": surrogate, "source_example": True},
            {"args": ["plain"], "expected": "plain"},
            {"args": [""], "expected": ""},
        ]
        raw, sections = _draft("풀이", source, "echo", cases)

        self.assertEqual(validate_and_run_algorithm_tests(raw, sections), [])

    def test_fails_when_output_does_not_match_expected_value(self):
        source = "def solve(value):\n    return value + 1"
        cases = [
            {"args": [1], "expected": 1, "source_example": True},
            {"args": [2], "expected": 3},
            {"args": [3], "expected": 4},
        ]
        raw, sections = _draft("풀이", source, "solve", cases)

        issues = validate_and_run_algorithm_tests(raw, sections)

        self.assertTrue(any("결과 불일치" in issue for issue in issues))

    def test_allows_private_helper_methods(self):
        source = (
            "class Solution:\n"
            "    def solve(self, value):\n"
            "        return self._double(value)\n"
            "    def _double(self, value):\n"
            "        return value * 2\n"
        )
        self.assertEqual(_validate_solution_source(source), [])

    def test_rejects_dunder_attribute_access(self):
        source = "def solve(value):\n    return value.__class__"
        issues = _validate_solution_source(source)

        self.assertTrue(any("dunder" in issue or "내부/시스템" in issue for issue in issues))

    def test_rejects_disallowed_imports_before_execution(self):
        source = "import os\n\ndef solve(value):\n    return value"
        issues = _validate_solution_source(source)

        self.assertTrue(any("허용하지 않는 import" in issue for issue in issues))

    def test_requires_a_manifest(self):
        issues = validate_and_run_algorithm_tests("제목: no manifest", {"풀이": "~~~python\npass\n~~~"})

        self.assertTrue(any("ALGORITHM_TESTS" in issue for issue in issues))


if __name__ == "__main__":
    unittest.main()
