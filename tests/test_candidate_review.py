import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import candidate_review
from topics import _common


class CandidateReviewTests(unittest.TestCase):
    def test_preview_filters_duplicates_and_adds_related_topics(self):
        candidates = [
            {
                "title": "Docker container exits unexpectedly",
                "link": "https://stackoverflow.com/questions/10/docker-exit",
                "body_excerpt": "The container exits after startup.",
                "topic_area": "인프라·운영",
            },
            {
                "title": "Redis connection refused",
                "link": "https://stackoverflow.com/questions/11/redis",
            },
        ]
        existing = [{"title": "Docker container exits with code 1"}]
        related = [{
            "title": "Docker container exits with code 1",
            "score": 0.61,
            "topic_context": "Container startup failure",
        }]
        spec = SimpleNamespace(
            key="troubleshooting",
            label="트러블슈팅",
            gather_candidates=Mock(return_value=candidates),
        )

        with patch.object(candidate_review, "known_topics", return_value=existing), patch.object(
            candidate_review,
            "filter_candidates",
            return_value=(
                [candidates[1]],
                [{"candidate": candidates[0], "reason": "기존 글과 중복"}],
            ),
        ) as filter_candidates, patch.object(
            candidate_review, "find_related_topics", return_value=related
        ) as related_topics:
            result = candidate_review.collect_candidate_preview(spec, limit=5)

        self.assertEqual(result["discovered_count"], 2)
        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["duplicate_skips"][0]["reason"], "기존 글과 중복")
        self.assertEqual(result["candidates"][0]["review_related_topics"], related)
        self.assertEqual(result["candidates"][0]["preview_index"], 1)
        filter_candidates.assert_called_once()
        related_topics.assert_called_once()

    def test_preview_limit_is_applied_after_duplicate_filtering(self):
        candidates = [
            {"title": "Candidate A", "link": "https://example.com/a"},
            {"title": "Candidate B", "link": "https://example.com/b"},
        ]
        spec = SimpleNamespace(
            key="algorithm",
            label="알고리즘",
            gather_candidates=lambda: candidates,
        )
        with patch.object(candidate_review, "known_topics", return_value=[]), patch.object(
            candidate_review, "filter_candidates", return_value=(candidates, [])
        ), patch.object(candidate_review, "find_related_topics", return_value=[]):
            result = candidate_review.collect_candidate_preview(spec, limit=1)

        self.assertEqual(result["candidate_count"], 2)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["candidates"][0]["title"], "Candidate A")

    def test_approved_candidate_skips_scout_and_never_falls_back_to_another_topic(self):
        candidate = {
            "title": "Approved candidate",
            "link": "https://stackoverflow.com/questions/100/approved",
        }
        spec = SimpleNamespace(
            key="troubleshooting",
            label="트러블슈팅",
            gather_candidates=Mock(),
        )

        with patch.object(_common.history, "known_topics", return_value=[]), patch.object(
            _common.history, "filter_candidates", return_value=([candidate], [])
        ), patch.object(_common, "build_scout_agent") as scout, patch.object(
            _common, "_pick_candidate_with_context", return_value=(None, {}, [candidate])
        ) as pick_context, patch.object(_common.history, "mark_attempted") as mark_attempted:
            result = _common.run_topic(spec, selected_candidate=candidate)

        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "no_context")
        spec.gather_candidates.assert_not_called()
        scout.assert_not_called()
        self.assertFalse(pick_context.call_args.kwargs["allow_fallback"])
        mark_attempted.assert_not_called()


if __name__ == "__main__":
    unittest.main()
