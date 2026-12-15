import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import backlog
from publish import git_publish


class BacklogParsingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_article_data_separates_sources_and_approved_images(self):
        path = self.root / "post.mdx"
        path.write_text(
            '---\n'
            'title: "[트러블슈팅] sample issue"\n'
            'publishedAt: "2026-12-01"\n'
            'summary: "A concise summary."\n'
            'tag: "Troubleshooting"\n'
            '---\n\n'
            '## 현상\n\nObserved behavior.\n\n'
            '![screen](/blogs/sample.png)\n\n'
            '```markdown\n'
            '![literal example](https://example.com/image.png)\n'
            '```\n\n'
            '## 원인\n\nThe cause is documented.\n\n'
            '## 출처\n\n- StackOverflow: [Question](https://stackoverflow.com/questions/123)\n',
            encoding="utf-8",
        )
        meta = {"title": "[트러블슈팅] sample issue"}
        spec = SimpleNamespace(
            section_names=["현상", "원인", "해결 방법"],
            flexible_sections=False,
        )
        article = backlog._article_data(path, meta, spec)
        self.assertIsNotNone(article)
        data, raw, images, source_footer = article
        self.assertIn("Observed behavior.", raw)
        self.assertNotIn("![screen]", raw)
        self.assertIn('![literal example](https://example.com/image.png)', raw)
        self.assertEqual(data["title"], "[트러블슈팅] sample issue")
        self.assertIn("StackOverflow", source_footer)
        self.assertIn("현상", images)
        self.assertEqual(len(images["현상"]), 1)

    def test_scan_translation_backlog_only_selects_reviewed_missing_or_failed_english(self):
        output = self.root / "output_files"
        topic_dir = output / "troubleshooting"
        topic_dir.mkdir(parents=True)
        spec = SimpleNamespace(key="troubleshooting")

        missing = topic_dir / "missing.mdx"
        missing.write_text("---\ntitle: x\nsummary: y\n---\n\n## body\ntext\n", encoding="utf-8")
        missing.with_suffix(".meta.json").write_text(json.dumps({
            "content_type": "troubleshooting",
            "title": "Missing English",
            "review_passed": True,
            "english_translation": {"status": "failed"},
        }), encoding="utf-8")

        ready = topic_dir / "ready.mdx"
        ready.write_text("---\ntitle: x\nsummary: y\n---\n\n## body\ntext\n", encoding="utf-8")
        ready.with_suffix(".meta.json").write_text(json.dumps({
            "content_type": "troubleshooting",
            "title": "Already translated",
            "review_passed": True,
            "english_translation": {
                "status": "ready",
                "source_mtime_ns": ready.stat().st_mtime_ns,
            },
        }), encoding="utf-8")
        (topic_dir / "en").mkdir()
        (topic_dir / "en" / "ready.mdx").write_text("English", encoding="utf-8")

        failed_review = topic_dir / "failed-review.mdx"
        failed_review.write_text("---\ntitle: x\nsummary: y\n---\n\n## body\ntext\n", encoding="utf-8")
        failed_review.with_suffix(".meta.json").write_text(json.dumps({
            "content_type": "troubleshooting",
            "title": "Review failed",
            "review_passed": False,
            "english_translation": {"status": "not_attempted_review_failed"},
        }), encoding="utf-8")

        with patch.object(backlog, "OUTPUT_DIR", output), \
             patch.object(backlog, "TOPICS", {"troubleshooting": SimpleNamespace(SPEC=spec)}), \
             patch.object(backlog, "PUBLISH_TARGETS", [{"en_posts_dir": Path("content/en")}]):
            rows = backlog.scan_backlog(mode="translate")

        self.assertEqual([row["path"].name for row in rows], ["missing.mdx"])

    def test_publish_backlog_only_selects_reviewed_drafts_with_current_english(self):
        output = self.root / "output_files"
        topic_dir = output / "troubleshooting"
        english_dir = topic_dir / "en"
        english_dir.mkdir(parents=True)
        spec = SimpleNamespace(key="troubleshooting")

        ready = topic_dir / "ready.mdx"
        ready.write_text(
            "---\ntitle: Ready\nsummary: Summary\n---\n\n## Symptoms\n\nKorean content.\n",
            encoding="utf-8",
        )
        (english_dir / "ready.mdx").write_text(
            "---\ntitle: Ready\nsummary: Summary\n---\n\n## Symptoms\n\nEnglish content.\n",
            encoding="utf-8",
        )
        ready.with_suffix(".meta.json").write_text(json.dumps({
            "content_type": "troubleshooting",
            "title": "Ready",
            "review_passed": True,
            "english_translation": {
                "status": "ready",
                "source_mtime_ns": ready.stat().st_mtime_ns,
            },
        }), encoding="utf-8")

        failed_review = topic_dir / "failed-review.mdx"
        failed_review.write_text(
            "---\ntitle: Failed\nsummary: Summary\n---\n\n## Symptoms\n\nKorean content.\n",
            encoding="utf-8",
        )
        failed_review.with_suffix(".meta.json").write_text(json.dumps({
            "content_type": "troubleshooting",
            "title": "Failed review",
            "review_passed": False,
            "english_translation": {"status": "ready"},
        }), encoding="utf-8")
        (english_dir / "failed-review.mdx").write_text("English", encoding="utf-8")

        stale = topic_dir / "stale.mdx"
        stale.write_text(
            "---\ntitle: Stale\nsummary: Summary\n---\n\n## Symptoms\n\nChanged Korean content.\n",
            encoding="utf-8",
        )
        (english_dir / "stale.mdx").write_text("English", encoding="utf-8")
        stale.with_suffix(".meta.json").write_text(json.dumps({
            "content_type": "troubleshooting",
            "title": "Stale translation",
            "review_passed": True,
            "english_translation": {
                "status": "ready",
                "source_mtime_ns": 1,
            },
        }), encoding="utf-8")

        target = {
            "name": "test-target",
            "repo_path": self.root / "target",
            "branch": "main",
            "posts_dir": Path("content"),
            "en_posts_dir": Path("content/en"),
        }
        with patch.object(backlog, "OUTPUT_DIR", output), \
             patch.object(backlog, "TOPICS", {"troubleshooting": SimpleNamespace(SPEC=spec)}), \
             patch.object(backlog, "PUBLISH_TARGETS", [target]), \
             patch("verify.mdx.validate_mdx_markup", return_value=[]):
            rows = backlog.scan_backlog(mode="publish")

        self.assertEqual([row["path"].name for row in rows], ["ready.mdx"])

    def test_publish_ready_keeps_third_party_rights_gate(self):
        topic_dir = self.root / "troubleshooting"
        topic_dir.mkdir()
        article = topic_dir / "reviewed.mdx"
        article.write_text(
            "---\ntitle: Reviewed\nsummary: Summary\n---\n\n## Symptoms\n\nContent.\n",
            encoding="utf-8",
        )
        meta = {
            "title": "Reviewed",
            "review_passed": True,
            "image_files": [],
        }
        spec = SimpleNamespace(key="troubleshooting")

        with patch.object(backlog, "HOLD_THIRD_PARTY", True), \
             patch.object(
                 backlog,
                 "_refresh_context",
                 return_value={
                     "review_context": "source evidence " * 30,
                     "snapshot_used": True,
                 },
             ), \
             patch("publish.git_publish.publish_note") as publish:
            result = backlog._publish_reviewed_article(article, meta, spec)

        self.assertFalse(result["ok"])
        self.assertTrue(result["held"])
        self.assertIn("저장된 검수 근거만 확인", result["reason"])
        publish.assert_not_called()

    def test_full_maintenance_requires_remote_auto_push(self):
        with patch.object(backlog, "PUBLISH_TARGETS", [{"name": "target"}]), \
             patch.object(backlog, "AUTO_PUSH", False):
            result = backlog.run_backlog_maintenance(mode="all")
        self.assertFalse(result["ok"])
        self.assertIn("AUTO_PUSH=false", result["reason"])

    def test_publish_ready_requires_remote_auto_push(self):
        with patch.object(backlog, "PUBLISH_TARGETS", [{"name": "target"}]), \
             patch.object(backlog, "AUTO_PUSH", False):
            result = backlog.run_backlog_maintenance(mode="publish")
        self.assertFalse(result["ok"])
        self.assertIn("AUTO_PUSH=false", result["reason"])

    def test_translation_only_changes_english_file_and_metadata(self):
        topic_dir = self.root / "troubleshooting"
        topic_dir.mkdir()
        korean = topic_dir / "article.mdx"
        korean_original = (
            '---\n'
            'title: "[트러블슈팅] Example"\n'
            'publishedAt: "2026-12-01"\n'
            'summary: "Summary."\n'
            'tag: "Troubleshooting"\n'
            '---\n\n'
            '## 현상\n\nKorean body.\n'
        )
        korean.write_text(korean_original, encoding="utf-8")
        meta_path = korean.with_suffix(".meta.json")
        meta = {
            "title": "[트러블슈팅] Example",
            "tag": "Troubleshooting",
            "sources": [],
            "image_files": [],
        }
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        spec = SimpleNamespace(
            category_prefix_en="[Troubleshooting]",
            section_names=["현상"],
            section_names_en=("Symptoms",),
            flexible_sections=False,
            tag="Troubleshooting",
        )

        def fake_render(**kwargs):
            en_path = Path(kwargs["out_dir"]) / "en" / "article.mdx"
            en_path.parent.mkdir(parents=True, exist_ok=True)
            en_path.write_text("---\ntitle: English\nsummary: English\n---\n\n## Symptoms\n\nEnglish body.\n", encoding="utf-8")
            return {"en_path": en_path}

        with patch("topics.translate.translate_note", return_value={
                "title": "[Troubleshooting] Example",
                "summary": "English summary.",
                "sections": {"Symptoms": "English body."},
                "section_map": {"현상": "Symptoms"},
            }), \
             patch("output.note.render_note_en", side_effect=fake_render), \
             patch("verify.mdx.validate_mdx_markup", return_value=[]):
            result = backlog._translate_article(korean, meta, spec)

        self.assertTrue(result["ok"])
        self.assertEqual(korean.read_text(encoding="utf-8"), korean_original)
        self.assertTrue((topic_dir / "en" / "article.mdx").is_file())
        saved_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_meta["english_translation"]["status"], "ready")


class PartialPublicationRetryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.article = self.root / "algorithm" / "sample.mdx"
        self.article.parent.mkdir(parents=True)
        self.article.write_text(
            "---\ntitle: Sample\nsummary: Summary\n---\n\n## Solution\nContent.\n",
            encoding="utf-8",
        )
        self.targets = [{"name": "baejoon"}, {"name": "portpolio"}]
        self.meta = {
            "title": "Sample",
            "review_passed": True,
            "image_files": [],
            "publication": {
                "status": "publish_failed",
                "targets": [
                    {
                        "target": "baejoon",
                        "ok": False,
                        "stage": "기존 게시글 충돌 확인",
                        "message": "baejoon: conflicting article",
                    },
                    {
                        "target": "portpolio",
                        "ok": True,
                        "committed": True,
                        "pushed": True,
                        "stage": "Git push",
                        "message": "portpolio: push complete",
                    },
                ],
            },
        }
        self.spec = SimpleNamespace(key="algorithm")

    def tearDown(self):
        self.temp.cleanup()

    def test_reviewed_publish_retries_only_target_not_confirmed_on_remote(self):
        failed_baejoon = {
            "target": "baejoon",
            "ok": False,
            "committed": False,
            "pushed": False,
            "stage": "기존 게시글 충돌 확인",
            "message": "baejoon: existing content differs",
        }
        publish_result = {
            "ok": False,
            "committed": False,
            "pushed": False,
            "targets": [failed_baejoon],
            "message": failed_baejoon["message"],
        }

        def remote_matches(target, article, topic, refresh=False):
            return target["name"] == "portpolio"

        with patch.object(backlog, "HOLD_THIRD_PARTY", False), \
             patch.object(backlog, "PUBLISH_TARGETS", self.targets), \
             patch.object(backlog, "_remote_matches", side_effect=remote_matches), \
             patch("verify.mdx.validate_mdx_markup", return_value=[]), \
             patch("publish.git_publish.publish_note", return_value=publish_result) as publish:
            result = backlog._publish_reviewed_article(self.article, self.meta, self.spec)

        self.assertFalse(result["ok"])
        publish.assert_called_once()
        self.assertEqual(publish.call_args.kwargs["target_names"], ["baejoon"])
        by_name = {item["target"]: item for item in result["publish"]["targets"]}
        self.assertFalse(by_name["baejoon"]["ok"])
        self.assertTrue(by_name["portpolio"]["ok"])
        self.assertIn("이전 실행에서 원격 게시글 일치", by_name["portpolio"]["message"])
        saved = json.loads(self.article.with_suffix(".meta.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["publication"]["status"], "partial_publish")
        self.assertEqual(saved["publication"]["targets"], result["publish"]["targets"])

    def test_previously_successful_target_is_retried_when_remote_no_longer_matches(self):
        from backlog import _publish_unconfirmed_targets

        result = {
            "ok": True,
            "committed": False,
            "pushed": True,
            "targets": [
                {"target": "baejoon", "ok": True, "pushed": True, "message": "baejoon ok"},
                {"target": "portpolio", "ok": True, "pushed": True, "message": "portpolio ok"},
            ],
            "message": "both ok",
        }
        with patch.object(backlog, "PUBLISH_TARGETS", self.targets), \
             patch.object(backlog, "_remote_matches", return_value=False), \
             patch("publish.git_publish.publish_note", return_value=result) as publish:
            combined = _publish_unconfirmed_targets(
                self.article,
                title="Sample",
                content_type="algorithm",
                image_files=[],
                meta=self.meta,
            )

        self.assertEqual(publish.call_args.kwargs["target_names"], ["baejoon", "portpolio"])
        self.assertTrue(combined["ok"])
        self.assertEqual(combined["skipped_confirmed_targets"], [])


class PublisherConflictTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.repo = self.root / "target"
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / "content").mkdir()
        (self.repo / "content" / "en").mkdir()
        self.local = self.root / "local"
        (self.local / "en").mkdir(parents=True)
        self.note = self.local / "post.mdx"
        self.note.write_text("---\ntitle: Korean\nsummary: Summary\n---\n\n## Body\nKorean\n", encoding="utf-8")
        (self.local / "en" / "post.mdx").write_text(
            "---\ntitle: English\nsummary: Summary\n---\n\n## Body\nEnglish\n",
            encoding="utf-8",
        )
        self.target = {
            "name": "test-target",
            "repo_path": self.repo,
            "branch": "main",
            "posts_dir": Path("content"),
            "en_posts_dir": Path("content/en"),
            "category_subdirs": False,
            "images_dir": Path("public/blogs"),
            "image_url_prefix": "/blogs",
        }

    def tearDown(self):
        self.temp.cleanup()

    def _publish(self):
        return git_publish._publish_to_repo(
            target=self.target,
            note_path=self.note,
            title="Example",
            content_type="troubleshooting",
            image_files=[],
            category="troubleshooting",
            overwrite_existing=False,
        )

    def test_different_existing_post_is_not_overwritten(self):
        destination = self.repo / "content" / "post.mdx"
        original = "Existing article; do not replace.\n"
        destination.write_text(original, encoding="utf-8")
        with patch.object(git_publish, "_run_git", return_value=""), \
             patch.object(git_publish, "_sync_branch"):
            result = self._publish()
        self.assertFalse(result["ok"])
        self.assertIn("기존 파일은 덮어쓰지 않았습니다", result["message"])
        self.assertEqual(destination.read_text(encoding="utf-8"), original)
        self.assertFalse((self.repo / "content" / "en" / "post.mdx").exists())

    def test_korean_path_preflight_works_before_english_file_exists(self):
        (self.local / "en" / "post.mdx").unlink()
        destination = self.repo / "content" / "post.mdx"
        destination.write_text("A different existing Korean article.\n", encoding="utf-8")

        with patch.object(git_publish, "_run_git", return_value=""), \
             patch.object(git_publish, "_sync_branch"):
            result = git_publish._publish_to_repo(
                target=self.target,
                note_path=self.note,
                title="Example",
                content_type="troubleshooting",
                image_files=[],
                category="troubleshooting",
                overwrite_existing=False,
                preflight_only=True,
                require_english=False,
            )

        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "기존 게시글 충돌 확인")
        self.assertIn("기존 파일은 덮어쓰지 않았습니다", result["message"])
        self.assertEqual(destination.read_text(encoding="utf-8"), "A different existing Korean article.\n")

    def test_identical_existing_bilingual_post_is_a_noop_success(self):
        ko_dest = self.repo / "content" / "post.mdx"
        en_dest = self.repo / "content" / "en" / "post.mdx"
        ko_dest.write_text(self.note.read_text(encoding="utf-8"), encoding="utf-8")
        en_dest.write_text((self.local / "en" / "post.mdx").read_text(encoding="utf-8"), encoding="utf-8")
        with patch.object(git_publish, "AUTO_PUSH", True), \
             patch.object(git_publish, "_run_git", return_value="") as run_git, \
             patch.object(git_publish, "_sync_branch"):
            result = self._publish()
        self.assertTrue(result["ok"])
        self.assertFalse(result["committed"])
        self.assertTrue(result["pushed"])
        self.assertIn("원격 브랜치 동기화", result["message"])
        self.assertTrue(any(call.args[1:4] == ("push", "origin", "main") for call in run_git.call_args_list))


class BacklogSafetyGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.article = self.root / "opensource" / "rust-servo.mdx"
        self.article.parent.mkdir(parents=True)
        self.article.write_text(
            '---\ntitle: "[오픈소스 분석] Servo"\nsummary: "Summary."\n---\n\n## Overview\n\nDraft.\n',
            encoding="utf-8",
        )
        self.spec = SimpleNamespace(
            key="opensource",
            section_names=("Overview",),
            flexible_sections=False,
        )
        self.meta = {"title": "[오픈소스 분석] Servo", "image_files": []}
        self.article_data = (
            {"title": self.meta["title"], "summary": "Summary.", "sections": {"Overview": "Draft."}},
            "Title: Servo\nSummary: Summary.\n\n## Overview\n\nDraft.",
            {},
            "",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_known_destination_conflict_holds_before_source_fetch_or_llm(self):
        held = {
            "ok": False,
            "held": True,
            "reason": "destination already contains a different article",
        }
        with patch("backlog._parse_frontmatter", return_value=("front", "body", "summary")), \
             patch("backlog._article_data", return_value=self.article_data), \
             patch("backlog._preflight_backlog_publication", return_value=held), \
             patch("backlog._refresh_context") as refresh, \
             patch("crew_builder.build_writer_agent") as writer:
            result = backlog._review_and_publish(self.article, dict(self.meta), self.spec)

        self.assertTrue(result["held"])
        self.assertIn("different article", result["reason"])
        refresh.assert_not_called()
        writer.assert_not_called()

    def test_missing_source_evidence_is_classified_as_held(self):
        with patch("backlog._parse_frontmatter", return_value=("front", "body", "summary")), \
             patch("backlog._article_data", return_value=self.article_data), \
             patch("backlog._preflight_backlog_publication", return_value=None), \
             patch("backlog._refresh_context", return_value={
                 "reason": "카테고리별 원문 컨텍스트가 비어 있습니다.",
             }), \
             patch("crew_builder.build_writer_agent") as writer:
            result = backlog._review_and_publish(self.article, dict(self.meta), self.spec)

        self.assertFalse(result["ok"])
        self.assertTrue(result["held"])
        self.assertIn("원문 컨텍스트", result["reason"])
        writer.assert_not_called()

    def test_preflight_note_reports_known_path_conflict_without_writing(self):
        conflict = {
            "target": "baejoon",
            "ok": False,
            "stage": "기존 게시글 충돌 확인",
            "message": "baejoon: 같은 경로에 다른 내용의 한국어 게시글이 이미 있습니다.",
        }
        target = {"name": "baejoon"}
        with patch.object(git_publish, "PUBLISH_TARGETS", [target]), \
             patch.object(git_publish, "_publish_to_repo", return_value=conflict) as check:
            result = git_publish.preflight_note(
                self.article,
                title="Servo",
                content_type="opensource",
                image_files=[],
                require_english=False,
            )

        self.assertFalse(result["ok"])
        self.assertEqual(result["conflicts"], [conflict])
        self.assertTrue(check.call_args.kwargs["preflight_only"])
        self.assertFalse(check.call_args.kwargs["require_english"])
        self.assertFalse(check.call_args.kwargs["overwrite_existing"])




    def test_retry_attempted_scans_only_previous_failed_or_held_drafts(self):
        output = self.root / "output_files"
        topic_dir = output / "troubleshooting"
        topic_dir.mkdir(parents=True)
        spec = SimpleNamespace(key="troubleshooting")
        now = "2026-12-14T19:40:14+09:00"

        for name, state in (
            ("failed", {"attempt_count": 1, "last_outcome": "failed", "last_attempt_at": now}),
            ("held", {"attempt_count": 2, "last_outcome": "held", "last_attempt_at": now}),
            ("success", {"attempt_count": 1, "last_outcome": "success", "last_attempt_at": now}),
            ("untouched", {}),
        ):
            article = topic_dir / f"{name}.mdx"
            article.write_text(
                "---\ntitle: Example\nsummary: Summary\n---\n\n## Symptoms\n\nContent.\n",
                encoding="utf-8",
            )
            article.with_suffix(".meta.json").write_text(json.dumps({
                "content_type": "troubleshooting",
                "title": name,
                "review_passed": True,
                "backlog_maintenance": state,
            }), encoding="utf-8")

        with patch.object(backlog, "OUTPUT_DIR", output), \
             patch.object(backlog, "TOPICS", {"troubleshooting": SimpleNamespace(SPEC=spec)}), \
             patch.object(backlog, "_already_published_everywhere", return_value=False):
            rows = backlog.scan_backlog(mode="all", retry_attempted=True)

        self.assertEqual(
            {row["path"].stem for row in rows},
            {"failed", "held"},
        )


if __name__ == "__main__":
    unittest.main()
