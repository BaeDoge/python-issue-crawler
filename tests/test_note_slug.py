import unittest

from output.note import _extra_frontmatter_lines, _render_frontmatter, _slugify


class NoteSlugTests(unittest.TestCase):
    def test_shared_frontmatter_builder_preserves_extra_metadata(self):
        rendered = _render_frontmatter(
            title="Example title",
            summary="Example summary",
            tag="Algorithm",
            extra={"difficulty": "Easy", "topics": ["Array"]},
        )

        self.assertTrue(rendered.startswith("---\n"))
        self.assertIn('title: "Example title"', rendered)
        self.assertIn('summary: "Example summary"', rendered)
        self.assertIn('tag: "Algorithm"', rendered)
        self.assertIn('difficulty: "Easy"', rendered)
        self.assertIn('  - "Array"', rendered)
        self.assertTrue(rendered.endswith("---\n\n"))

    def test_uses_original_problem_title_for_korean_algorithm_article(self):
        slug = _slugify(
            "[코딩테스트] 증가하는 삼중 부분수열 탐지",
            "algorithm",
            sources=[{"platform": "LeetCode", "title": "Increasing Triplet Subsequence"}],
        )
        self.assertEqual(slug, "increasing-triplet-subsequence")

    def test_uses_original_question_url_when_source_title_is_not_usable(self):
        slug = _slugify(
            "[트러블슈팅] 지역 변수 참조 오류",
            "troubleshooting",
            sources=[{
                "platform": "StackOverflow",
                "title": "질문",
                "url": "https://stackoverflow.com/questions/15367760/unboundlocalerror-local-variable-referenced-before-assignment",
            }],
        )
        self.assertEqual(slug, "unboundlocalerror-local-variable-referenced-before-assignmen")

    def test_source_backed_algorithm_metadata_is_serialized(self):
        rendered = _extra_frontmatter_lines({
            "difficulty": "Medium",
            "topics": ["Array", "Hash Table", "Array", ""],
        })
        self.assertIn('difficulty: "Medium"', rendered)
        self.assertIn('topics:', rendered)
        self.assertIn('  - "Array"', rendered)
        self.assertIn('  - "Hash Table"', rendered)
        self.assertEqual(rendered.count('  - "Array"'), 1)

    def test_unverified_algorithm_metadata_is_omitted(self):
        rendered = _extra_frontmatter_lines({
            "difficulty": "Expert",
            "topics": [],
        })
        self.assertEqual(rendered, "")

    def test_korean_only_title_uses_stable_non_timestamp_fallback(self):
        sources = [{"platform": "Example", "url": "https://example.com/글"}]
        first = _slugify("[트러블슈팅] 한글만 있는 제목", "troubleshooting", sources=sources)
        second = _slugify("[트러블슈팅] 한글만 있는 제목", "troubleshooting", sources=sources)

        self.assertEqual(first, second)
        self.assertRegex(first, r"^troubleshooting-[0-9a-f]{8}$")
        self.assertNotRegex(first, r"\d{8}-\d{6}$")


if __name__ == "__main__":
    unittest.main()
