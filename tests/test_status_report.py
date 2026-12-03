import io
import json
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch

import history
import status_report


def write_mdx(path: Path, title: str, *, tag: str = "troubleshooting", source: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = f"## 현상\n\n문제가 발생합니다.\n"
    if source:
        body += f"\n## 출처\n\n- 원문: [원문 링크]({source})\n"
    path.write_text(
        f'---\ntitle: "{title}"\npublishedAt: "2026-12-02"\ntag: "{tag}"\n---\n\n{body}',
        encoding="utf-8",
    )


class ContentStatusReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.output = root / "output_files"
        self.project = root / "pipeline"
        self.project.mkdir()
        self.target_a = root / "blog-a"
        self.target_b = root / "blog-b"
        self.state = root / "state"
        self.patches = [
            patch.object(status_report, "OUTPUT_DIR", self.output),
            patch.object(status_report, "PROJECT_ROOT", self.project),
            patch.object(status_report, "LOG_DIR", self.project / "logs"),
            patch.object(status_report, "PUBLISH_TARGETS", [
                {
                    "name": "blog-a",
                    "repo_path": self.target_a,
                    "posts_dir": Path("content"),
                    "en_posts_dir": Path("content/en"),
                    "category_subdirs": True,
                    "branch": "main",
                },
                {
                    "name": "blog-b",
                    "repo_path": self.target_b,
                    "posts_dir": Path("content"),
                    "en_posts_dir": Path("content/en"),
                    "category_subdirs": True,
                    "branch": "main",
                },
            ]),
            patch.object(history, "HISTORY_PATH", self.state / "history.json"),
            patch.object(history, "ATTEMPT_HISTORY_PATH", self.state / "attempt_history.json"),
            patch.object(history, "LEGACY_HISTORY_PATH", self.output / "history.json"),
            patch.object(history, "LEGACY_ATTEMPT_HISTORY_PATH", self.output / "attempt_history.json"),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_local_review_failure_and_missing_translation_are_reported(self):
        slug = "missing-en"
        ko = self.output / "troubleshooting" / f"{slug}.mdx"
        write_mdx(ko, "[트러블슈팅] 번역 없는 글")
        meta = {
            "content_type": "troubleshooting",
            "title": "[트러블슈팅] 번역 없는 글",
            "review_passed": True,
            "chosen_link": "https://stackoverflow.com/questions/123",
            "english_translation": {"status": "failed"},
        }
        ko.with_name(f"{slug}.meta.json").write_text(json.dumps(meta), encoding="utf-8")

        slug2 = "review-failed"
        ko2 = self.output / "troubleshooting" / f"{slug2}.mdx"
        write_mdx(ko2, "[트러블슈팅] 검수 실패 글")
        meta2 = {
            "content_type": "troubleshooting",
            "title": "[트러블슈팅] 검수 실패 글",
            "review_passed": False,
            "chosen_link": "https://stackoverflow.com/questions/456",
        }
        ko2.with_name(f"{slug2}.meta.json").write_text(json.dumps(meta2), encoding="utf-8")

        report = status_report.build_status_report()
        rows = {item["slug"]: item for item in report["local_posts"]}
        self.assertEqual(rows[slug]["status"], "english_missing")
        self.assertEqual(rows[slug2]["status"], "review_failed")
        self.assertEqual(report["summary"]["local_english_missing"], 1)
        self.assertEqual(report["summary"]["local_review_failed"], 1)

    def test_same_post_mirrored_to_two_targets_is_not_a_duplicate(self):
        source = "https://stackoverflow.com/questions/987654/example"
        write_mdx(
            self.target_a / "content" / "troubleshooting" / "same-topic.mdx",
            "[트러블슈팅] 같은 소재",
            source=source,
        )
        write_mdx(
            self.target_b / "content" / "troubleshooting" / "same-topic.mdx",
            "[트러블슈팅] 같은 소재",
            source=source,
        )
        report = status_report.build_status_report()
        self.assertEqual(report["summary"]["published_duplicates"], 0)
        self.assertEqual(report["summary"]["expected_cross_target_mirrors"], 1)

    def test_duplicate_source_within_one_target_is_reported(self):
        source = "https://stackoverflow.com/questions/987654/example"
        write_mdx(
            self.target_a / "content" / "troubleshooting" / "same-topic.mdx",
            "[트러블슈팅] 같은 소재",
            source=source,
        )
        write_mdx(
            self.target_a / "content" / "troubleshooting" / "same-topic-copy.mdx",
            "[트러블슈팅] 같은 소재 복사본",
            source=source,
        )
        report = status_report.build_status_report()
        self.assertEqual(report["summary"]["published_duplicates"], 1)
        self.assertEqual(report["published_duplicates"][0]["target"], "blog-a")

    def test_draft_without_publication_target_is_reported(self):
        slug = "draft-only"
        ko = self.output / "troubleshooting" / f"{slug}.mdx"
        write_mdx(ko, "[트러블슈팅] 로컬 초안")
        meta = {
            "content_type": "troubleshooting",
            "title": "[트러블슈팅] 로컬 초안",
            "review_passed": True,
            "chosen_link": "https://stackoverflow.com/questions/888",
            "english_translation": {"status": "ready"},
        }
        ko.with_name(f"{slug}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        en = self.output / "troubleshooting" / "en" / f"{slug}.mdx"
        write_mdx(en, "[Troubleshooting] Local draft", tag="troubleshooting")

        report = status_report.build_status_report()
        row = next(item for item in report["local_posts"] if item["slug"] == slug)
        self.assertEqual(row["status"], "not_published")
        self.assertIn(row, report["unpublished_posts"])

    def test_remote_origin_post_is_in_inventory_even_when_worktree_is_stale(self):
        self.target_a.mkdir(parents=True, exist_ok=True)
        target = {
            "name": "blog-a",
            "repo_path": self.target_a,
            "posts_dir": Path("content"),
            "en_posts_dir": Path("content/en"),
            "category_subdirs": True,
            "branch": "main",
        }
        relative = "content/troubleshooting/remote-only.mdx"
        content = (
            '---\ntitle: "원격에서만 확인되는 게시글"\n'
            'tag: "troubleshooting"\n---\n\n'
            '## 현상\n\n원격 브랜치에 있는 글입니다.\n'
        )
        git = {
            "available": True,
            "head_paths": set(),
            "origin_paths": {relative},
            "origin_tree_available": True,
            "origin_ref": "origin/main",
            "dirty_paths": set(),
        }
        with patch.object(status_report, "_read_git_file", return_value=(content, None)):
            records, errors = status_report._scan_target_posts(
                target, ["troubleshooting"], git
            )

        self.assertEqual(errors, [])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["relative_path"], relative)
        self.assertEqual(records[0]["file_state"]["state"], "origin_ref")
        self.assertFalse(Path(records[0]["path"]).exists())

    def test_similar_titles_with_different_source_urls_are_flagged(self):
        write_mdx(
            self.target_a / "content" / "troubleshooting" / "first.mdx",
            "[트러블슈팅] Pandas SettingWithCopyWarning slice assignment issue",
            source="https://stackoverflow.com/questions/101/example",
        )
        write_mdx(
            self.target_a / "content" / "troubleshooting" / "second.mdx",
            "[트러블슈팅] Python SettingWithCopyWarning slice assignment issue",
            source="https://stackoverflow.com/questions/202/example",
        )

        report = status_report.build_status_report()
        self.assertEqual(report["summary"]["published_duplicates"], 0)
        self.assertEqual(report["summary"]["possible_duplicate_posts"], 1)
        self.assertEqual(
            report["possible_duplicate_posts"][0]["scope"], "publish_target"
        )

    def test_title_only_attempt_is_matched_to_local_candidate_metadata(self):
        slug = "title-only"
        ko = self.output / "paper-review" / f"{slug}.mdx"
        write_mdx(ko, "[논문리뷰] Generated article title", tag="paper-review")
        meta = {
            "content_type": "paper-review",
            "title": "[논문리뷰] Generated article title",
            "chosen_candidate": "A paper about robust retrieval evaluation",
            "chosen_link": None,
            "review_passed": False,
        }
        ko.with_name(f"{slug}.meta.json").write_text(
            json.dumps(meta), encoding="utf-8"
        )
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "attempt_history.json").write_text(
            json.dumps({
                "paper-review": [{
                    "title": "A paper about robust retrieval evaluation",
                    "link": None,
                    "status": "review_failed",
                }]
            }),
            encoding="utf-8",
        )

        report = status_report.build_status_report()
        self.assertEqual(report["summary"]["attempts_without_draft"], 0)

    def test_console_output_is_summary_only_and_details_are_written_to_output_reports(self):
        slug = "do-not-print-title"
        ko = self.output / "troubleshooting" / f"{slug}.mdx"
        write_mdx(ko, "[트러블슈팅] 이 제목은 콘솔에 출력되면 안 됩니다")
        meta = {
            "content_type": "troubleshooting",
            "title": "[트러블슈팅] 이 제목은 콘솔에 출력되면 안 됩니다",
            "review_passed": False,
            "chosen_link": "https://stackoverflow.com/questions/333/example",
        }
        ko.with_name(f"{slug}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        report = status_report.build_status_report()

        output = io.StringIO()
        with redirect_stdout(output):
            status_report.print_status_report(report)

        console = output.getvalue()
        self.assertIn("검수 미통과 1편", console)
        self.assertNotIn("이 제목은 콘솔에 출력되면 안 됩니다", console)

        paths = status_report.write_status_files(report)
        self.assertTrue(paths["markdown"].is_file())
        self.assertTrue(paths["json"].is_file())
        self.assertTrue(paths["latest_markdown"].is_file())
        self.assertTrue(paths["latest_json"].is_file())
        detail = paths["markdown"].read_text(encoding="utf-8")
        self.assertIn("이 제목은 콘솔에 출력되면 안 됩니다", detail)
        self.assertIn("미발행 또는 반영 미확인 게시글", detail)

    def test_report_counts_failed_attempts_as_retryable(self):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "attempt_history.json").write_text(
            json.dumps({
                "troubleshooting": [{
                    "title": "Retryable topic",
                    "link": "https://stackoverflow.com/questions/999/retry",
                    "status": "review_failed",
                    "attempt_count": 1,
                }]
            }),
            encoding="utf-8",
        )
        report = status_report.build_status_report()
        self.assertEqual(report["summary"]["retryable_attempts"], 1)
        self.assertEqual(report["retryable_attempts"][0]["title"], "Retryable topic")


    def test_remote_publication_counts_local_topic_groups_and_remote_duplicates(self):
        source = "https://stackoverflow.com/questions/555/example"

        # blog-a has two Korean files for the same source and one English file.
        write_mdx(
            self.target_a / "content" / "troubleshooting" / "same-a.mdx",
            "[트러블슈팅] 같은 원문 A",
            source=source,
        )
        write_mdx(
            self.target_a / "content" / "troubleshooting" / "same-b.mdx",
            "[트러블슈팅] 같은 원문 B",
            source=source,
        )
        write_mdx(
            self.target_a / "content" / "en" / "troubleshooting" / "same-a.mdx",
            "[Troubleshooting] Same source",
            tag="troubleshooting",
            source=source,
        )
        # blog-b mirrors the Korean article. A cross-target mirror is not itself
        # reported as a duplicate; only the repeated source inside blog-a is.
        write_mdx(
            self.target_b / "content" / "troubleshooting" / "same-a.mdx",
            "[트러블슈팅] 같은 원문 A",
            source=source,
        )

        failed_path = self.output / "troubleshooting" / "review-failed-local.mdx"
        write_mdx(failed_path, "[트러블슈팅] 로컬 검수 실패 초안")
        failed_path.with_name("review-failed-local.meta.json").write_text(
            json.dumps({
                "content_type": "troubleshooting",
                "title": "[트러블슈팅] 로컬 검수 실패 초안",
                "chosen_link": "https://stackoverflow.com/questions/999/review-failed",
                "review_passed": False,
            }),
            encoding="utf-8",
        )

        remote_paths = {
            str(self.target_a): {
                "content/troubleshooting/same-a.mdx",
                "content/troubleshooting/same-b.mdx",
                "content/en/troubleshooting/same-a.mdx",
            },
            str(self.target_b): {
                "content/troubleshooting/same-a.mdx",
            },
        }

        def fake_git_snapshot(repo, branch, rel_roots):
            origin_paths = remote_paths[str(Path(repo))]
            return {
                "available": True,
                "head": "head-sha",
                "origin_ref": f"origin/{branch}",
                "origin_ref_sha": "origin-sha",
                "head_paths": set(),
                "origin_paths": set(origin_paths),
                "origin_tree_available": True,
                "dirty_paths": set(),
            }

        def fake_read_git_file(repo, revision_path):
            relative = revision_path.split(":", 1)[1]
            return (Path(repo) / relative).read_text(encoding="utf-8"), None

        with patch.object(status_report, "_git_snapshot", side_effect=fake_git_snapshot), patch.object(
            status_report, "_read_git_file", side_effect=fake_read_git_file
        ):
            report = status_report.build_status_report()

        by_target = {item["name"]: item for item in report["remote_target_summaries"]}
        self.assertEqual(by_target["blog-a"]["korean_posts"], 2)
        self.assertEqual(by_target["blog-a"]["english_files"], 1)
        self.assertEqual(by_target["blog-a"]["total_files"], 3)
        self.assertEqual(by_target["blog-a"]["by_topic"]["troubleshooting"]["ko"], 2)
        self.assertEqual(by_target["blog-b"]["korean_posts"], 1)
        self.assertEqual(report["summary"]["remote_korean_posts"], 3)
        self.assertEqual(report["summary"]["remote_english_files"], 1)
        self.assertEqual(report["summary"]["remote_post_files"], 4)

        self.assertEqual(len(report["remote_exact_duplicates"]), 1)
        self.assertEqual(report["remote_exact_duplicates"][0]["group"], [
            "blog-a", "troubleshooting", "ko"
        ])
        self.assertEqual(report["remote_cross_target_possible_duplicates"], [])

        troubleshooting = next(
            item for item in report["local_topic_summaries"]
            if item["topic"] == "troubleshooting"
        )
        self.assertEqual(troubleshooting["total"], 1)
        self.assertEqual(troubleshooting["review_failed"], 1)
        self.assertEqual(troubleshooting["unpublished"], 1)

        markdown = status_report._status_markdown(report)
        self.assertIn("원격 저장소별 실제 발행 수", markdown)
        self.assertIn("blog-a", markdown)
        self.assertIn("로컬 초안의 주제별 상태", markdown)
        self.assertIn("미발행 또는 반영 미확인 게시글 (상태별/주제별)", markdown)
        self.assertIn("원격 동일 원문 중복(저장소 내부)", markdown)

if __name__ == "__main__":
    unittest.main()
