"""
Topic identity and generation history.

history.json tracks successfully reviewed/published source links.
attempt_history.json separately tracks every source that has already been
attempted, including failed drafts, so a batch cannot keep selecting the same
failed topic.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from config import OUTPUT_DIR, PROJECT_ROOT, PUBLISH_TARGETS
from verify.topic_dedup import canonical_source_url, find_duplicate_topic


# The durable topic ledger lives in the repository so it can be versioned and
# shared across workstations. Existing output_files ledgers are read as a
# migration fallback and copied into state/ on the next write.
STATE_DIR = PROJECT_ROOT / "state"
HISTORY_PATH = STATE_DIR / "history.json"
ATTEMPT_HISTORY_PATH = STATE_DIR / "attempt_history.json"
LEGACY_HISTORY_PATH = OUTPUT_DIR / "history.json"
LEGACY_ATTEMPT_HISTORY_PATH = OUTPUT_DIR / "attempt_history.json"


class HistoryIntegrityError(ValueError):
    """Raised when a topic ledger is malformed; never silently reset history."""

_TOPIC_TAGS = {
    "troubleshooting": {"troubleshooting", "트러블슈팅"},
    "algorithm": {"algorithm", "알고리즘"},
    "paper-review": {"paper review", "paperreview", "논문리뷰"},
    "opensource": {"opensource", "open source", "오픈소스"},
}
_SOURCE_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")


def _load_json(path: Path, *, fallback: Path | None = None) -> dict:
    source = path if path.exists() else fallback if fallback and fallback.exists() else None
    if source is None:
        return {}
    try:
        value = json.loads(source.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise HistoryIntegrityError(
            f"소재 이력 파일을 읽을 수 없습니다: {source} ({type(exc).__name__}: {exc}). "
            "원본을 보존하고 JSON을 복구한 뒤 다시 실행해주세요."
        ) from exc
    if not isinstance(value, dict):
        raise HistoryIntegrityError(
            f"소재 이력 파일의 최상위 값은 JSON 객체여야 합니다: {source}"
        )
    return value


def _save_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _load() -> dict:
    return _load_json(HISTORY_PATH, fallback=LEGACY_HISTORY_PATH)


def _load_attempts() -> dict:
    return _load_json(ATTEMPT_HISTORY_PATH, fallback=LEGACY_ATTEMPT_HISTORY_PATH)


def migrate_legacy_ledgers() -> list[Path]:
    """Copy both legacy ledgers into state/ once, preserving their source files."""
    migrated = []
    for destination, legacy in (
        (HISTORY_PATH, LEGACY_HISTORY_PATH),
        (ATTEMPT_HISTORY_PATH, LEGACY_ATTEMPT_HISTORY_PATH),
    ):
        if destination.exists() or not legacy.exists():
            continue
        value = _load_json(legacy)
        _save_json(destination, value)
        migrated.append(destination)
    return migrated


def _canonical_title(title: str | None) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", "", str(title or "").casefold())


def history_snapshot() -> dict:
    """Return both ledgers and the exact storage paths currently supplying them."""
    return {
        "history": _load(),
        "attempts": _load_attempts(),
        "history_path": str(HISTORY_PATH),
        "attempt_history_path": str(ATTEMPT_HISTORY_PATH),
        "history_source_path": str(
            HISTORY_PATH if HISTORY_PATH.exists()
            else LEGACY_HISTORY_PATH if LEGACY_HISTORY_PATH.exists()
            else HISTORY_PATH
        ),
        "attempt_history_source_path": str(
            ATTEMPT_HISTORY_PATH if ATTEMPT_HISTORY_PATH.exists()
            else LEGACY_ATTEMPT_HISTORY_PATH if LEGACY_ATTEMPT_HISTORY_PATH.exists()
            else ATTEMPT_HISTORY_PATH
        ),
    }


def _canonical_link(link: str | None) -> str:
    """Backward-compatible name retained for callers and existing history files."""
    return canonical_source_url(link)


def is_used(topic_key: str, link: str | None) -> bool:
    normalized = _canonical_link(link)
    return bool(normalized and normalized in used_links(topic_key))


def _upsert_topic_record(path: Path, topic_key: str, link: str | None, title: str,
                         *, status: str | None = None,
                         increment_attempt: bool = False) -> None:
    if not link and not title:
        return
    if path in {HISTORY_PATH, ATTEMPT_HISTORY_PATH}:
        migrate_legacy_ledgers()
    fallback = (
        LEGACY_HISTORY_PATH if path == HISTORY_PATH
        else LEGACY_ATTEMPT_HISTORY_PATH if path == ATTEMPT_HISTORY_PATH
        else None
    )
    data = _load_json(path, fallback=fallback)
    entries = data.setdefault(topic_key, [])
    normalized = _canonical_link(link)
    title_key = _canonical_title(title)
    existing = next(
        (
            item for item in entries
            if (
                normalized
                and _canonical_link(item.get("link")) == normalized
            ) or (
                title_key
                and not _canonical_link(item.get("link"))
                and _canonical_title(item.get("title")) == title_key
            )
        ),
        None,
    )
    now_dt = datetime.now()
    now = now_dt.isoformat(timespec="seconds")
    if existing is None:
        existing = {"link": link, "title": title, "at": now}
        entries.append(existing)
    else:
        existing["title"] = title or existing.get("title", "")
        existing["updated_at"] = now
    if increment_attempt:
        existing["attempt_count"] = int(existing.get("attempt_count") or 0) + 1
        existing["last_attempt_at"] = now
    if status:
        existing["status"] = status
    _save_json(path, data)


def mark_used(topic_key: str, link: str | None, title: str) -> None:
    """Record a source after successful review/publication."""
    _upsert_topic_record(HISTORY_PATH, topic_key, link, title, status="reviewed")


def mark_attempted(topic_key: str, link: str | None, title: str,
                   status: str = "in_progress") -> None:
    """Record a source as soon as enough evidence has been fetched to write it."""
    _upsert_topic_record(
        ATTEMPT_HISTORY_PATH, topic_key, link, title,
        status=status, increment_attempt=True,
    )


def update_attempt_status(topic_key: str, link: str | None, title: str, status: str) -> None:
    """Update the durable attempt ledger after rendering/review/translation."""
    _upsert_topic_record(ATTEMPT_HISTORY_PATH, topic_key, link, title, status=status)


_PERMANENT_ATTEMPT_STATUSES = {
    "review_passed", "approved", "published", "pushed",
    "committed_or_already_present", "held_for_permission", "skipped_no_publish",
}
_RETRYABLE_FAILURE_STATUSES = {
    "review_failed", "writer_failed", "english_translation_failed",
    # Temporary source-access failures should be skipped during the current
    # batch, then become eligible again after the short cooldown.
    "context_unavailable",
}
_ACTIVE_ATTEMPT_GRACE_HOURS = 6
_RECENT_FAILURE_GRACE_MINUTES = 30
_RETRY_COOLDOWN_ATTEMPTS = 3
_RETRY_COOLDOWN_DAYS = 7


def _attempt_is_blocking(item: dict, *, now: datetime | None = None) -> bool:
    """Only successful/active attempts block candidates; failed topics can return later."""
    status = str(item.get("status") or "").casefold()
    if status in _PERMANENT_ATTEMPT_STATUSES:
        return True

    now = now or datetime.now()
    timestamp = item.get("last_attempt_at") or item.get("updated_at") or item.get("at")
    try:
        attempted_at = datetime.fromisoformat(str(timestamp)) if timestamp else None
    except (TypeError, ValueError):
        attempted_at = None

    if status in {"drafting", "in_progress"}:
        return bool(
            attempted_at
            and (now - attempted_at).total_seconds() < _ACTIVE_ATTEMPT_GRACE_HOURS * 3600
        )

    if status in _RETRYABLE_FAILURE_STATUSES:
        attempts = int(item.get("attempt_count") or 0)
        if (
            attempted_at
            and (now - attempted_at).total_seconds() < _RECENT_FAILURE_GRACE_MINUTES * 60
        ):
            return True
        if (
            attempts >= _RETRY_COOLDOWN_ATTEMPTS
            and attempted_at
            and (now - attempted_at).days < _RETRY_COOLDOWN_DAYS
        ):
            return True
    # Unknown/legacy failure states are retryable instead of permanently discarded.
    return False


def used_links(topic_key: str) -> set[str]:
    """Return source links that are successful, or temporarily active/cooling down."""
    permanent = list(_load().get(topic_key, []))
    attempts = [
        item for item in _load_attempts().get(topic_key, [])
        if _attempt_is_blocking(item)
    ]
    return {
        _canonical_link(item.get("link"))
        for item in [*permanent, *attempts]
        if _canonical_link(item.get("link"))
    }


def retryable_attempts(topic_key: str | None = None) -> list[dict]:
    """Expose prior failures that are eligible for another generation attempt."""
    data = _load_attempts()
    topics = [topic_key] if topic_key else list(data)
    rows = []
    for key in topics:
        for item in data.get(key, []):
            if isinstance(item, dict) and not _attempt_is_blocking(item):
                rows.append({"topic": key, **item})
    return rows


def _frontmatter_value(content: str, key: str) -> str:
    if not content.startswith("---"):
        return ""
    end = content.find("\n---", 3)
    if end < 0:
        return ""
    match = re.search(r"(?m)^" + re.escape(key) + r":\s*(.*?)\s*$", content[3:end])
    if not match:
        return ""
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    return value.replace("\\\"", '"').replace("\\\\", "\\")



def _topic_context_from_mdx(content: str, max_chars: int = 720) -> str:
    """Extract compact symptom/cause/solution prose for local duplicate retrieval.

    This text stays in the local index. Only the nearest few records are sent to
    Scout, never the full article corpus.
    """
    text = re.sub(r"(?s)^---\s*\n.*?\n---\s*\n", "", content or "", count=1)
    headings = list(re.finditer(r"(?m)^#{2,3}\s+(.+?)\s*$", text))
    selected: list[str] = []
    targets = (
        ("현상", "증상", "symptom"),
        ("원인", "cause"),
        ("해결방법", "해결", "solution", "fix"),
    )
    for index, match in enumerate(headings):
        heading = re.sub(r"[\s\d.()_*:-]", "", match.group(1)).casefold()
        if not any(token in heading for group in targets for token in group):
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        section = text[match.end():end]
        section = re.sub(r"(?s)\x60{3,}.*?\x60{3,}", " ", section)
        section = re.sub(r"!\[[^]]*\]\([^)]*\)", " ", section)
        section = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", section)
        section = re.sub(r"[\x60*_>#|]", " ", section)
        section = re.sub(r"\s+", " ", section).strip()
        if section:
            selected.append(section[:280])
    return " ".join(selected)[:max_chars]

def _expected_tags(topic_key: str) -> set[str]:
    return {value.casefold().replace("-", "").replace(" ", "") for value in _TOPIC_TAGS.get(topic_key, {topic_key})}


def _is_question_source(url: str | None) -> bool:
    lower = str(url or "").casefold()
    return (
        "stackoverflow.com/questions/" in lower
        or ("github.com/" in lower and "/issues/" in lower)
    )


def _source_records_from_text(content: str, article_title: str) -> list[dict]:
    records = []
    for label, url in _SOURCE_LINK_RE.findall(content or ""):
        if _is_question_source(url):
            records.append({"title": label.strip(), "link": url})
    if article_title:
        records.append({"title": article_title})
    return records


def _published_records(topic_key: str) -> list[dict]:
    """Read the configured blog targets locally; no network calls are made."""
    records: list[dict] = []
    expected = _expected_tags(topic_key)
    seen_files: set[str] = set()

    for target in PUBLISH_TARGETS:
        roots = []
        repo_path = Path(target["repo_path"])
        posts_dir = repo_path / Path(target["posts_dir"])
        if posts_dir.exists():
            roots.append(posts_dir)
        en_dir = target.get("en_posts_dir")
        if en_dir:
            english_dir = repo_path / Path(en_dir)
            if english_dir.exists():
                roots.append(english_dir)

        for root in roots:
            for path in root.rglob("*.mdx"):
                if any(part in {".git", "node_modules", ".next"} for part in path.parts):
                    continue
                try:
                    resolved = str(path.resolve())
                    if resolved in seen_files:
                        continue
                    seen_files.add(resolved)
                    content = path.read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    continue

                tag = _frontmatter_value(content, "tag").casefold().replace("-", "").replace(" ", "")
                if tag and tag not in expected:
                    continue
                if not tag:
                    # If no tag exists, only trust an explicit category directory.
                    parent_names = {part.casefold() for part in path.parts}
                    expected_dirs = {
                        "troubleshooting": {"troubleshooting"},
                        "algorithm": {"algorithm"},
                        "paper-review": {"paper", "paper-review"},
                        "opensource": {"opensource", "open-source"},
                    }.get(topic_key, set())
                    if not (parent_names & expected_dirs):
                        continue

                article_title = _frontmatter_value(content, "title")
                records.append({
                    "title": article_title,
                    "topic_context": _topic_context_from_mdx(content),
                })
                records.extend(_source_records_from_text(content, article_title))
    return records


def known_topics(topic_key: str) -> list[dict]:
    """Return only approved/reviewed topics as hard deduplication references."""
    records: list[dict] = []
    records.extend(_load().get(topic_key, []))
    records.extend(
        item for item in _load_attempts().get(topic_key, [])
        if _attempt_is_blocking(item)
    )

    local_dir = OUTPUT_DIR / topic_key
    if local_dir.exists():
        for meta_path in local_dir.glob("*.meta.json"):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if meta.get("content_type") and meta.get("content_type") != topic_key:
                continue
            # Unreviewed or untranslated drafts are retryable work, not consumed topics.
            if meta.get("review_passed") is False:
                continue
            translation = meta.get("english_translation") or {}
            if isinstance(translation, dict) and translation.get("status") in {"failed", "not_attempted_review_failed"}:
                continue
            title = meta.get("chosen_candidate") or meta.get("title") or ""
            link = meta.get("chosen_link")
            mdx_path = meta_path.with_name(meta_path.name.removesuffix(".meta.json") + ".mdx")
            topic_context = ""
            if mdx_path.exists():
                try:
                    topic_context = _topic_context_from_mdx(mdx_path.read_text(encoding="utf-8"))
                except (OSError, UnicodeError):
                    pass
            records.append({"title": title, "link": link, "topic_context": topic_context})
            for source in meta.get("sources", []) or []:
                if _is_question_source(source.get("url")):
                    records.append({"title": source.get("title") or title, "link": source["url"]})

        # Older drafts may not have a meta JSON, so inspect their frontmatter too.
        for mdx_path in local_dir.glob("*.mdx"):
            if mdx_path.parent.name == "en":
                continue
            try:
                content = mdx_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            # Metadata-backed failed drafts were deliberately omitted above.
            meta_path = mdx_path.with_name(mdx_path.stem + ".meta.json")
            if meta_path.exists():
                continue
            title = _frontmatter_value(content, "title")
            records.append({"title": title, "topic_context": _topic_context_from_mdx(content)})
            records.extend(_source_records_from_text(content, title))

    records.extend(_published_records(topic_key))
    return records


def filter_candidates(
    topic_key: str,
    candidates: list[dict],
    *,
    existing_records: list[dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Remove exact-source and semantically duplicate candidates before Scout runs."""
    existing = existing_records if existing_records is not None else known_topics(topic_key)
    accepted_records: list[dict] = []
    kept: list[dict] = []
    skipped: list[dict] = []
    used = used_links(topic_key)

    for candidate in candidates:
        title = str(candidate.get("title") or "").strip()
        link = candidate.get("link")
        canonical = _canonical_link(link)
        if canonical and canonical in used:
            skipped.append({"candidate": candidate, "reason": "이미 시도했거나 검수된 원문 링크"})
            continue

        duplicate = find_duplicate_topic(
            title, link, [*existing, *accepted_records], topic_key=topic_key
        )
        if duplicate:
            skipped.append({"candidate": candidate, "reason": duplicate["reason"],
                            "matched_title": duplicate.get("title")})
            continue

        kept.append(candidate)
        accepted_records.append({"title": title, "link": link})
        if canonical:
            used.add(canonical)

    return kept, skipped


def clear_attempt(topic_key: str, link: str) -> bool:
    """Explicitly allow one failed source to be retried after a manual review."""
    migrate_legacy_ledgers()
    data = _load_attempts()
    entries = data.get(topic_key, [])
    normalized = _canonical_link(link)
    updated = [item for item in entries if _canonical_link(item.get("link")) != normalized]
    if len(updated) == len(entries):
        return False
    data[topic_key] = updated
    _save_json(ATTEMPT_HISTORY_PATH, data)
    return True
