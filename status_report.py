"""Read-only audit of local drafts, configured publish targets, and source ledgers.

The audit intentionally does not fetch remotes or alter target repositories. Git
publication checks use the local HEAD and the cached origin/<branch> ref, when
available, so the report can distinguish workspace files, committed files, and
files present in the last-fetched remote-tracking snapshot.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import history
from config import AUTO_PUSH, LOG_DIR, OUTPUT_DIR, PROJECT_ROOT, PUBLISH_TARGETS


_CATEGORY_DIR = {
    "algorithm": "algorithm",
    "troubleshooting": "troubleshooting",
    "paper-review": "paper",
    "paper": "paper",
    "opensource": "opensource",
}
_TOPIC_LABELS = {
    "troubleshooting": "코드 트러블슈팅",
    "algorithm": "알고리즘",
    "paper-review": "논문 리뷰",
    "paper": "논문 리뷰",
    "opensource": "GitHub 오픈소스 분석",
}
_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
_TITLE_PREFIX_RE = re.compile(r"^\s*\[[^\]]+\]\s*")
_SOURCE_HEADINGS = re.compile(
    r"(?im)^##\s+(?:출처|sources|references|참고문헌|참고자료)\s*$"
)


def _norm_tag(value: str) -> str:
    return re.sub(r"[\s_-]+", "", str(value or "").casefold())


def _norm_title(value: str) -> str:
    value = _TITLE_PREFIX_RE.sub("", str(value or ""))
    return re.sub(r"[^0-9a-z가-힣]+", "", value.casefold())


def _primary_source_url(urls: list[str]) -> str:
    """Select a source identifier likely to identify the problem/paper itself."""
    for url in urls:
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        host = (parts.hostname or "").casefold().removeprefix("www.")
        path = (parts.path or "").casefold()
        if (
            (host == "stackoverflow.com" and re.search(r"/questions/\d+", path))
            or (
                host == "github.com"
                and re.search(r"/(issues|pull)/\d+", path)
            )
            or (host == "leetcode.com" and path.startswith("/problems/"))
            or (host == "arxiv.org" and path.startswith("/abs/"))
            or host in {"doi.org", "dx.doi.org"}
            or (host == "openalex.org" and path.startswith("/w"))
        ):
            return history._canonical_link(url)
    return ""


def _source_urls(content: str) -> list[str]:
    match = _SOURCE_HEADINGS.search(content or "")
    source_text = content[match.end():] if match else content or ""
    return [url.rstrip(".,;") for url in _MARKDOWN_LINK_RE.findall(source_text)]


def _identity(topic: str, title: str, urls: list[str], explicit_url: str = "") -> str:
    source = history._canonical_link(explicit_url) or _primary_source_url(urls)
    if not source and urls:
        # Source lists are emitted in evidence order; the first item is the
        # original candidate for sources without a recognizable platform URL.
        source = history._canonical_link(urls[0])
    if source:
        return f"{topic}|source:{source}"
    title_key = _norm_title(title)
    return f"{topic}|title:{title_key}" if title_key else f"{topic}|slug"


def _read_text(path: Path) -> tuple[str, str | None]:
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeError) as exc:
        return "", f"{type(exc).__name__}: {exc}"


def _load_json(path: Path) -> tuple[dict, str | None]:
    if not path.exists():
        return {}, None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, f"{type(exc).__name__}: {exc}"
    if not isinstance(value, dict):
        return {}, "최상위 JSON 값이 객체가 아닙니다."
    return value, None


def _local_articles() -> tuple[list[dict], list[dict]]:
    articles: list[dict] = []
    errors: list[dict] = []
    if not OUTPUT_DIR.exists():
        return articles, errors

    for topic_dir in sorted(
        path for path in OUTPUT_DIR.iterdir()
        if path.is_dir() and path.name not in {"reports", "_quarantine"}
        and not path.name.startswith(".")
    ):
        topic = topic_dir.name
        for mdx_path in sorted(topic_dir.glob("*.mdx")):
            if mdx_path.parent.name == "en":
                continue
            content, read_error = _read_text(mdx_path)
            if read_error:
                errors.append({"path": str(mdx_path), "error": read_error})
                continue

            meta_path = mdx_path.with_name(mdx_path.stem + ".meta.json")
            meta, meta_error = _load_json(meta_path)
            if meta_error:
                errors.append({"path": str(meta_path), "error": meta_error})
            title = str(meta.get("title") or history._frontmatter_value(content, "title") or mdx_path.stem)
            candidate_title = str(meta.get("chosen_candidate") or title)
            sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
            source_urls = [
                str(item.get("url"))
                for item in sources
                if isinstance(item, dict) and item.get("url")
            ]
            source_urls.extend(_source_urls(content))
            source_urls = list(dict.fromkeys(source_urls))
            chosen_link = str(meta.get("chosen_link") or "")
            if not chosen_link and isinstance(meta.get("evidence_bundle"), dict):
                chosen_link = str(meta["evidence_bundle"].get("primary_source_url") or "")

            en_path = topic_dir / "en" / mdx_path.name
            translation = meta.get("english_translation") if isinstance(meta.get("english_translation"), dict) else {}
            publication = meta.get("publication") if isinstance(meta.get("publication"), dict) else {}
            articles.append({
                "topic": topic,
                "title": title,
                "candidate_title": candidate_title,
                "slug": mdx_path.stem,
                "path": str(mdx_path),
                "meta_path": str(meta_path) if meta_path.exists() else "",
                "meta": meta,
                "review_passed": meta.get("review_passed"),
                "translation_status": translation.get("status", ""),
                "translation": translation,
                "english_path": str(en_path),
                "english_exists": en_path.is_file(),
                "publication": publication,
                "source_urls": source_urls,
                "primary_source_url": chosen_link or _primary_source_url(source_urls),
                "topic_context": history._topic_context_from_mdx(content),
                "identity": _identity(topic, title, source_urls, chosen_link),
                "published_at": history._frontmatter_value(content, "publishedAt"),
            })
    return articles, errors


def _target_roots(target: dict, topic: str) -> tuple[Path, Path | None, Path, Path | None]:
    repo = Path(target["repo_path"]).expanduser()
    category = _CATEGORY_DIR.get(topic, topic)
    ko_rel = Path(target["posts_dir"])
    if target.get("category_subdirs"):
        ko_rel /= category
    en_rel = None
    if target.get("en_posts_dir"):
        en_rel = Path(target["en_posts_dir"])
        if target.get("category_subdirs"):
            en_rel /= category
    return repo / ko_rel, (repo / en_rel if en_rel else None), ko_rel, en_rel


def _run_git(repo: Path, *args: str) -> tuple[str, bool]:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return "", False
    return (result.stdout or "").strip(), result.returncode == 0


def _refresh_target_branch(repo: Path, branch: str) -> dict:
    """Fetch origin/<branch> and report whether its commit changed."""
    if not (repo / ".git").exists():
        return {"attempted": True, "ok": False, "error": f"{repo} is not a Git repository"}

    origin_ref = f"refs/remotes/origin/{branch}"
    previous_sha, previous_ok = _run_git(repo, "rev-parse", "--verify", "--quiet", origin_ref)
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "fetch", "--quiet", "origin", branch],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"attempted": True, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "git fetch failed").strip()
        return {"attempted": True, "ok": False, "error": detail}

    current_sha, current_ok = _run_git(repo, "rev-parse", "--verify", "--quiet", origin_ref)
    if not current_ok:
        return {
            "attempted": True,
            "ok": False,
            "error": f"fetch 후 {origin_ref} 참조를 확인할 수 없습니다.",
            "previous_sha": previous_sha if previous_ok else "",
            "current_sha": "",
        }
    return {
        "attempted": True,
        "ok": True,
        "error": "",
        "previous_sha": previous_sha if previous_ok else "",
        "current_sha": current_sha,
        "changed": (not previous_ok) or previous_sha != current_sha,
    }


def _git_snapshot(repo: Path, branch: str, rel_roots: list[Path]) -> dict:
    empty = {
        "available": False,
        "head": "",
        "origin_ref": f"origin/{branch}",
        "origin_ref_sha": "",
        "head_paths": set(),
        "origin_paths": set(),
        "dirty_paths": set(),
    }
    if not (repo / ".git").exists():
        return empty

    head, head_ok = _run_git(repo, "rev-parse", "--verify", "HEAD")
    if not head_ok:
        return empty

    roots = [root.as_posix() for root in rel_roots if root is not None]
    head_text, tree_ok = _run_git(repo, "ls-tree", "-r", "--name-only", "HEAD", "--", *roots)
    origin_ref = f"origin/{branch}"
    origin_sha, origin_ok = _run_git(repo, "rev-parse", "--verify", "--quiet", origin_ref)
    origin_text, origin_tree_ok = ("", False)
    if origin_ok:
        origin_text, origin_tree_ok = _run_git(
            repo, "ls-tree", "-r", "--name-only", origin_ref, "--", *roots
        )

    status_text, status_ok = _run_git(repo, "status", "--porcelain=v1", "--untracked-files=all")
    dirty_paths = set()
    if status_ok:
        for line in status_text.splitlines():
            if len(line) < 4:
                continue
            value = line[3:].strip()
            if " -> " in value:
                value = value.rsplit(" -> ", 1)[-1]
            dirty_paths.add(value.strip('"'))

    return {
        "available": True,
        "head": head,
        "origin_ref": origin_ref,
        "origin_ref_sha": origin_sha if origin_ok else "",
        "head_paths": set(head_text.splitlines()) if tree_ok else set(),
        "origin_paths": set(origin_text.splitlines()) if origin_tree_ok else set(),
        "origin_tree_available": bool(origin_ok and origin_tree_ok),
        "dirty_paths": dirty_paths,
    }


def _file_state(repo: Path, destination: Path, git: dict) -> dict:
    try:
        rel = destination.relative_to(repo).as_posix()
    except ValueError:
        rel = destination.as_posix()
    exists = destination.is_file()
    in_head = bool(git.get("available") and rel in git.get("head_paths", set()))
    in_origin = bool(git.get("origin_tree_available") and rel in git.get("origin_paths", set()))
    dirty = bool(git.get("available") and rel in git.get("dirty_paths", set()))

    if in_origin:
        state = "origin_ref"
    elif in_head:
        state = "committed"
    elif exists:
        state = "working_tree_only"
    else:
        state = "missing"
    return {
        "path": str(destination),
        "relative_path": rel,
        "exists": exists,
        "committed": in_head,
        "origin_ref_contains": in_origin,
        "working_tree_dirty": dirty,
        "state": state,
    }


def _matches_topic(path: Path, content: str, topic: str, category_subdirs: bool) -> bool:
    tag = history._frontmatter_value(content, "tag")
    expected = {_norm_tag(value) for value in history._expected_tags(topic)}
    if tag:
        return _norm_tag(tag) in expected
    if category_subdirs:
        return True
    expected_dirs = {
        "troubleshooting": {"troubleshooting"},
        "algorithm": {"algorithm"},
        "paper-review": {"paper", "paper-review"},
        "opensource": {"opensource", "open-source"},
    }.get(topic, set())
    return bool({part.casefold() for part in path.parts} & expected_dirs)


def _scan_target_posts(target: dict, topics: list[str], git: dict) -> tuple[list[dict], list[dict]]:
    """Inventory target posts from origin/<branch>, HEAD, and the working tree."""
    repo = Path(target["repo_path"]).expanduser()
    records: list[dict] = []
    errors: list[dict] = []
    if not repo.exists():
        return records, errors

    locale_roots = []
    for topic in topics:
        ko_root, en_root, ko_rel, en_rel = _target_roots(target, topic)
        locale_roots.append(("ko", ko_root, ko_rel, topic))
        if en_root is not None and en_rel is not None:
            locale_roots.append(("en", en_root, en_rel, topic))

    candidates: set[tuple[str, str, str]] = set()
    tracked_paths = (
        set(git.get("origin_paths", set()))
        | set(git.get("head_paths", set()))
    )
    for locale, root, rel_root, topic in locale_roots:
        if root.exists():
            for path in root.rglob("*.mdx"):
                if any(part in {".git", "node_modules", ".next"} for part in path.parts):
                    continue
                if locale == "ko" and en_root is not None:
                    try:
                        path.relative_to(en_root)
                        continue
                    except ValueError:
                        pass
                try:
                    relative = path.relative_to(repo).as_posix()
                except ValueError:
                    continue
                candidates.add((locale, topic, relative))

        root_prefix = rel_root.as_posix().rstrip("/")
        english_prefix = en_rel.as_posix().rstrip("/") if en_rel is not None else ""
        for relative in tracked_paths:
            if locale == "ko" and english_prefix and (
                relative == english_prefix or relative.startswith(english_prefix + "/")
            ):
                continue
            if (
                relative.endswith(".mdx")
                and (relative == root_prefix or relative.startswith(root_prefix + "/"))
            ):
                candidates.add((locale, topic, relative))

    for locale, topic, relative in sorted(candidates):
        path = repo / Path(relative)
        if any(part in {".git", "node_modules", ".next"} for part in Path(relative).parts):
            continue

        in_origin = relative in git.get("origin_paths", set())
        in_head = relative in git.get("head_paths", set())
        revision = (
            f"{git.get('origin_ref')}:{relative}" if in_origin
            else f"HEAD:{relative}" if in_head
            else ""
        )
        if revision and git.get("available"):
            content, read_error = _read_git_file(repo, revision)
        elif path.is_file():
            content, read_error = _read_text(path)
        else:
            content, read_error = "", "파일 내용을 작업 트리/로컬 Git 객체에서 읽지 못했습니다."

        if read_error:
            errors.append({"path": str(path), "error": read_error})
            continue
        if not _matches_topic(path, content, topic, bool(target.get("category_subdirs"))):
            continue

        title = history._frontmatter_value(content, "title") or path.stem
        source_urls = _source_urls(content)
        file_state = _file_state(repo, path, git)
        records.append({
            "target": target["name"],
            "topic": topic,
            "locale": locale,
            "title": title,
            "slug": path.stem,
            "path": str(path),
            "relative_path": file_state["relative_path"],
            "identity": _identity(topic, title, source_urls),
            "source_urls": source_urls,
            "primary_source_url": _primary_source_url(source_urls),
            "topic_context": history._topic_context_from_mdx(content),
            "file_state": file_state,
        })
    return records, errors


def _read_git_file(repo: Path, revision_path: str) -> tuple[str, str | None]:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "show", revision_path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return "", f"{type(exc).__name__}: {exc}"
    if result.returncode != 0:
        return "", (result.stderr or f"git show failed for {revision_path}").strip()
    return result.stdout, None


def _history_git_status(path: Path, project_root: Path) -> dict:
    result = {
        "path": str(path),
        "exists": path.is_file(),
        "tracked": False,
        "ignored": False,
        "working_tree": "missing" if not path.exists() else "unknown",
    }
    if not path.exists():
        return result
    try:
        relative = path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        result["working_tree"] = "outside_project_repository"
        return result

    _, tracked = _run_git(project_root, "ls-files", "--error-unmatch", relative)
    _, ignored = _run_git(project_root, "check-ignore", "-q", "--no-index", relative)
    status, status_ok = _run_git(
        project_root, "status", "--porcelain=v1", "--untracked-files=all", "--", relative
    )
    result["tracked"] = tracked
    result["ignored"] = ignored
    if status_ok and status:
        result["working_tree"] = "modified_or_untracked"
    elif tracked:
        result["working_tree"] = "clean"
    elif ignored:
        result["working_tree"] = "ignored"
    else:
        result["working_tree"] = "untracked"
    return result


def _ledger_duplicates(data: dict, ledger_name: str) -> list[dict]:
    duplicates: list[dict] = []
    for topic, entries in data.items():
        if not isinstance(entries, list):
            continue
        grouped: dict[str, list[dict]] = defaultdict(list)
        for item in entries:
            if not isinstance(item, dict):
                continue
            link_key = history._canonical_link(item.get("link"))
            title_key = _norm_title(item.get("title"))
            key = f"link:{link_key}" if link_key else f"title:{title_key}" if title_key else ""
            if key:
                grouped[key].append(item)
        for key, matches in grouped.items():
            if len(matches) > 1:
                duplicates.append({
                    "ledger": ledger_name,
                    "topic": topic,
                    "identity": key,
                    "count": len(matches),
                    "titles": [item.get("title", "") for item in matches],
                    "statuses": [item.get("status", "") for item in matches],
                })
    return duplicates


def _article_status(article: dict, target_states: list[dict], english_required: bool) -> tuple[str, str]:
    if article.get("review_passed") is False:
        return "review_failed", "한국어 검수 또는 최종 MDX 검증 미통과"
    if article.get("review_passed") is None:
        return "review_unknown", "메타데이터에 검수 결과가 없어 자동 판정할 수 없음"
    if english_required and not article.get("english_exists"):
        translation_status = article.get("translation_status")
        if translation_status in {"failed", "not_attempted_review_failed"}:
            return "english_missing", "영문 번역 실패 또는 검수 미통과로 영문 MDX가 없음"
        return "english_missing", "이중언어 발행 대상이지만 로컬 영문 MDX가 없음"
    if not target_states:
        return "no_targets", "PUBLISH_TARGETS가 비어 있어 발행 대상을 확인할 수 없음"

    publication = article.get("publication") or {}
    publication_status = publication.get("status", "")
    if publication_status == "held_for_permission":
        return "held_for_permission", publication.get("reason") or "제3자 자료의 사용 허가 확인 대기"
    if publication_status == "skipped_no_publish":
        return "skipped_no_publish", publication.get("reason") or "--no-publish 옵션으로 발행을 생략함"

    required = []
    for target in target_states:
        required.append(target["ko"])
        if target.get("en") is not None:
            required.append(target["en"])

    if required and all(item.get("state") == "origin_ref" for item in required):
        return "remote_ref", "모든 발행 대상의 로컬 origin 추적 브랜치에서 파일 확인"
    if required and all(item.get("state") == "duplicate_exists_remote" for item in required):
        return "duplicate_exists_remote", "동일 소재가 발행 대상에 다른 slug로 이미 존재함"
    if required and all(item.get("state") in {"origin_ref", "committed"} for item in required):
        return "committed_not_pushed", "대상 저장소에는 커밋됐지만 origin 추적 브랜치 반영은 확인되지 않음"
    if any(item.get("state") != "missing" for item in required):
        return "partially_published", "일부 대상 또는 작업 트리에만 파일이 존재함"
    if publication_status in {"publish_failed", "partial_publish_failure"}:
        return "publish_failed", publication.get("reason") or "게시 과정에서 오류가 발생함"
    return "not_published", "발행 대상 저장소에서 게시글 파일을 찾지 못함"


def _build_target_states(
    article: dict,
    targets: list[dict],
    target_git: dict[str, dict],
    target_posts: list[dict],
) -> list[dict]:
    result = []
    topic = article["topic"]
    for target in targets:
        repo = Path(target["repo_path"]).expanduser()
        ko_root, en_root, ko_rel, en_rel = _target_roots(target, topic)
        ko_path = ko_root / f"{article['slug']}.mdx"
        git = target_git.get(target["name"], {})
        ko_state = _file_state(repo, ko_path, git)
        en_state = _file_state(repo, en_root / f"{article['slug']}.mdx", git) if en_root else None

        # If an identical source already exists under another slug, expose it as
        # a likely duplicate instead of treating the expected destination as empty.
        for locale, state in (("ko", ko_state), ("en", en_state)):
            if state is None or state["exists"]:
                continue
            matches = [
                item for item in target_posts
                if item["target"] == target["name"]
                and item["topic"] == topic
                and item["locale"] == locale
                and item["identity"] == article["identity"]
            ]
            if matches:
                state["same_topic_other_paths"] = [item["path"] for item in matches]
                if any(item["file_state"]["state"] == "origin_ref" for item in matches):
                    state["state"] = "duplicate_exists_remote"
                elif any(item["file_state"]["state"] == "committed" for item in matches):
                    state["state"] = "duplicate_exists_committed"
                else:
                    state["state"] = "duplicate_exists_workspace"

        result.append({
            "target": target["name"],
            "repo_path": str(repo),
            "branch": target["branch"],
            "ko": ko_state,
            "en": en_state,
        })
    return result


def _semantic_duplicate_pairs(
    items: list[dict],
    group_by: tuple[str, ...],
    scope: str,
) -> list[dict]:
    """Find likely duplicate topics using the same conservative rules as candidate filtering."""
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for item in items:
        grouped[tuple(item.get(key, "") for key in group_by)].append(item)

    duplicates: list[dict] = []
    for group_key, rows in grouped.items():
        seen_records: list[dict] = []
        seen_items: list[dict] = []
        for item in sorted(rows, key=lambda row: (row.get("path", ""), row.get("title", ""))):
            duplicate = history.find_duplicate_topic(
                item.get("title", ""),
                item.get("primary_source_url"),
                seen_records,
            )
            if duplicate:
                matched = next(
                    (
                        previous for previous in reversed(seen_items)
                        if previous.get("title") == duplicate.get("title")
                        and (
                            not duplicate.get("link")
                            or history._canonical_link(previous.get("primary_source_url"))
                            == history._canonical_link(duplicate.get("link"))
                        )
                    ),
                    None,
                )
                if matched and matched.get("identity") != item.get("identity"):
                    duplicates.append({
                        "scope": scope,
                        "group": list(group_key),
                        "reason": duplicate.get("reason", "유사한 주제"),
                        "score": duplicate.get("score"),
                        "existing": {
                            "title": matched.get("title", ""),
                            "path": matched.get("path", ""),
                        },
                        "duplicate": {
                            "title": item.get("title", ""),
                            "path": item.get("path", ""),
                        },
                    })
            seen_records.append({
                "title": item.get("title", ""),
                "link": item.get("primary_source_url"),
                "topic_context": item.get("topic_context", ""),
            })
            seen_items.append(item)
    return duplicates


def _local_topic_summaries(local_posts: list[dict]) -> list[dict]:
    """Aggregate local draft statuses by content category."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in local_posts:
        grouped[str(item.get("topic") or "unknown")].append(item)

    topics = sorted(set(_TOPIC_LABELS) | set(grouped))
    summaries = []
    for topic in topics:
        posts = grouped.get(topic, [])
        counts = Counter(str(item.get("status") or "unknown") for item in posts)
        summaries.append({
            "topic": topic,
            "topic_label": _TOPIC_LABELS.get(topic, topic),
            "total": len(posts),
            "published": sum(bool(item.get("is_published")) for item in posts),
            "unpublished": sum(not bool(item.get("is_published")) for item in posts),
            "review_failed": counts.get("review_failed", 0),
            "english_missing": counts.get("english_missing", 0),
            "status_counts": dict(sorted(counts.items())),
        })
    return summaries


def _remote_target_summaries(
    targets: list[dict],
    target_posts: list[dict],
    target_git: dict[str, dict],
) -> list[dict]:
    """Count only files present in each target's origin/<branch> snapshot."""
    summaries = []
    for target in targets:
        name = str(target["name"])
        git = target_git.get(name, {})
        remote_rows = [
            item for item in target_posts
            if item.get("target") == name
            and (item.get("file_state") or {}).get("state") == "origin_ref"
        ]
        by_topic: dict[str, dict] = {}
        topic_keys = sorted(set(_TOPIC_LABELS) | {str(item.get("topic") or "unknown") for item in remote_rows})
        for topic in topic_keys:
            rows = [item for item in remote_rows if item.get("topic") == topic]
            ko_count = sum(item.get("locale") == "ko" for item in rows)
            en_count = sum(item.get("locale") == "en" for item in rows)
            by_topic[topic] = {
                "topic_label": _TOPIC_LABELS.get(topic, topic),
                "ko": ko_count,
                "en": en_count,
                "total_files": ko_count + en_count,
            }
        ko_count = sum(item.get("locale") == "ko" for item in remote_rows)
        en_count = sum(item.get("locale") == "en" for item in remote_rows)
        summaries.append({
            "name": name,
            "branch": str(target.get("branch", "main")),
            "remote_ref": str(git.get("origin_ref") or f"origin/{target.get('branch', 'main')}"),
            "remote_ref_checked": bool(git.get("origin_tree_available")),
            "korean_posts": ko_count,
            "english_files": en_count,
            "total_files": ko_count + en_count,
            "by_topic": by_topic,
        })
    return summaries


def _exact_duplicate_groups(
    items: list[dict],
    group_by: tuple[str, ...],
    scope: str,
) -> list[dict]:
    """Group repeated source identities, keeping target and locale boundaries explicit."""
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for item in items:
        identity = str(item.get("identity") or "")
        if identity:
            grouped[tuple(item.get(key, "") for key in group_by) + (identity,)].append(item)

    duplicates = []
    for key, rows in grouped.items():
        unique_paths = {item.get("relative_path") or item.get("path") for item in rows}
        if len(unique_paths) < 2:
            continue
        duplicates.append({
            "scope": scope,
            "group": list(key[:-1]),
            "identity": key[-1],
            "count": len(unique_paths),
            "posts": [
                {
                    "target": item.get("target", ""),
                    "topic": item.get("topic", ""),
                    "locale": item.get("locale", ""),
                    "title": item.get("title", ""),
                    "path": item.get("relative_path") or item.get("path", ""),
                }
                for item in rows
            ],
        })
    return duplicates


def build_status_report(*, refresh_remote: bool = False) -> dict:
    """Audit local state; optionally fetch origin refs before checking target posts."""
    errors: list[dict] = []
    try:
        snapshot = history.history_snapshot()
        history_data = snapshot.get("history", {})
        attempts_data = snapshot.get("attempts", {})
    except history.HistoryIntegrityError as exc:
        snapshot = {
            "history": {},
            "attempts": {},
            "history_path": str(history.HISTORY_PATH),
            "attempt_history_path": str(history.ATTEMPT_HISTORY_PATH),
            "history_source_path": str(history.HISTORY_PATH),
            "attempt_history_source_path": str(history.ATTEMPT_HISTORY_PATH),
        }
        history_data, attempts_data = {}, {}
        errors.append({"kind": "history_integrity", "error": str(exc)})

    local_posts, local_errors = _local_articles()
    errors.extend({"kind": "local_file", **item} for item in local_errors)
    topic_keys = sorted({
        *history_data.keys(),
        *attempts_data.keys(),
        *(item["topic"] for item in local_posts),
        "troubleshooting", "algorithm", "paper-review", "opensource",
    } - {"paper"})

    target_git: dict[str, dict] = {}
    target_fetch: dict[str, dict] = {}
    target_posts: list[dict] = []
    for target in PUBLISH_TARGETS:
        repo = Path(target["repo_path"]).expanduser()
        if refresh_remote:
            target_fetch[target["name"]] = _refresh_target_branch(
                repo, str(target.get("branch", "main"))
            )
            if not target_fetch[target["name"]]["ok"]:
                errors.append({
                    "kind": "target_fetch",
                    "target": target["name"],
                    "error": target_fetch[target["name"]]["error"],
                })
        else:
            target_fetch[target["name"]] = {
                "attempted": False, "ok": None, "error": ""
            }
        roots = []
        for topic in topic_keys:
            _, _, ko_rel, en_rel = _target_roots(target, topic)
            roots.append(ko_rel)
            if en_rel is not None:
                roots.append(en_rel)
        git = _git_snapshot(repo, str(target.get("branch", "main")), list(dict.fromkeys(roots)))
        target_git[target["name"]] = git
        records, target_errors = _scan_target_posts(target, topic_keys, git)
        target_posts.extend(records)
        errors.extend({"kind": "target_file", "target": target["name"], **item} for item in target_errors)

    target_states_by_slug = {}
    for article in local_posts:
        states = _build_target_states(article, PUBLISH_TARGETS, target_git, target_posts)
        status, reason = _article_status(
            article,
            states,
            english_required=any(bool(target.get("en_posts_dir")) for target in PUBLISH_TARGETS),
        )
        article["target_states"] = states
        article["status"] = status
        article["status_label"] = {
            "review_failed": "검수 미통과",
            "review_unknown": "검수 상태 불명",
            "english_missing": "영문 문서 미보유",
            "no_targets": "발행 대상 없음",
            "held_for_permission": "제3자 자료 확인 대기",
            "skipped_no_publish": "발행 생략",
            "publish_failed": "발행 실패",
            "remote_ref": "발행 브랜치 반영 확인",
            "duplicate_exists_remote": "동일 소재가 다른 경로로 이미 발행됨",
            "committed_not_pushed": "커밋 완료 / 원격 반영 미확인",
            "partially_published": "일부 대상만 반영",
            "not_published": "미발행",
        }.get(status, status)
        article["reason"] = reason
        article["is_published"] = status == "remote_ref"
        target_states_by_slug[(article["topic"], article["slug"])] = states

    # A single article copied to multiple configured repositories is an expected
    # mirror. A duplicate warning is raised only when the same identity occurs
    # more than once inside one target and one locale.
    grouped_posts: dict[tuple[str, str, str, str], list[dict]] = defaultdict(list)
    mirror_groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for item in target_posts:
        grouped_posts[(item["target"], item["topic"], item["locale"], item["identity"])].append(item)
        mirror_groups[(item["topic"], item["locale"], item["identity"])].append(item)

    local_groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for item in local_posts:
        local_groups[(item["topic"], item["identity"])].append(item)
    local_duplicates = [
        {
            "topic": topic,
            "identity": identity,
            "count": len(items),
            "posts": [{"title": item["title"], "path": item["path"]} for item in items],
        }
        for (topic, identity), items in local_groups.items()
        if len({item["slug"] for item in items}) > 1
    ]

    published_duplicates = []
    for (target_name, topic, locale, identity), items in grouped_posts.items():
        unique_paths = {item["relative_path"] for item in items}
        if len(unique_paths) > 1:
            published_duplicates.append({
                "target": target_name,
                "topic": topic,
                "locale": locale,
                "identity": identity,
                "count": len(unique_paths),
                "posts": [{"title": item["title"], "path": item["path"]} for item in items],
            })

    expected_mirrors = []
    for (topic, locale, identity), items in mirror_groups.items():
        target_names = {item["target"] for item in items}
        if len(target_names) > 1 and not any(
            group["topic"] == topic and group["locale"] == locale and group["identity"] == identity
            for group in published_duplicates
        ):
            expected_mirrors.append({
                "topic": topic,
                "locale": locale,
                "identity": identity,
                "targets": sorted(target_names),
                "count": len(items),
            })

    ledger_duplicates = (
        _ledger_duplicates(history_data, "history.json")
        + _ledger_duplicates(attempts_data, "attempt_history.json")
    )
    possible_duplicate_posts = (
        _semantic_duplicate_pairs(local_posts, ("topic",), "local")
        + _semantic_duplicate_pairs(
            target_posts, ("target", "topic", "locale"), "publish_target"
        )
    )

    # Remote-only inventory is intentionally based on origin/<branch>, not on
    # the target worktree or HEAD. Cross-target copies with the same identity
    # are expected mirrors and are not raised as semantic duplicate warnings.
    remote_target_posts = [
        item for item in target_posts
        if (item.get("file_state") or {}).get("state") == "origin_ref"
    ]
    remote_target_summaries = _remote_target_summaries(
        PUBLISH_TARGETS, target_posts, target_git
    )
    remote_exact_duplicates = _exact_duplicate_groups(
        remote_target_posts, ("target", "topic", "locale"), "remote_target"
    )
    remote_possible_duplicate_posts = _semantic_duplicate_pairs(
        remote_target_posts, ("target", "topic", "locale"), "remote_target"
    )
    remote_cross_target_possible_duplicates = _semantic_duplicate_pairs(
        remote_target_posts, ("topic", "locale"), "remote_cross_target"
    )
    local_topic_summaries = _local_topic_summaries(local_posts)

    local_identity_keys = {item["identity"] for item in local_posts}
    target_identity_keys = {item["identity"] for item in target_posts}
    attempts_without_draft = []
    for topic, entries in attempts_data.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            identity = _identity(topic, str(entry.get("title") or ""), [], str(entry.get("link") or ""))
            if identity in local_identity_keys or identity in target_identity_keys:
                continue
            if not entry.get("link"):
                candidate_key = _norm_title(entry.get("title", ""))
                if candidate_key and any(
                    post["topic"] == topic
                    and _norm_title(post.get("candidate_title", "")) == candidate_key
                    for post in local_posts
                ):
                    continue
            status = str(entry.get("status") or "unknown")
            reason = {
                "writer_failed": "Writer 실패로 MDX 파일이 만들어지지 않았을 가능성",
                "drafting": "작성 도중 중단됐거나 상태 갱신 전에 종료된 기록",
                "in_progress": "작성 단계가 완료되지 않은 기록",
                "review_failed": "검수 미통과 기록이며 현재 로컬 초안을 찾지 못함",
                "english_translation_failed": "영문 번역 실패 기록이며 현재 로컬 초안을 찾지 못함",
                "review_passed": "검수 통과 이력은 있지만 현재 로컬 초안/발행 파일을 찾지 못함",
            }.get(status, f"현재 로컬 초안이나 발행 대상에서 찾지 못함 (상태: {status})")
            attempts_without_draft.append({
                "topic": topic,
                "title": entry.get("title", ""),
                "link": entry.get("link", ""),
                "status": status,
                "at": entry.get("at", ""),
                "attempt_count": entry.get("attempt_count", 0),
                "last_attempt_at": entry.get("last_attempt_at") or entry.get("updated_at") or entry.get("at", ""),
                "reason": reason,
            })

    history_git = [
        _history_git_status(Path(snapshot["history_source_path"]), PROJECT_ROOT),
        _history_git_status(Path(snapshot["attempt_history_source_path"]), PROJECT_ROOT),
    ]
    canonical_git = [
        _history_git_status(Path(snapshot["history_path"]), PROJECT_ROOT),
        _history_git_status(Path(snapshot["attempt_history_path"]), PROJECT_ROOT),
    ]

    unpublished = [item for item in local_posts if not item["is_published"]]
    try:
        retryable = history.retryable_attempts()
    except history.HistoryIntegrityError:
        retryable = []
    status_counts = dict(Counter(item["status"] for item in local_posts))
    summary = {
        "local_korean_posts": len(local_posts),
        "local_review_failed": sum(item["status"] == "review_failed" for item in local_posts),
        "local_english_missing": sum(item["status"] == "english_missing" for item in local_posts),
        "published_to_all_cached_origin_refs": sum(item["is_published"] for item in local_posts),
        "local_not_confirmed_published": len(unpublished),
        "target_posts": len(target_posts),
        "remote_target_count": len(remote_target_summaries),
        "remote_korean_posts": sum(item["korean_posts"] for item in remote_target_summaries),
        "remote_english_files": sum(item["english_files"] for item in remote_target_summaries),
        "remote_post_files": sum(item["total_files"] for item in remote_target_summaries),
        "remote_exact_duplicate_groups": len(remote_exact_duplicates),
        "remote_possible_duplicate_pairs": len(remote_possible_duplicate_posts),
        "remote_cross_target_possible_duplicate_pairs": len(remote_cross_target_possible_duplicates),
        "local_topic_count": sum(item["total"] > 0 for item in local_topic_summaries),
        "local_duplicates": len(local_duplicates),
        "published_duplicates": len(published_duplicates),
        "possible_duplicate_posts": len(possible_duplicate_posts),
        "expected_cross_target_mirrors": len(expected_mirrors),
        "ledger_duplicates": len(ledger_duplicates),
        "attempts_without_draft": len(attempts_without_draft),
        "retryable_attempts": len(retryable),
        "integrity_errors": sum(item.get("kind") == "history_integrity" for item in errors),
    }

    return {
        "generated_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "remote_refreshed_audit" if refresh_remote else "cached_local_audit_no_remote_fetch",
        "auto_push": AUTO_PUSH,
        "publish_targets": [
            {
                "name": target["name"],
                "repo_path": str(Path(target["repo_path"]).expanduser()),
                "branch": target.get("branch", "main"),
                "english_required": bool(target.get("en_posts_dir")),
                "git_available": bool(target_git.get(target["name"], {}).get("available")),
                "origin_ref": target_git.get(target["name"], {}).get("origin_ref", ""),
                "origin_ref_sha": target_git.get(target["name"], {}).get("origin_ref_sha", ""),
                "origin_ref_checked": bool(target_git.get(target["name"], {}).get("origin_tree_available")),
                "fetch": target_fetch.get(target["name"], {}),
                "dirty_path_count": len(target_git.get(target["name"], {}).get("dirty_paths", set())),
            }
            for target in PUBLISH_TARGETS
        ],
        "summary": summary,
        "remote_target_summaries": remote_target_summaries,
        "remote_target_posts": remote_target_posts,
        "remote_exact_duplicates": remote_exact_duplicates,
        "remote_possible_duplicate_posts": remote_possible_duplicate_posts,
        "remote_cross_target_possible_duplicates": remote_cross_target_possible_duplicates,
        "local_topic_summaries": local_topic_summaries,
        "local_posts": local_posts,
        "unpublished_posts": unpublished,
        "target_posts": target_posts,
        "local_duplicates": local_duplicates,
        "published_duplicates": published_duplicates,
        "possible_duplicate_posts": possible_duplicate_posts,
        "expected_cross_target_mirrors": expected_mirrors,
        "ledger_duplicates": ledger_duplicates,
        "attempts_without_draft": attempts_without_draft,
        "retryable_attempts": retryable,
        "local_status_counts": status_counts,
        "history_storage": {
            "history_path": snapshot["history_path"],
            "attempt_history_path": snapshot["attempt_history_path"],
            "active_history_source": snapshot["history_source_path"],
            "active_attempt_source": snapshot["attempt_history_source_path"],
            "active_source_git": history_git,
            "canonical_git": canonical_git,
            "history_records": sum(len(v) for v in history_data.values() if isinstance(v, list)),
            "attempt_records": sum(len(v) for v in attempts_data.values() if isinstance(v, list)),
        },
        "errors": errors,
    }


def print_status_report(report: dict) -> None:
    """Print only the summary; article-level detail is written to report files."""
    summary = report["summary"]
    print("\n" + "=" * 60)
    print("콘텐츠 상태 점검 요약")
    print("=" * 60)
    print(
        f"로컬 초안 {summary['local_korean_posts']}편 | "
        f"발행 대상 전체 {summary['target_posts']}개 파일"
    )
    remote_parts = []
    for target in report.get("remote_target_summaries", []):
        if not target.get("remote_ref_checked"):
            remote_parts.append(f"{target['name']} 확인 불가")
        else:
            remote_parts.append(
                f"{target['name']} KO {target['korean_posts']}편 / "
                f"EN {target['english_files']}개"
            )
    if remote_parts:
        print("원격 저장소별 발행: " + " | ".join(remote_parts))
    print(
        f"원격 브랜치 반영 확인 {summary['published_to_all_cached_origin_refs']}편 | "
        f"미발행/반영 미확인 {summary['local_not_confirmed_published']}편"
    )
    print(
        f"검수 미통과 {summary['local_review_failed']}편 | "
        f"영문 미보유 {summary['local_english_missing']}편 | "
        f"재시도 가능 소재 {summary['retryable_attempts']}건"
    )
    print(
        f"중복 의심 {summary['local_duplicates'] + summary['published_duplicates'] + summary['possible_duplicate_posts']}건 | "
        f"이력 파일 내부 중복 {summary['ledger_duplicates']}건"
    )
    print(
        f"원격 저장소 중복: 동일 원문 {summary['remote_exact_duplicate_groups']}건 | "
        f"유사 주제 후보 {summary['remote_possible_duplicate_pairs'] + summary['remote_cross_target_possible_duplicate_pairs']}건"
    )
    print(
        f"초안 없는 시도 이력 {summary['attempts_without_draft']}건 | "
        f"점검 오류 {len(report['errors'])}건"
    )
    mode = "원격 브랜치 최신 정보 fetch 후 검사" if report["mode"] == "remote_refreshed_audit" else "마지막 fetch 정보 기준 검사"
    print(f"검사 모드: {mode}")
    if report["mode"] == "remote_refreshed_audit":
        fetch_parts = []
        for target in report.get("publish_targets", []):
            fetch = target.get("fetch") or {}
            if not fetch.get("ok"):
                fetch_parts.append(f"{target['name']}: 실패 ({fetch.get('error') or '원인 미상'})")
            elif fetch.get("changed"):
                fetch_parts.append(f"{target['name']}: 새 원격 변경 반영")
            else:
                fetch_parts.append(f"{target['name']}: 변경 없음")
        if fetch_parts:
            print("원격 새로고침 결과: " + " | ".join(fetch_parts))
            print("※ '변경 없음'은 원격 저장소가 이미 마지막 확인 시점과 같다는 뜻입니다.")
    print("=" * 60)


def _status_markdown(report: dict) -> str:
    summary = report["summary"]
    lines = [
        "# 블로그 게시글 상태 점검",
        "",
        f"- 점검 시각: {report['generated_at']}",
        f"- 검사 모드: {report['mode']}",
        f"- AUTO_PUSH: {report['auto_push']}",
        "",
        "## 요약",
        "",
        "| 항목 | 수량 |",
        "|---|---:|",
        f"| 로컬 한국어 초안 | {summary['local_korean_posts']} |",
        f"| 발행 대상 전체 게시글 파일(작업 트리 포함) | {summary['target_posts']} |",
        f"| 원격 저장소 합산 한국어 게시글 | {summary['remote_korean_posts']} |",
        f"| 원격 저장소 합산 영문 파일 | {summary['remote_english_files']} |",
        f"| 원격 저장소 게시글 파일 | {summary['remote_post_files']} |",
        f"| 원격 동일 원문 중복 그룹 | {summary['remote_exact_duplicate_groups']} |",
        f"| 원격 유사 주제 후보(저장소 내부) | {summary['remote_possible_duplicate_pairs']} |",
        f"| 원격 유사 주제 후보(저장소 간) | {summary['remote_cross_target_possible_duplicate_pairs']} |",
        f"| 원격 브랜치 반영 확인 | {summary['published_to_all_cached_origin_refs']} |",
        f"| 미발행/반영 미확인 | {summary['local_not_confirmed_published']} |",
        f"| 검수 미통과 | {summary['local_review_failed']} |",
        f"| 영문 문서 미보유 | {summary['local_english_missing']} |",
        f"| 재시도 가능 소재 | {summary['retryable_attempts']} |",
        f"| 로컬 초안 중복 | {summary['local_duplicates']} |",
        f"| 발행 대상 내부 중복 | {summary['published_duplicates']} |",
        f"| 유사 주제 중복 의심 | {summary['possible_duplicate_posts']} |",
        f"| 이력 파일 내부 중복 | {summary['ledger_duplicates']} |",
        f"| 초안 없는 시도 이력 | {summary['attempts_without_draft']} |",
        f"| 점검 오류 | {len(report['errors'])} |",
        "",
        "## 발행 대상 저장소",
        "",
    ]
    for target in report["publish_targets"]:
        fetch = target.get("fetch") or {}
        fetch_state = "성공" if fetch.get("ok") is True else "실패" if fetch.get("ok") is False else "실행 안 함"
        lines.extend([
            f"### {target['name']}",
            f"- 저장소: {target['repo_path']}",
            f"- 브랜치: {target['branch']}",
            f"- 영어 발행 필수: {target['english_required']}",
            f"- Git 저장소 확인: {target['git_available']}",
            f"- 원격 추적 참조: {target['origin_ref']}",
            f"- 원격 추적 참조 확인: {target['origin_ref_checked']}",
            f"- 이번 점검 fetch: {fetch_state}",
            f"- 작업 트리 변경 파일: {target['dirty_path_count']}",
            "",
        ])

    lines.extend([
        "## 원격 저장소별 실제 발행 수",
        "",
        "| 저장소 | 원격 참조 | 한국어 게시글 | 영문 파일 | 전체 파일 |",
        "|---|---|---:|---:|---:|",
    ])
    for target in report.get("remote_target_summaries", []):
        if target.get("remote_ref_checked"):
            lines.append(
                f"| {target['name']} | {target['remote_ref']} | "
                f"{target['korean_posts']} | {target['english_files']} | {target['total_files']} |"
            )
        else:
            lines.append(
                f"| {target['name']} | 확인 불가 | 확인 불가 | 확인 불가 | 확인 불가 |"
            )
    for target in report.get("remote_target_summaries", []):
        lines.extend([
            "",
            f"### {target['name']} 주제별 원격 발행 수",
            "",
            "| 주제 | 한국어 | 영어 | 파일 합계 |",
            "|---|---:|---:|---:|",
        ])
        for topic, counts in target.get("by_topic", {}).items():
            lines.append(
                f"| {counts['topic_label']} | {counts['ko']} | "
                f"{counts['en']} | {counts['total_files']} |"
            )
    lines.extend(["", "## 대상 저장소에서 확인한 게시글", ""])
    if report["target_posts"]:
        for post in report["target_posts"]:
            lines.extend([
                f"### [{post['target']} / {post['topic']} / {post['locale'].upper()}] {post['title']}",
                f"- 상태: {post['file_state']['state']}",
                f"- 경로: {post['relative_path']}",
                f"- 원문 URL: {', '.join(post.get('source_urls', [])) or '확인되지 않음'}",
                "",
            ])
    else:
        lines.extend(["확인된 게시글이 없습니다.", ""])

    lines.extend([
        "## 로컬 초안의 주제별 상태",
        "",
        "| 주제 | 전체 초안 | 원격 반영 | 미발행/미확인 | 검수 미통과 | 영문 미보유 |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for topic in report.get("local_topic_summaries", []):
        if topic["total"] == 0:
            continue
        lines.append(
            f"| {topic['topic_label']} | {topic['total']} | {topic['published']} | "
            f"{topic['unpublished']} | {topic['review_failed']} | {topic['english_missing']} |"
        )
    lines.extend(["", "## 로컬 생성 게시글 (주제별 상세)", ""])
    for topic in report.get("local_topic_summaries", []):
        posts = [
            item for item in report["local_posts"]
            if item.get("topic") == topic["topic"]
        ]
        if not posts:
            continue
        lines.extend([
            f"### {topic['topic_label']} ({len(posts)}편)",
            "",
        ])
        for post in sorted(posts, key=lambda item: (item.get("status", ""), item.get("title", ""))):
            lines.extend([
                f"- **{post['title']}** — {post['status_label']} (`{post['status']}`)",
                f"  - 사유: {post['reason']}",
                f"  - 한국어: {post['path']}",
                f"  - 영어: {post['english_path']} ({'있음' if post['english_exists'] else '없음'})",
                f"  - 원문: {', '.join(post.get('source_urls', [])) or '확인되지 않음'}",
            ])
            for target in post.get("target_states", []):
                ko = target["ko"]
                en = target.get("en")
                lines.append(
                    f"  - {target['target']}: KO {ko['state']} / "
                    f"EN {en['state'] if en else 'not_required'}"
                )
        lines.append("")
    
    lines.extend(["## 미발행 또는 반영 미확인 게시글 (상태별/주제별)", ""])
    if report["unpublished_posts"]:
        by_status: dict[str, list[dict]] = defaultdict(list)
        for post in report["unpublished_posts"]:
            by_status[str(post.get("status") or "unknown")].append(post)
        for status, posts in sorted(by_status.items()):
            lines.extend([
                f"### {posts[0].get('status_label', status)} ({len(posts)}편)",
                "",
            ])
            by_topic: dict[str, list[dict]] = defaultdict(list)
            for post in posts:
                by_topic[str(post.get("topic") or "unknown")].append(post)
            for topic, topic_posts in sorted(by_topic.items()):
                lines.extend([
                    f"#### {_TOPIC_LABELS.get(topic, topic)} ({len(topic_posts)}편)",
                    "",
                ])
                for post in sorted(topic_posts, key=lambda item: item.get("title", "")):
                    lines.extend([
                        f"- **{post['title']}**",
                        f"  - 사유: {post['reason']}",
                        f"  - 파일: {post['path']}",
                        f"  - 원문: {post.get('primary_source_url') or '확인되지 않음'}",
                    ])
            lines.append("")
    else:
        lines.append("없음")
    lines.append("")

    lines.extend(["## 재시도 가능한 소재 이력", ""])
    if report.get("retryable_attempts"):
        for item in report["retryable_attempts"]:
            lines.extend([
                f"- [{item['topic']}] {item.get('title', '')}",
                f"  - 상태: {item.get('status', 'unknown')}",
                f"  - 시도 횟수: {item.get('attempt_count', 0)}",
                f"  - 최근 시도: {item.get('last_attempt_at') or item.get('updated_at') or item.get('at', 'unknown')}",
                f"  - 원문: {item.get('link') or '없음'}",
            ])
    else:
        lines.append("없음")
    lines.append("")

    lines.extend(["## 시도 이력은 있지만 초안/발행 파일이 없는 소재", ""])
    if report["attempts_without_draft"]:
        for item in report["attempts_without_draft"]:
            lines.extend([
                f"- [{item['topic']}] {item.get('title', '')} ({item['status']})",
                f"  - 사유: {item['reason']}",
                f"  - 시도 횟수: {item.get('attempt_count', 0)}",
                f"  - 원문: {item.get('link') or '없음'}",
            ])
    else:
        lines.append("없음")
    lines.append("")

    for title, groups in (
        ("로컬 초안 내부 중복", report["local_duplicates"]),
        ("발행 대상 전체 파일 내부 중복", report["published_duplicates"]),
        ("유사 주제 중복 의심(전체 대상 파일)", report["possible_duplicate_posts"]),
        ("원격 동일 원문 중복(저장소 내부)", report.get("remote_exact_duplicates", [])),
        ("원격 유사 주제 후보(저장소 내부)", report.get("remote_possible_duplicate_posts", [])),
        ("원격 유사 주제 후보(저장소 간, 미러 제외)", report.get("remote_cross_target_possible_duplicates", [])),
        ("이력 JSON 내부 중복", report["ledger_duplicates"]),
    ):
        lines.extend([f"## {title}", ""])
        if not groups:
            lines.extend(["없음", ""])
            continue
        for group in groups:
            lines.append("- " + json.dumps(group, ensure_ascii=False, default=list))
        lines.append("")

    storage = report["history_storage"]
    lines.extend([
        "## 소재 이력 파일",
        "",
        f"- 검수 이력: {storage['history_path']}",
        f"- 시도 이력: {storage['attempt_history_path']}",
        f"- 검수 이력 레코드: {storage['history_records']}",
        f"- 시도 이력 레코드: {storage['attempt_records']}",
        "",
    ])
    for label, item in zip(("검수 이력", "시도 이력"), storage["active_source_git"]):
        lines.append(
            f"- 현재 읽는 {label}: {item['path']} / tracked={item['tracked']} / "
            f"ignored={item['ignored']} / working_tree={item['working_tree']}"
        )
    for label, item in zip(("새 검수 이력", "새 시도 이력"), storage["canonical_git"]):
        lines.append(
            f"- {label}: {item['path']} / tracked={item['tracked']} / "
            f"ignored={item['ignored']} / working_tree={item['working_tree']}"
        )
    lines.extend(["", "## 점검 오류", ""])
    if report["errors"]:
        for item in report["errors"]:
            lines.append("- " + json.dumps(item, ensure_ascii=False, default=list))
    else:
        lines.append("없음")
    lines.extend([
        "",
        "> 원격 브랜치 반영 여부는 로컬 origin 추적 참조를 기준으로 합니다. Vercel 빌드/배포 완료까지 보증하지 않습니다.",
    ])
    return "\n".join(lines) + "\n"


def write_status_files(report: dict) -> dict[str, Path]:
    """Write the full report under OUTPUT_DIR/reports and keep a latest copy."""
    report_dir = OUTPUT_DIR / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    markdown = _status_markdown(report)
    payload = json.dumps(report, ensure_ascii=False, indent=2, default=list)
    files = {
        "markdown": report_dir / f"content_status_{timestamp}.md",
        "json": report_dir / f"content_status_{timestamp}.json",
        "latest_markdown": report_dir / "content_status_latest.md",
        "latest_json": report_dir / "content_status_latest.json",
    }
    for key in ("markdown", "latest_markdown"):
        files[key].write_text(markdown, encoding="utf-8")
    for key in ("json", "latest_json"):
        files[key].write_text(payload, encoding="utf-8")
    return files


def write_status_json(report: dict, destination: str | Path | None = None) -> Path:
    path = Path(destination) if destination else LOG_DIR / "content_status_latest.json"
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=list), encoding="utf-8")
    return path
