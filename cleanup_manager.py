"""Safe management of generated local drafts.

Nothing is permanently deleted. Selected local files are moved to
OUTPUT_DIR/_quarantine/<timestamp>/ with a manifest that supports restoration.
Publish-target repositories and source-history ledgers are never modified.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable

from config import OUTPUT_DIR

_QUARANTINE_NAME = "_quarantine"
_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|$)", re.DOTALL)
_PLACEHOLDER_LINE_RE = re.compile(
    r"(?im)^\s*(?:"
    r"TODO\s*:\s*(?:write|content|본문|내용)|"
    r"TBD\s*:|"
    r"본문\s*(?:작성 예정|을 작성하세요|내용 입력)|"
    r"임시\s*게시글(?:입니다)?|"
    r"placeholder content|sample article content|dummy content|lorem ipsum"
    r")\s*$"
)


def _build_status_report() -> dict:
    from status_report import build_status_report

    return build_status_report()


def _output_root(output_dir: Path | None = None) -> Path:
    return (output_dir or OUTPUT_DIR).expanduser().resolve()


def _safe_output_file(path: Path, output_dir: Path) -> Path | None:
    """Return an existing regular file below OUTPUT_DIR, excluding quarantine."""
    try:
        resolved = path.resolve(strict=True)
        relative = resolved.relative_to(output_dir.resolve())
    except (OSError, ValueError):
        return None
    if not relative.parts or relative.parts[0] == _QUARANTINE_NAME:
        return None
    if path.is_symlink() or not resolved.is_file():
        return None
    return resolved


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def _incomplete_reason(path: Path, meta: dict) -> str:
    content = _read_text(path)
    if not content.strip():
        return "파일이 비어 있음"

    body = _FRONTMATTER_RE.sub("", content, count=1).strip()
    if not body:
        return "Frontmatter만 있고 본문이 비어 있음"

    if _PLACEHOLDER_LINE_RE.search(body):
        return "본문에 명시적인 임시/더미 작성 문구가 남아 있음"

    return ""


def _article_files(article: dict, *, include_english: bool = False) -> list[Path]:
    paths = [Path(str(article.get("path") or ""))]
    meta_path = str(article.get("meta_path") or "")
    if meta_path:
        paths.append(Path(meta_path))
    if include_english:
        english_path = str(article.get("english_path") or "")
        if english_path:
            paths.append(Path(english_path))
            paths.append(Path(english_path).with_suffix(".meta.json"))
    return paths


def _article_score(article: dict) -> tuple:
    """Prefer reviewed, translated, already-published copies when exact duplicates exist."""
    status_priority = {
        "remote_ref": 6,
        "committed_not_pushed": 5,
        "partially_published": 4,
        "duplicate_exists_remote": 3,
        "duplicate_exists_committed": 3,
        "not_published": 2,
        "english_missing": 1,
        "review_unknown": 0,
        "review_failed": -1,
    }
    status = str(article.get("status") or "review_unknown")
    translation_status = str(article.get("translation_status") or "").casefold()
    translation_ready = translation_status not in {"failed", "not_attempted_review_failed"} and (
        bool(article.get("english_exists"))
        or translation_status in {"ready", "passed", "success"}
    )
    path = Path(str(article.get("path") or ""))
    try:
        modified = path.stat().st_mtime
    except OSError:
        modified = float("inf")
    # Earlier modification time wins ties, keeping the oldest stable canonical path.
    return (
        status_priority.get(status, 0),
        bool(article.get("review_passed")),
        translation_ready,
        -modified,
        str(article.get("slug") or ""),
    )


def _candidate(
    category: str,
    label: str,
    topic: str,
    title: str,
    reason: str,
    paths: Iterable[Path],
    output_dir: Path,
) -> dict | None:
    safe_paths = []
    seen = set()
    for path in paths:
        safe = _safe_output_file(path, output_dir)
        if safe is None or safe in seen:
            continue
        seen.add(safe)
        safe_paths.append(safe)
    if not safe_paths:
        return None
    return {
        "category": category,
        "label": label,
        "topic": topic,
        "title": title,
        "reason": reason,
        "paths": [str(path) for path in safe_paths],
    }


def build_cleanup_inventory(*, report: dict | None = None, output_dir: Path | None = None) -> dict:
    """Build a non-destructive inventory of local-only cleanup candidates."""
    root = _output_root(output_dir)
    report = report if report is not None else _build_status_report()
    local_posts = list(report.get("local_posts") or [])
    by_path = {str(Path(item.get("path") or "").resolve()): item for item in local_posts}

    groups: dict[str, list[dict]] = {
        "incomplete": [],
        "duplicates": [],
        "review_failed": [],
        "english_failed": [],
        "orphan_metadata": [],
    }
    seen_article_paths: set[str] = set()

    # Empty or explicit placeholder drafts are high-confidence cleanup candidates.
    for article in local_posts:
        path = Path(str(article.get("path") or ""))
        safe_path = _safe_output_file(path, root)
        if safe_path is None:
            continue
        meta = article.get("meta") if isinstance(article.get("meta"), dict) else {}
        reason = _incomplete_reason(safe_path, meta)
        if reason:
            item = _candidate(
                "incomplete",
                "빈 파일/더미 초안",
                str(article.get("topic") or ""),
                str(article.get("title") or path.stem),
                reason,
                _article_files(article),
                root,
            )
            if item:
                groups["incomplete"].append(item)
                seen_article_paths.add(str(safe_path))

    # Exact-source duplicates only. Semantic matches are kept for human review.
    for duplicate_group in report.get("local_duplicates") or []:
        duplicate_paths = [
            str(Path(post.get("path") or "").resolve())
            for post in duplicate_group.get("posts", [])
            if post.get("path")
        ]
        articles = [by_path[item] for item in duplicate_paths if item in by_path]
        if len(articles) < 2:
            continue
        # Keep one canonical copy: published > reviewed > translated > oldest.
        keeper = max(articles, key=_article_score)
        for article in articles:
            if article is keeper or str(Path(article.get("path") or "").resolve()) in seen_article_paths:
                continue
            item = _candidate(
                "duplicates",
                "동일 원문 중복 초안",
                str(article.get("topic") or ""),
                str(article.get("title") or article.get("slug") or ""),
                (
                    "동일 소재의 다른 로컬 초안이 있어 보존본을 선택했습니다. "
                    f"보존 파일: {keeper.get('path', '')}"
                ),
                _article_files(article, include_english=True),
                root,
            )
            if item:
                groups["duplicates"].append(item)
                seen_article_paths.add(str(Path(article.get("path") or "").resolve()))

    # Review failures are retained in history for retry; only their local files
    # may be quarantined. The history ledger is deliberately never changed here.
    for article in local_posts:
        article_path = str(Path(article.get("path") or "").resolve())
        if article_path in seen_article_paths:
            continue
        if article.get("status") != "review_failed":
            continue
        item = _candidate(
            "review_failed",
            "검수 미통과 초안",
            str(article.get("topic") or ""),
            str(article.get("title") or article.get("slug") or ""),
            "한국어 검수 미통과 초안입니다. 파일만 격리하며 소재 시도 이력은 보존합니다.",
            _article_files(article),
            root,
        )
        if item:
            groups["review_failed"].append(item)
            seen_article_paths.add(article_path)

    # A stale English artifact may exist even though translation metadata says it failed.
    for article in local_posts:
        translation_status = str(article.get("translation_status") or "").casefold()
        english_path = Path(str(article.get("english_path") or ""))
        if translation_status not in {"failed", "not_attempted_review_failed"}:
            continue
        if not article.get("english_exists"):
            continue
        item = _candidate(
            "english_failed",
            "실패한 영문 번역 파일",
            str(article.get("topic") or ""),
            str(article.get("title") or article.get("slug") or ""),
            f"번역 상태가 '{translation_status}'인데 영문 MDX 파일이 남아 있습니다. 한국어 초안은 유지합니다.",
            (english_path, english_path.with_suffix(".meta.json")),
            root,
        )
        if item:
            groups["english_failed"].append(item)

    # Orphan metadata is safe to isolate only when its Korean MDX is absent.
    for topic_dir in root.iterdir() if root.is_dir() else []:
        if not topic_dir.is_dir() or topic_dir.name == _QUARANTINE_NAME or topic_dir.name == "reports":
            continue
        if topic_dir.name == "en":
            continue
        for meta_path in topic_dir.rglob("*.meta.json"):
            if any(part in {"en", _QUARANTINE_NAME, "reports"} for part in meta_path.relative_to(root).parts):
                continue
            mdx_path = meta_path.with_name(meta_path.name[:-len(".meta.json")] + ".mdx")
            if mdx_path.exists() or meta_path.is_symlink():
                continue
            item = _candidate(
                "orphan_metadata",
                "초안 없는 메타데이터",
                topic_dir.name,
                meta_path.stem.removesuffix(".meta"),
                "대응하는 한국어 MDX가 없어 생성 중단 또는 삭제 후 남은 메타데이터로 분류했습니다.",
                (meta_path,),
                root,
            )
            if item:
                groups["orphan_metadata"].append(item)

    manual_duplicates = [
        item for item in (report.get("possible_duplicate_posts") or [])
        if item.get("scope") == "local"
    ]
    preserved_items = []
    for article in local_posts:
        translation_status = str(article.get("translation_status") or "").casefold()
        publication_status = str((article.get("publication") or {}).get("status") or "").casefold()
        if translation_status in {"failed", "not_attempted_review_failed"} and not article.get("english_exists"):
            preserved_items.append({
                "topic": article.get("topic", ""),
                "title": article.get("title", ""),
                "path": article.get("path", ""),
                "reason": "영문 번역이 실패했지만 한국어 초안은 재번역/재발행을 위해 보존합니다.",
            })
        elif article.get("status") in {
            "publish_failed", "committed_not_pushed", "partially_published",
            "held_for_permission", "skipped_no_publish",
        } or publication_status in {"publish_failed", "partial_publish_failure", "held_for_permission"}:
            preserved_items.append({
                "topic": article.get("topic", ""),
                "title": article.get("title", ""),
                "path": article.get("path", ""),
                "reason": "검수된 초안 또는 재발행 가능한 파일이므로 자동 격리하지 않습니다.",
            })
    counts = {key: len(value) for key, value in groups.items()}
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "output_dir": str(root),
        "quarantine_dir": str(root / _QUARANTINE_NAME),
        "counts": counts,
        "total_candidates": sum(counts.values()),
        "groups": groups,
        "manual_review_duplicates": manual_duplicates,
        "attempts_without_draft": list(report.get("attempts_without_draft") or []),
        "preserved_items": preserved_items,
        "notes": [
            "발행 대상 Git 저장소는 정리하지 않습니다.",
            "소재 이력 JSON은 수정하지 않습니다. 실패 소재의 재시도 기록을 보존합니다.",
            "의미상 유사 주제는 자동 격리하지 않고 수동 검토 대상으로만 표시합니다.",
            "검수 통과 후 발행 실패한 정상 초안은 다시 발행할 수 있도록 격리 대상에서 제외합니다.",
        ],
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_manifest(path: Path, payload: dict) -> None:
    """Persist the recovery journal, tolerating short-lived Windows file locks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}.tmp"
    )
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(serialized)
        stream.flush()
        os.fsync(stream.fileno())

    replace_error = None
    for attempt in range(8):
        try:
            os.replace(temporary, path)
            return
        except PermissionError as exc:
            replace_error = exc
            if attempt < 7:
                time.sleep(min(0.1 * (attempt + 1), 0.5))

    # Some Windows scanners temporarily deny replace while allowing an in-place write.
    # Keep the complete temporary file until this fallback succeeds.
    try:
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(serialized)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.unlink(missing_ok=True)
    except OSError as fallback_error:
        raise PermissionError(
            f"manifest 저장 실패: {path}. Windows 파일 잠금 또는 폴더 권한을 확인하세요. "
            f"임시 복구 파일은 보존했습니다: {temporary}. "
            f"교체 오류: {replace_error}; 직접 쓰기 오류: {fallback_error}"
        ) from fallback_error


def quarantine_candidates(
    candidates: list[dict],
    *,
    output_dir: Path | None = None,
    now: datetime | None = None,
) -> dict:
    """Move selected local files to a timestamped quarantine; never permanently delete."""
    root = _output_root(output_dir)
    timestamp = (now or datetime.now().astimezone()).strftime("%Y%m%d_%H%M%S")
    quarantine_root = root / _QUARANTINE_NAME
    session_dir = quarantine_root / timestamp
    suffix = 1
    while session_dir.exists():
        session_dir = quarantine_root / f"{timestamp}_{suffix}"
        suffix += 1

    # mkdir(exist_ok=False) prevents simultaneous runs from sharing one manifest.
    while True:
        try:
            session_dir.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            session_dir = quarantine_root / f"{timestamp}_{suffix}"
            suffix += 1
    manifest_path = session_dir / "manifest.json"
    manifest = {
        "version": 1,
        "created_at": (now or datetime.now().astimezone()).isoformat(timespec="seconds"),
        "output_dir": str(root),
        "entries": [],
    }
    # Persist a recovery journal before moving the first file.
    _write_manifest(manifest_path, manifest)
    seen = set()

    for candidate in candidates:
        for raw_path in candidate.get("paths", []):
            safe = _safe_output_file(Path(raw_path), root)
            if safe is None or safe in seen:
                continue
            seen.add(safe)
            relative = safe.relative_to(root)
            destination = session_dir / relative
            if destination.exists():
                continue
            try:
                size = safe.stat().st_size
                checksum = _sha256(safe)
            except OSError as exc:
                manifest["entries"].append({
                    "original": relative.as_posix(),
                    "quarantined": "",
                    "reason": candidate.get("reason", ""),
                    "title": candidate.get("title", ""),
                    "error": f"{type(exc).__name__}: {exc}",
                    "restored": False,
                })
                _write_manifest(manifest_path, manifest)
                continue

            entry = {
                "original": relative.as_posix(),
                "quarantined": destination.relative_to(root).as_posix(),
                "reason": candidate.get("reason", ""),
                "title": candidate.get("title", ""),
                "size_bytes": size,
                "sha256": checksum,
                "restored": False,
                "state": "moving",
            }
            manifest["entries"].append(entry)
            _write_manifest(manifest_path, manifest)
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(safe), str(destination))
                entry["state"] = "quarantined"
            except OSError as exc:
                entry["quarantined"] = ""
                entry["state"] = "move_failed"
                entry["error"] = f"{type(exc).__name__}: {exc}"
            _write_manifest(manifest_path, manifest)

    moved = sum(
        bool(item.get("quarantined")) and (root / item["quarantined"]).is_file()
        for item in manifest["entries"]
    )
    failed = sum(bool(item.get("error")) for item in manifest["entries"])
    if not moved:
        shutil.rmtree(session_dir, ignore_errors=True)
        return {"moved": 0, "failed": failed, "session_dir": "", "manifest": ""}

    return {
        "moved": moved,
        "failed": failed,
        "session_dir": str(session_dir),
        "manifest": str(manifest_path),
    }


def list_quarantine_sessions(*, output_dir: Path | None = None) -> list[dict]:
    root = _output_root(output_dir)
    quarantine_root = root / _QUARANTINE_NAME
    sessions = []
    if not quarantine_root.is_dir():
        return sessions
    for manifest_path in sorted(quarantine_root.glob("*/manifest.json"), reverse=True):
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entries = payload.get("entries") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            continue
        pending = sum(
            1 for item in entries
            if isinstance(item, dict) and item.get("quarantined") and not item.get("restored")
            and (root / item["quarantined"]).is_file()
        )
        sessions.append({
            "manifest": manifest_path,
            "session_dir": manifest_path.parent,
            "created_at": payload.get("created_at", manifest_path.parent.name),
            "pending": pending,
            "total": sum(1 for item in entries if isinstance(item, dict) and item.get("quarantined")),
        })
    return sessions


def restore_quarantine_session(session: str | Path, *, output_dir: Path | None = None) -> dict:
    """Restore files from a quarantine session, refusing to overwrite existing originals."""
    root = _output_root(output_dir)
    quarantine_root = (root / _QUARANTINE_NAME).resolve()
    manifest_path = Path(session)
    if manifest_path.is_dir():
        manifest_path = manifest_path / "manifest.json"
    try:
        resolved_manifest = manifest_path.resolve(strict=True)
        resolved_manifest.relative_to(quarantine_root)
    except (OSError, ValueError):
        raise ValueError("격리 보관함 내부의 manifest.json만 복구할 수 있습니다.") from None

    payload = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    entries = payload.get("entries") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise ValueError("격리 manifest 형식이 올바르지 않습니다.")

    restored = 0
    conflicts = []
    errors = []
    for item in entries:
        if not isinstance(item, dict) or not item.get("quarantined") or item.get("restored"):
            continue
        stored = root / str(item["quarantined"])
        original_relative = Path(str(item.get("original") or ""))
        if (
            original_relative.is_absolute()
            or ".." in original_relative.parts
            or not original_relative.parts
            or original_relative.parts[0] == _QUARANTINE_NAME
        ):
            errors.append(str(item.get("original")))
            continue
        original = root / original_relative
        try:
            if stored.is_symlink():
                raise ValueError("symlink is not restorable")
            safe_stored = stored.resolve(strict=True)
            safe_stored.relative_to(quarantine_root)
            safe_original_parent = original.parent.resolve()
            safe_original_parent.relative_to(root)
        except (OSError, ValueError):
            errors.append(str(item.get("quarantined")))
            continue
        if not safe_stored.is_file():
            errors.append(str(item.get("quarantined")))
            continue
        expected_hash = str(item.get("sha256") or "")
        if expected_hash:
            try:
                if _sha256(safe_stored) != expected_hash:
                    errors.append(f"{item.get('quarantined')} (SHA-256 불일치)")
                    continue
            except OSError:
                errors.append(str(item.get("quarantined")))
                continue
        if original.exists() or original.is_symlink():
            conflicts.append(str(original))
            continue
        try:
            original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(safe_stored), str(original))
            item["restored"] = True
            item["restored_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            restored += 1
        except OSError as exc:
            errors.append(f"{original}: {type(exc).__name__}: {exc}")

    _write_manifest(resolved_manifest, payload)
    return {
        "restored": restored,
        "conflicts": conflicts,
        "errors": errors,
        "manifest": str(resolved_manifest),
    }


def _print_inventory(inventory: dict) -> None:
    print("\n" + "=" * 64)
    print("로컬 게시글 정리 대상 미리보기")
    print("=" * 64)
    labels = {
        "review_failed": "검수 미통과 초안",
        "duplicates": "동일 원문 중복 초안 (보존본 1개 제외)",
        "incomplete": "빈 파일/더미 초안",
        "orphan_metadata": "초안 없는 메타데이터",
        "english_failed": "실패한 영문 번역 파일",
    }
    for key, label in labels.items():
        print(f"{label}: {inventory['counts'].get(key, 0)}건")
    print(f"전체 파일 정리 후보: {inventory['total_candidates']}건")
    print(f"수동 검토가 필요한 유사 주제: {len(inventory['manual_review_duplicates'])}쌍")
    print(f"초안 없이 이력만 남은 시도: {len(inventory['attempts_without_draft'])}건")
    print(f"자동 격리하지 않고 보존하는 초안: {len(inventory.get('preserved_items', []))}건")
    print("-" * 64)
    for key, label in labels.items():
        for item in inventory["groups"].get(key, []):
            print(f"[{label}] [{item['topic']}] {item['title']}")
            print(f"  사유: {item['reason']}")
            for path in item["paths"]:
                print(f"  파일: {path}")
    for item in inventory["manual_review_duplicates"]:
        print(
            f"[수동 검토] {item.get('existing', {}).get('title', '')} "
            f"<-> {item.get('duplicate', {}).get('title', '')}"
        )
    for item in inventory.get("preserved_items", []):
        print(f"[보존] [{item['topic']}] {item['title']}")
        print(f"  사유: {item['reason']}")
        if item.get("path"):
            print(f"  파일: {item['path']}")
    for note in inventory["notes"]:
        print(f"- {note}")
    print("=" * 64)


def _confirm(prompt: str) -> bool:
    import inquirer

    selected = inquirer.list_input(prompt, choices=["취소", "격리 실행"])
    return selected == "격리 실행"


def _restore_interactive() -> None:
    import inquirer

    sessions = list_quarantine_sessions()
    if not sessions:
        print("복구할 격리 파일이 없습니다.")
        return
    labels = [
        f"{item['session_dir'].name} ({item['pending']}개 복구 가능 / 총 {item['total']}개)"
        for item in sessions
    ]
    selected = inquirer.list_input("복구할 격리 보관함을 선택하세요.", choices=labels)
    index = labels.index(selected)
    session = sessions[index]
    if session["pending"] == 0:
        print("복구할 파일이 없습니다.")
        return
    if not _confirm(
        f"{session['session_dir'].name}의 파일 {session['pending']}개를 원래 경로로 복구할까요?"
    ):
        print("복구를 취소했습니다.")
        return
    result = restore_quarantine_session(session["manifest"])
    print(
        f"복구 완료: {result['restored']}개 | "
        f"경로 충돌: {len(result['conflicts'])}개 | 오류: {len(result['errors'])}개"
    )
    if result["conflicts"]:
        for path in result["conflicts"]:
            print(f"  기존 파일이 있어 덮어쓰지 않음: {path}")


def run_cleanup_manager(*, preview_only: bool = False) -> dict:
    """Interactive cleanup menu. All destructive-looking actions require confirmation."""
    inventory = build_cleanup_inventory()
    _print_inventory(inventory)
    if preview_only:
        return inventory

    import inquirer

    while True:
        choices = [
            "정리 대상 다시 미리보기",
            f"검수 미통과 초안 격리 ({inventory['counts']['review_failed']}건)",
            f"동일 원문 중복본 격리 ({inventory['counts']['duplicates']}건)",
            f"빈 파일/더미 초안 격리 ({inventory['counts']['incomplete']}건)",
            f"초안 없는 메타데이터 격리 ({inventory['counts']['orphan_metadata']}건)",
            f"실패한 영문 파일 격리 ({inventory['counts']['english_failed']}건)",
            "격리 보관함에서 파일 복구",
            "돌아가기",
        ]
        selected = inquirer.list_input("어떤 정리 작업을 할까요?", choices=choices)
        if selected == "돌아가기":
            return inventory
        if selected == "격리 보관함에서 파일 복구":
            _restore_interactive()
            inventory = build_cleanup_inventory()
            continue
        if selected == "정리 대상 다시 미리보기":
            inventory = build_cleanup_inventory()
            _print_inventory(inventory)
            continue

        category = next(
            (
                key for key in ("review_failed", "duplicates", "incomplete", "orphan_metadata", "english_failed")
                if selected.startswith({
                    "review_failed": "검수 미통과 초안",
                    "duplicates": "동일 원문 중복본",
                    "incomplete": "빈 파일/더미 초안",
                    "orphan_metadata": "초안 없는 메타데이터",
                    "english_failed": "실패한 영문 파일",
                }[key])
            ),
            None,
        )
        candidates = inventory["groups"].get(category, []) if category else []
        if not candidates:
            print("선택한 유형의 정리 대상이 없습니다.")
            continue

        _print_inventory({
            **inventory,
            "counts": {key: len(value) for key, value in inventory["groups"].items()},
            "total_candidates": len(candidates),
            "groups": {key: (candidates if key == category else []) for key in inventory["groups"]},
            "manual_review_duplicates": [],
            "attempts_without_draft": [],
            "notes": inventory["notes"],
        })
        if not _confirm("선택한 로컬 파일을 삭제하지 않고 격리 보관함으로 옮길까요?"):
            print("정리를 취소했습니다.")
            continue
        result = quarantine_candidates(candidates)
        print(
            f"격리 완료: {result['moved']}개 | 이동 실패: {result['failed']}개\n"
            f"보관 경로: {result['session_dir'] or '생성되지 않음'}"
        )
        inventory = build_cleanup_inventory()


def main() -> None:
    run_cleanup_manager()
