import tempfile
import unittest
from pathlib import Path

from verify.readability_audit import audit_readability


class ReadabilityAuditTests(unittest.TestCase):
    def test_audits_korean_and_english_articles_without_modifying_them(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            korean_path = root / "output_files" / "algorithm" / "korean.mdx"
            english_path = root / "output_files" / "algorithm" / "en" / "english.mdx"
            korean_path.parent.mkdir(parents=True)
            english_path.parent.mkdir(parents=True)

            ko_sentence = ("가" * 120) + "."
            ko_paragraph = " ".join([ko_sentence] * 4)
            en_sentence = " ".join(["implementationdetail"] * 24) + "."
            en_paragraph = " ".join([en_sentence] * 4)

            korean_content = (
                "---\ntitle: \"한국어 글\"\nsummary: \"요약\"\n---\n\n"
                "## 접근 방법\n\n" + ko_paragraph + "\n\n"
                "## Sources\n\n- Source: https://example.com"
            )
            english_content = (
                "---\ntitle: \"English article\"\nsummary: \"Summary\"\n---\n\n"
                "## Approach\n\n" + en_paragraph + "\n\n"
                "## Sources\n\n- Source: https://example.com"
            )
            korean_path.write_text(korean_content, encoding="utf-8")
            english_path.write_text(english_content, encoding="utf-8")

            report = audit_readability(root)

            self.assertEqual(report["mode"], "read_only_audit")
            self.assertEqual(report["files_scanned"], 2)
            self.assertEqual(report["files_with_issues"], 2)
            self.assertEqual(report["by_language"]["ko"]["files_with_issues"], 1)
            self.assertEqual(report["by_language"]["en"]["files_with_issues"], 1)
            self.assertEqual(
                {row["language"] for row in report["violations"]},
                {"ko", "en"},
            )
            self.assertEqual(korean_path.read_text(encoding="utf-8"), korean_content)
            self.assertEqual(english_path.read_text(encoding="utf-8"), english_content)

    def test_ignores_code_fences_and_source_sections(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            article = root / "output_files" / "troubleshooting" / "example.mdx"
            article.parent.mkdir(parents=True)
            code = "가" * 1000
            article.write_text(
                "---\ntitle: \"Example\"\nsummary: \"Summary\"\n---\n\n"
                "## Symptom\n\nA short paragraph.\n\n"
                "```python\n# " + code + "\n```\n\n"
                "## Sources\n\n" + ("- Source item\n" * 8),
                encoding="utf-8",
            )

            report = audit_readability(root)

            self.assertEqual(report["files_scanned"], 1)
            self.assertEqual(report["files_with_issues"], 0)
            self.assertEqual(report["violations"], [])


if __name__ == "__main__":
    unittest.main()
