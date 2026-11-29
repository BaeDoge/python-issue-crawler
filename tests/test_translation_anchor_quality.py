import unittest
from types import SimpleNamespace

from topics.translate import (
    _fixed_translation_issues,
    extract_literal_anchors,
    missing_literal_anchors,
)


class TranslationAnchorQualityTests(unittest.TestCase):
    def test_extracts_inline_code_urls_and_custom_components(self):
        tick = chr(96)
        source = (
            "Use " + tick + "Solution.twoSum" + tick + " and "
            + tick + "python -m pip" + tick + ". "
            "[Docs](https://example.com/guide) "
            "<Callout title=\"Info\">text</Callout>"
        )
        anchors = extract_literal_anchors(source)
        self.assertIn("inline:Solution.twoSum", anchors)
        self.assertIn("inline:python -m pip", anchors)
        self.assertIn("url:https://example.com/guide", anchors)
        self.assertIn("component:Callout", anchors)

    def test_detects_case_sensitive_identifier_changes(self):
        tick = chr(96)
        missing = missing_literal_anchors(
            "Use " + tick + "referenceElement.get" + tick + ".",
            "Use " + tick + "referenceelement.get" + tick + ".",
        )
        self.assertIn("inline:referenceElement.get", missing)

    def test_accepts_preserved_literals(self):
        tick = chr(96)
        self.assertEqual(
            missing_literal_anchors(
                "[Docs](https://example.com/guide) and " + tick + "Solution.twoSum" + tick,
                "[Docs](https://example.com/guide) and " + tick + "Solution.twoSum" + tick,
            ),
            [],
        )

    def test_all_fixed_topics_preserve_inline_code_and_links(self):
        tick = chr(96)
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Two Sum",
            "summary": tick + "Solution.twoSum" + tick + "의 동작을 설명합니다.",
            "sections": {
                "문제": "자세한 내용은 [원문](https://example.com/two-sum)을 참고합니다."
            },
        }
        en = {
            "title": "[Coding Test] Two Sum",
            "summary": "This explains " + tick + "Solution.twoSum" + tick + ".",
            "sections": {
                "Problem": "See the [source](https://example.com/two-sum) for details."
            },
        }
        self.assertEqual(_fixed_translation_issues(spec, ko, en), [])

    def test_rejects_changed_links_for_non_troubleshooting_topic(self):
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {
            "title": "[코딩테스트] Two Sum",
            "summary": "문제를 설명합니다.",
            "sections": {"문제": "[원문](https://example.com/two-sum)"},
        }
        en = {
            "title": "[Coding Test] Two Sum",
            "summary": "This explains the problem.",
            "sections": {"Problem": "[source](https://example.com/other)"},
        }
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertTrue(any("링크" in issue for issue in issues))

    def test_fixed_translation_requires_summary(self):
        spec = SimpleNamespace(
            key="algorithm",
            category_prefix_en="[Coding Test]",
            section_names=("문제",),
            section_names_en=("Problem",),
        )
        ko = {"title": "[코딩테스트] Example", "summary": "설명", "sections": {"문제": "설명"}}
        en = {"title": "[Coding Test] Example", "summary": " ", "sections": {"Problem": "Description"}}
        issues = _fixed_translation_issues(spec, ko, en)
        self.assertTrue(any("Summary가 비어" in issue for issue in issues))


if __name__ == "__main__":
    unittest.main()
