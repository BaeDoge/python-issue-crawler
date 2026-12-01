import unittest
from unittest.mock import patch

from sources.evidence import EvidenceBundle


class EvidenceBundleTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "context_text": (
                "Question: pip install failed with externally-managed-environment.\n"
                "Accepted answer: create and activate a virtual environment."
            ),
            "review_context": (
                "Question: pip install failed with externally-managed-environment.\n"
                "Accepted answer: create and activate a virtual environment."
            ),
            "verifier_context": (
                "Question: pip install failed with externally-managed-environment.\n"
                "Accepted answer: create and activate a virtual environment.\n"
                "Secondary reference: a related article describes the same PEP 668 issue."
            ),
            "sources": [
                {
                    "platform": "StackOverflow",
                    "title": "pip externally-managed-environment",
                    "url": "https://stackoverflow.com/questions/100",
                    "author": "question author",
                },
                {
                    "platform": "Tistory",
                    "title": "PEP 668 troubleshooting",
                    "url": "https://example.tistory.com/1",
                },
                {
                    "platform": "StackOverflow",
                    "title": "pip externally-managed-environment",
                    "url": "https://stackoverflow.com/questions/100",
                    "author": "duplicate source record",
                },
            ],
        }

    def test_writer_and_verifier_share_one_canonical_context(self):
        bundle = EvidenceBundle.from_context(
            topic_key="troubleshooting",
            topic_title="pip externally-managed-environment",
            context=self.context,
        )
        prompt_evidence = bundle.render_for_prompt()

        self.assertEqual(prompt_evidence, bundle.render_for_prompt())
        self.assertIn("externally-managed-environment", prompt_evidence)
        self.assertIn("same PEP 668 issue", prompt_evidence)
        self.assertEqual(bundle.shared_context.count("Question:"), 1)
        self.assertIn("Secondary reference", bundle.shared_context)

    def test_sources_have_stable_ids_roles_and_priority(self):
        first = EvidenceBundle.from_context(
            topic_key="troubleshooting",
            topic_title="pip externally-managed-environment",
            context=self.context,
        )
        second = EvidenceBundle.from_context(
            topic_key="troubleshooting",
            topic_title="pip externally-managed-environment",
            context=self.context,
        )
        self.assertEqual(len(first.sources), 2)
        self.assertEqual(
            [item.id for item in first.sources],
            [item.id for item in second.sources],
        )
        self.assertEqual(first.sources[0].role, "primary_qna")
        self.assertEqual(first.sources[0].priority, 1)
        self.assertEqual(first.sources[1].role, "secondary_article")
        self.assertEqual(first.sources[1].priority, 2)

    def test_context_hash_and_manifest_are_reproducible(self):
        first = EvidenceBundle.from_context(
            topic_key="algorithm",
            topic_title="Two Sum",
            context={
                "context_text": "Problem statement and constraints.",
                "sources": [{
                    "platform": "LeetCode",
                    "title": "Two Sum",
                    "url": "https://leetcode.com/problems/two-sum/",
                }],
            },
        )
        second = EvidenceBundle.from_context(
            topic_key="algorithm",
            topic_title="Two Sum",
            context={
                "context_text": "Problem statement and constraints.",
                "sources": [{
                    "platform": "LeetCode",
                    "title": "Two Sum",
                    "url": "https://leetcode.com/problems/two-sum/",
                }],
            },
        )
        self.assertEqual(first.context_sha256, second.context_sha256)
        self.assertEqual(first.source_manifest_sha256, second.source_manifest_sha256)
        manifest = first.to_manifest()
        self.assertTrue(manifest["writer_verifier_shared"])
        self.assertEqual(manifest["source_count"], 1)
        self.assertEqual(manifest["context_chars"], len(first.shared_context))
        self.assertEqual(manifest["deterministic_context_chars"], 0)
        self.assertEqual(manifest["deterministic_context_sha256"], first.deterministic_context_sha256)

    def test_distinct_review_context_is_not_silently_dropped(self):
        bundle = EvidenceBundle.from_context(
            topic_key="opensource",
            topic_title="Example repository",
            context={
                "context_text": "README excerpt and repository description.",
                "review_context": "Additional official source file excerpt.",
                "sources": [],
            },
        )
        self.assertIn("README excerpt", bundle.shared_context)
        self.assertIn("Additional official source file excerpt", bundle.shared_context)

    def test_context_without_source_records_remains_available(self):
        bundle = EvidenceBundle.from_context(
            topic_key="paper-review",
            topic_title="Example paper",
            context={"context_text": "Abstract excerpt without a source record."},
        )
        self.assertIn("Abstract excerpt", bundle.render_for_prompt())
        self.assertEqual(bundle.to_manifest()["source_count"], 0)

    def test_source_manifest_contains_no_full_evidence_text(self):
        bundle = EvidenceBundle.from_context(
            topic_key="troubleshooting",
            topic_title="Example",
            context={
                "context_text": "A long source excerpt that must stay out of metadata.",
                "sources": [{
                    "platform": "StackOverflow",
                    "title": "Example",
                    "url": "https://stackoverflow.com/questions/200",
                }],
            },
        )
        manifest = bundle.to_manifest()
        self.assertNotIn("long source excerpt", str(manifest))
        self.assertIn("context_sha256", manifest)
        self.assertIn("source_manifest_sha256", manifest)


    def test_prompt_context_is_bounded_and_same_for_writer_and_verifier(self):
        long_context = "PRIMARY_EVIDENCE " + ("x" * 20000)
        with patch.dict("os.environ", {"SHARED_EVIDENCE_MAX_PROMPT_CHARS": "8000"}):
            bundle = EvidenceBundle.from_context(
                topic_key="opensource",
                topic_title="Large repository",
                context={"context_text": long_context},
            )
        prompt_text = bundle.render_for_prompt()
        self.assertLessEqual(len(prompt_text), 8000)
        self.assertEqual(prompt_text, bundle.render_for_prompt())
        self.assertTrue(bundle.context_truncated)
        manifest = bundle.to_manifest()
        self.assertTrue(manifest["context_truncated"])
        self.assertEqual(manifest["prompt_text_chars"], len(prompt_text))
        self.assertEqual(manifest["prompt_text_sha256"], bundle.prompt_text_sha256)


    def test_deterministic_validator_context_is_tracked_separately(self):
        bundle = EvidenceBundle.from_context(
            topic_key="troubleshooting",
            topic_title="Example error",
            context={
                "context_text": "Writer and Verifier shared source excerpts.",
                "review_context": "Narrow primary evidence used by deterministic checks.",
                "sources": [],
            },
        )
        manifest = bundle.to_manifest()
        self.assertEqual(
            manifest["deterministic_context_chars"],
            len("Narrow primary evidence used by deterministic checks."),
        )
        self.assertNotEqual(
            manifest["deterministic_context_sha256"],
            manifest["context_sha256"],
        )


if __name__ == "__main__":
    unittest.main()
