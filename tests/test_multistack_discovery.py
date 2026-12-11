import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from sources import web
from sources.algorithm import _select_diverse_candidates
from verify.troubleshooting_eligibility import evaluate_troubleshooting_topic


class MultiStackDiscoveryTests(unittest.TestCase):
    def test_broad_discovery_uses_requested_non_python_tag_and_independent_cursor(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch("config.OUTPUT_DIR", Path(temporary)), patch.object(
                web, "_get_json", return_value={"items": [], "has_more": True}
            ) as get_json:
                page, items = web._broad_discovery_page("activity", tag="javascript")

            self.assertEqual(page, 1)
            self.assertEqual(items, [])
            params = parse_qs(urlparse(get_json.call_args.args[0]).query)
            self.assertEqual(params["tagged"], ["javascript"])
            self.assertNotIn("nottagged", params)

            state = json.loads(
                (Path(temporary) / "troubleshooting_discovery_state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(state["javascript:activity"], 2)
            self.assertNotIn("activity", state)

    def test_technology_profile_and_tag_cursors_rotate(self):
        with tempfile.TemporaryDirectory() as temporary:
            profiles = {
                "web": ("javascript", "typescript"),
                "database": ("postgresql", "redis"),
            }
            calls = []

            def fake_page(lane, tag="python"):
                calls.append((lane, tag))
                return 1, [{
                    "title": f"problem in {tag}",
                    "link": f"https://stackoverflow.com/questions/{len(calls)}/example",
                    "topic_area": "",
                    "technology_tag": tag,
                }]

            with patch("config.OUTPUT_DIR", Path(temporary)), patch.object(
                web, "TROUBLESHOOTING_TECH_TAG_PROFILES", profiles
            ), patch.object(web, "TROUBLESHOOTING_TECH_PROFILES_PER_RUN", 1), patch.object(
                web, "TROUBLESHOOTING_TECH_CANDIDATES_PER_TAG", 1
            ), patch.object(web, "TROUBLESHOOTING_BROAD_LANES", ("votes",)), patch.object(
                web, "_broad_discovery_page", side_effect=fake_page
            ):
                first = web.stackoverflow_technology_candidates(limit=1)
                second = web.stackoverflow_technology_candidates(limit=1)
                third = web.stackoverflow_technology_candidates(limit=1)

            self.assertEqual(
                [item["technology_tag"] for item in first + second + third],
                ["javascript", "postgresql", "typescript"],
            )
            self.assertEqual(
                calls,
                [("votes", "javascript"), ("votes", "postgresql"), ("votes", "typescript")],
            )

    def test_non_python_incidents_pass_eligibility_gate(self):
        samples = [
            ("CORS preflight request fails", "The browser reports 'blocked by CORS policy' for this cross-origin request."),
            ("Node.js ECONNREFUSED when connecting to Redis", "connect ECONNREFUSED 127.0.0.1:6379"),
            ("Kubernetes pod stuck in CrashLoopBackOff", "The container repeatedly exits and Kubernetes reports CrashLoopBackOff."),
            ("Nginx returns 502 Bad Gateway", "Requests through the reverse proxy return 502 Bad Gateway."),
        ]
        for title, body in samples:
            with self.subTest(title=title):
                result = evaluate_troubleshooting_topic(title, body, source_type="StackOverflow")
                self.assertTrue(result["eligible"], result)

    def test_candidate_selector_spreads_across_problem_tags(self):
        candidates = [
            {"title": "A1", "tags": ["Array", "Hash Table"]},
            {"title": "A2", "tags": ["Array", "Sorting"]},
            {"title": "A3", "tags": ["Array", "Two Pointers"]},
            {"title": "G1", "tags": ["Graph", "Depth-First Search"]},
            {"title": "D1", "tags": ["Dynamic Programming", "Memoization"]},
            {"title": "H1", "tags": ["Heap", "Greedy"]},
        ]
        selected = _select_diverse_candidates(candidates, 4)
        selected_tags = {tag for item in selected for tag in item["tags"]}

        self.assertEqual(len(selected), 4)
        self.assertIn("Graph", selected_tags)
        self.assertIn("Dynamic Programming", selected_tags)
        self.assertIn("Heap", selected_tags)


if __name__ == "__main__":
    unittest.main()
