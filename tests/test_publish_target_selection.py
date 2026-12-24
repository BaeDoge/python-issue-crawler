import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("OMNIROUTE_API_KEY", "unit-test-only")

from config import select_publish_targets  # noqa: E402

from publish import git_publish


class PublishTargetSelectionTests(unittest.TestCase):
    def setUp(self):
        self.targets = [{"name": "blog-a"}, {"name": "portfolio"}]

    def _fake_publish(self, *, target, **kwargs):
        return {
            "target": target["name"],
            "ok": True,
            "committed": True,
            "pushed": True,
            "message": "published",
        }

    def test_default_target_selection_keeps_only_baejoon(self):
        with patch.dict(os.environ, {"PUBLISH_TARGET_NAMES": "baejoon"}):
            selected = select_publish_targets(
                [{"name": "baejoon"}, {"name": "portpolio"}]
            )

        self.assertEqual([item["name"] for item in selected], ["baejoon"])

    def test_wildcard_restores_all_explicitly_configured_targets(self):
        selected = select_publish_targets(
            [{"name": "baejoon"}, {"name": "portpolio"}],
            selection="*",
        )

        self.assertEqual([item["name"] for item in selected], ["baejoon", "portpolio"])

    def test_unknown_publish_target_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "PUBLISH_TARGET_NAMES"):
            select_publish_targets([{"name": "baejoon"}], selection="portpolio")

    def test_only_selected_target_is_published(self):
        with patch.object(git_publish, "PUBLISH_TARGETS", self.targets), \
             patch.object(git_publish, "_publish_to_repo", side_effect=self._fake_publish) as publish:
            result = git_publish.publish_note(
                Path("post.mdx"),
                title="Example",
                content_type="algorithm",
                target_names=["portfolio"],
            )
        self.assertTrue(result["ok"])
        self.assertEqual([item["target"] for item in result["targets"]], ["portfolio"])
        self.assertEqual(
            [call.kwargs["target"]["name"] for call in publish.call_args_list],
            ["portfolio"],
        )

    def test_omitting_target_names_preserves_publish_to_all(self):
        with patch.object(git_publish, "PUBLISH_TARGETS", self.targets), \
             patch.object(git_publish, "_publish_to_repo", side_effect=self._fake_publish) as publish:
            result = git_publish.publish_note(
                Path("post.mdx"),
                title="Example",
                content_type="algorithm",
            )
        self.assertTrue(result["ok"])
        self.assertEqual(
            [call.kwargs["target"]["name"] for call in publish.call_args_list],
            ["blog-a", "portfolio"],
        )

    def test_backlog_preflight_aborts_all_targets_before_any_publish_on_conflict(self):
        calls = []
        targets = [{"name": "baejoon"}, {"name": "portpolio"}]

        def fake_publish(*, target, preflight_only=False, **kwargs):
            calls.append((target["name"], preflight_only))
            ok = target["name"] != "baejoon"
            return {
                "target": target["name"],
                "ok": ok,
                "committed": False,
                "pushed": False,
                "stage": "발행 경로 사전 검사",
                "message": (
                    f"{target['name']}: conflict" if not ok
                    else f"{target['name']}: preflight passed"
                ),
            }

        with patch.object(git_publish, "PUBLISH_TARGETS", targets):
            with patch.object(git_publish, "_publish_to_repo", side_effect=fake_publish):
                result = git_publish.publish_note(
                    Path("post.mdx"),
                    title="Example",
                    content_type="algorithm",
                    overwrite_existing=False,
                )

        self.assertFalse(result["ok"])
        self.assertTrue(result["preflight_aborted"])
        self.assertEqual(calls, [("baejoon", True), ("portpolio", True)])
        self.assertTrue(all(not item["ok"] for item in result["targets"]))
        self.assertIn("전체 발행을 취소", result["message"])

    def test_backlog_preflight_publishes_only_after_all_targets_pass(self):
        calls = []
        targets = [{"name": "baejoon"}, {"name": "portpolio"}]

        def fake_publish(*, target, preflight_only=False, **kwargs):
            calls.append((target["name"], preflight_only))
            return {
                "target": target["name"],
                "ok": True,
                "committed": not preflight_only,
                "pushed": not preflight_only,
                "stage": "발행 경로 사전 검사" if preflight_only else "Git push",
                "message": f"{target['name']}: {'preflight passed' if preflight_only else 'published'}",
            }

        with patch.object(git_publish, "PUBLISH_TARGETS", targets):
            with patch.object(git_publish, "_publish_to_repo", side_effect=fake_publish):
                result = git_publish.publish_note(
                    Path("post.mdx"),
                    title="Example",
                    content_type="algorithm",
                    overwrite_existing=False,
                )

        self.assertTrue(result["ok"])
        self.assertEqual(
            calls,
            [
                ("baejoon", True),
                ("portpolio", True),
                ("baejoon", False),
                ("portpolio", False),
            ],
        )

    def test_unknown_target_fails_without_publishing_any_repository(self):
        with patch.object(git_publish, "PUBLISH_TARGETS", self.targets), \
             patch.object(git_publish, "_publish_to_repo") as publish:
            result = git_publish.publish_note(
                Path("post.mdx"),
                title="Example",
                content_type="algorithm",
                target_names=["missing"],
            )
        self.assertFalse(result["ok"])
        self.assertIn("알 수 없는 발행 대상", result["message"])
        publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
