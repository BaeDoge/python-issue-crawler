"""Automatic recovery of previously generated, unpublished blog drafts.

The module is deliberately fail-closed: a draft is published only after current source
evidence is available, deterministic checks and the category reviewer pass, English
content is ready for bilingual targets, and the publisher confirms no conflicting file.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

from config import (
    AUTO_PUSH, HOLD_THIRD_PARTY, OUTPUT_DIR, PUBLISH_TARGETS,
    MDX_ALLOWED_COMPONENTS, BACKLOG_MAX_PER_RUN,
  )
from topics import TOPICS
from topics.note_format import parse_note_text
from verify.article_quality import (
    validate_article_prose,
    validate_editorial_readability,
    validate_algorithm_hints,
)
from verify.rich_mdx import validate_rich_mdx_components

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(?P<front>.*?)\r?\n---[ \t]*\r?\n(?P<body>.*)\Z", re.DOTALL)
_SOURCE_HEADING_RE = re.compile(r"(?im)^##[ \t]+(?:출처|sources|references|참고문헌|참고자료)[ \t]*$")
_IMAGE_LINE_RE = re.compile(r"^\s*!\[[^\]]*\]\([^)]+\)\s*$")
_ALGORITHM_MANIFEST_RE = re.compile(r"\{/\*\s*ALGORITHM_TESTS\b.*?\*/\}", re.DOTALL)
_CATEGORY_DIR = {
    "troubleshooting": "troubleshooting",
    "algorithm": "algorithm",
    "opensource": "opensource",
    "paper-review": "paper",
    "paper": "paper",
}
_MAX_EVIDENCE_CHARS = 32000


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _parse_frontmatter(path: Path, meta: dict) -> tuple[str, str, str] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return None
    front, body = match.group("front"), match.group("body")
    title = str(meta.get("title") or "")
    summary_match = re.search(r"(?m)^summary:\s*(.+?)\s*$", front)
    summary = ""
    if summary_match:
        value = summary_match.group(1).strip()
        try:
            decoded = json.loads(value)
            summary = decoded if isinstance(decoded, str) else str(decoded)
        except json.JSONDecodeError:
            summary = value.strip("\"'")
    if not title:
        title_match = re.search(r"(?m)^title:\s*(.+?)\s*$", front)
        if title_match:
            try:
                title = str(json.loads(title_match.group(1)))
            except json.JSONDecodeError:
                title = title_match.group(1).strip("\"'")
    if not title or not summary or not body.strip():
        return None
    return front, body, summary


def _split_sources(body: str) -> tuple[str, str]:
    match = _SOURCE_HEADING_RE.search(body or "")
    if not match:
        return (body or "").strip(), ""
    return (body[:match.start()].strip(), body[match.start():].strip())


def _strip_images_for_review(body: str) -> tuple[str, dict[str, list[str]]]:
    """Remove renderer-approved embeds outside code fences, retaining their section placement."""
    kept = []
    images: dict[str, list[str]] = {}
    current_heading = ""
    fence: tuple[str, int] | None = None
    for line in (body or "").splitlines():
        stripped = line.strip()
        fence_match = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence is not None:
            kept.append(line)
            closing = re.match(r"^(`+|~+)[ \t]*$", stripped)
            if (
                closing
                and closing.group(1)[0] == fence[0]
                and len(closing.group(1)) >= fence[1]
            ):
                fence = None
            continue
        if fence_match:
            fence = (fence_match.group(1)[0], len(fence_match.group(1)))
            kept.append(line)
            continue
        heading = re.match(r"^\s{0,3}##\s+(.+?)\s*#*\s*$", line)
        if heading:
            current_heading = heading.group(1).strip()
        if _IMAGE_LINE_RE.match(line):
            images.setdefault(current_heading, []).append(line.strip())
            continue
        kept.append(line)
    return "\n".join(kept).strip(), images


def _article_data(path: Path, meta: dict, spec) -> tuple[dict, str, dict[str, list[str]], str] | None:
    parsed = _parse_frontmatter(path, meta)
    if not parsed:
        return None
    _, body, summary = parsed
    content, source_footer = _split_sources(body)
    review_body, images = _strip_images_for_review(content)
    raw = f"Title: {meta.get('title', '')}\nSummary: {summary}\n\n{review_body}"
    data = parse_note_text(raw, spec.section_names, allow_dynamic_sections=spec.flexible_sections)
    if not data or not any(str(value).strip() for value in (data.get("sections") or {}).values()):
        return None
    return data, raw, images, source_footer


def _article_image_refs(body: str, meta: dict) -> list[dict]:
    alt_map = {}
    for item in meta.get("image_refs", []) if isinstance(meta.get("image_refs"), list) else []:
        if isinstance(item, dict) and item.get("url"):
            alt_map[str(item["url"])] = item
    refs = []
    current = ""
    fence: tuple[str, int] | None = None
    for line in (body or "").splitlines():
        stripped = line.strip()
        fence_match = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence is not None:
            closing = re.match(r"^(`+|~+)[ \t]*$", stripped)
            if (
                closing
                and closing.group(1)[0] == fence[0]
                and len(closing.group(1)) >= fence[1]
            ):
                fence = None
            continue
        if fence_match:
            fence = (fence_match.group(1)[0], len(fence_match.group(1)))
            continue
        heading = re.match(r"^\s{0,3}##\s+(.+?)\s*#*\s*$", line)
        if heading:
            current = heading.group(1).strip()
        image = re.match(r"^\s*!\[([^\]]*)\]\(([^)]+)\)\s*$", line)
        if image:
            old = alt_map.get(image.group(2), {})
            refs.append({
                "section": current,
                "url": image.group(2),
                "alt": image.group(1),
                "alt_en": old.get("alt_en", ""),
            })
    return refs


def _translation_required() -> bool:
    return any(target.get("en_posts_dir") for target in PUBLISH_TARGETS)


def _translation_is_ready(path: Path, meta: dict) -> bool:
    """Return True only when the reviewed Korean source has a usable English companion."""
    if not _translation_required():
        return True

    translation = meta.get("english_translation")
    if not isinstance(translation, dict):
        return False
    if translation.get("status") not in {"ready", "passed", "success"}:
        return False

    en_path = _english_path(path)
    if not en_path.is_file():
        return False

    recorded_mtime = translation.get("source_mtime_ns")
    if recorded_mtime is None:
        # Without a source timestamp we cannot prove the English file still
        # corresponds to the current Korean draft; maintenance must refresh it.
        return False
    try:
        if int(recorded_mtime) != path.stat().st_mtime_ns:
            return False
    except (OSError, TypeError, ValueError):
        return False

    try:
        from verify.mdx import validate_mdx_markup
        issues = validate_mdx_markup(
            en_path.read_text(encoding="utf-8"),
            allowed_components=MDX_ALLOWED_COMPONENTS,
        )
    except (OSError, UnicodeError):
        return False
    return not issues


def _english_path(path: Path) -> Path:
    return path.parent / "en" / f"{path.stem}.mdx"


def _translate_article(path: Path, meta: dict, spec, data: dict | None = None) -> dict:
    """Create/refresh only the English companion; Korean source and publication are untouched."""
    from topics.translate import translate_note
    from output.note import render_note_en
    from verify.mdx import validate_mdx_markup

    parsed = _parse_frontmatter(path, meta)
    if not parsed:
        return {"ok": False, "reason": "한국어 MDX frontmatter를 읽을 수 없습니다."}
    _, body, summary = parsed
    if data is None:
        content, _ = _split_sources(body)
        review_body, _ = _strip_images_for_review(content)
        raw = f"Title: {meta.get('title', '')}\nSummary: {summary}\n\n{review_body}"
        data = parse_note_text(raw, spec.section_names, allow_dynamic_sections=spec.flexible_sections)
    if not data or not spec.category_prefix_en:
        return {"ok": False, "reason": "번역할 본문 또는 영문 제목 접두사가 없습니다."}

    diagnostics: list[dict] = []
    translated = translate_note(spec, data, diagnostics=diagnostics)
    if not translated:
        circuit_open = [
            item for item in diagnostics
            if item.get("code") == "provider_circuit_open"
        ]
        retry_values = [
            item.get("retry_after_seconds")
            for item in circuit_open
            if isinstance(item.get("retry_after_seconds"), int)
        ]
        deferred = bool(circuit_open)
        meta["english_translation"] = {
            "status": "retry_deferred" if deferred else "failed",
            "attempts": diagnostics,
            "updated_at": _now(),
            "reason": (
                "번역 제공업체의 회로 차단 상태로 다음 실행에 재시도합니다."
                if deferred else "영문 번역 결과가 검증을 통과하지 못했습니다."
            ),
            **({"retry_after_seconds": min(retry_values)} if retry_values else {}),
        }
        _write_json(path.with_suffix(".meta.json"), meta)
        return {
            "ok": False,
            "reason": "번역 공급자 일시 차단으로 다음 실행에 재시도" if deferred else "영문 번역 검수 미통과",
            "diagnostics": diagnostics,
            "retry_deferred": deferred,
        }

    image_refs = _article_image_refs(body, meta)
    ko_result = {
        "slug": path.stem,
        "sources": meta.get("sources", []) if isinstance(meta.get("sources"), list) else [],
        "image_files": meta.get("image_files", []) if isinstance(meta.get("image_files"), list) else [],
        "image_refs": image_refs,
    }
    section_map = translated.get("section_map") or {
        name: english for name, english in zip(spec.section_names, spec.section_names_en)
    }
    result = render_note_en(
        ko_result=ko_result,
        title=translated["title"],
        summary=translated["summary"],
        tag=str(meta.get("tag") or spec.tag),
        sections=translated["sections"],
        section_map=section_map,
        out_dir=path.parent,
    )
    en_path = Path(result["en_path"])
    english_mdx = en_path.read_text(encoding="utf-8")
    issues = validate_mdx_markup(english_mdx, allowed_components=MDX_ALLOWED_COMPONENTS)
    issues.extend(validate_rich_mdx_components(english_mdx))
    issues.extend(validate_article_prose(translated["sections"]))
    issues.extend(validate_editorial_readability(translated["sections"], language="en"))
    if getattr(spec, "key", "") == "algorithm":
        issues.extend(validate_algorithm_hints(translated["sections"], language="en"))
    if issues:
        meta["english_translation"] = {
            "status": "failed",
            "attempts": diagnostics + [{"attempt": len(diagnostics) + 1, "passed": False, "issues": issues}],
            "updated_at": _now(),
            "reason": "영문 최종 MDX 마크업 검사 미통과",
        }
        _write_json(path.with_suffix(".meta.json"), meta)
        return {"ok": False, "reason": "영문 최종 MDX 검사 미통과", "diagnostics": diagnostics, "issues": issues}

    meta["english_translation"] = {
        "status": "ready",
        "path": str(en_path),
        "attempts": diagnostics,
        "updated_at": _now(),
        "source_mtime_ns": path.stat().st_mtime_ns,
    }
    _write_json(path.with_suffix(".meta.json"), meta)
    print(f"[영문 번역] 완료: {en_path}")
    return {"ok": True, "path": str(en_path), "diagnostics": diagnostics}


def _primary_source(meta: dict) -> tuple[str, str]:
    link = str(meta.get("chosen_link") or "").strip()
    title = str(meta.get("chosen_candidate") or meta.get("title") or "").strip()
    sources = meta.get("sources") if isinstance(meta.get("sources"), list) else []
    if not link:
        for source in sources:
            if isinstance(source, dict) and source.get("url"):
                link = str(source["url"]).strip()
                if not title:
                    title = str(source.get("title") or "").strip()
                break
    return link, title


def _refresh_context(topic: str, meta: dict, spec) -> dict:
    """Prefer fresh source data; fall back to a previously captured evidence snapshot."""
    snapshot = meta.get("review_context_snapshot")
    snapshot_text = (
        snapshot[:_MAX_EVIDENCE_CHARS]
        if isinstance(snapshot, str) and len(snapshot.strip()) >= 200
        else ""
    )
    link, chosen_title = _primary_source(meta)
    live_error = ""

    if link:
        try:
            if topic == "troubleshooting":
                from sources.web import fetch_existing_troubleshooting_candidate
                candidate = fetch_existing_troubleshooting_candidate(link)
            elif topic == "algorithm":
                from urllib.parse import urlsplit
                match = re.search(r"/problems/([a-z0-9-]+)", urlsplit(link).path, re.I)
                slug = match.group(1) if match else ""
                candidate = {
                    "title": chosen_title or slug,
                    "title_slug": slug,
                    "link": link,
                    "tags": [],
                } if slug else None
            elif topic == "opensource":
                from urllib.parse import urlsplit
                repo_name = chosen_title
                if "/" not in repo_name or " " in repo_name:
                    parts = [part for part in urlsplit(link).path.split("/") if part]
                    repo_name = "/".join(parts[:2]) if len(parts) >= 2 else ""
                candidate = {"title": repo_name, "link": link} if repo_name else None
            elif topic == "paper-review":
                from sources.papers import fetch_existing_paper_candidate
                candidate = fetch_existing_paper_candidate(link, chosen_title)
            else:
                candidate = None

            if not candidate:
                live_error = "원문 후보를 다시 수집하지 못했습니다."
            else:
                context = spec.build_context(candidate)
                if isinstance(context, dict) and str(context.get("context_text") or "").strip():
                    return {**context, "snapshot_used": False}
                live_error = "카테고리별 원문 컨텍스트가 비어 있습니다."
        except Exception as exc:
            live_error = f"{type(exc).__name__}: {str(exc)[:240]}"
    else:
        live_error = "원문 URL이 메타데이터에 없습니다."

    if snapshot_text:
        return {
            "context_text": snapshot_text,
            "review_context": snapshot_text,
            "sources": meta.get("sources", []) if isinstance(meta.get("sources"), list) else [],
            "source_url": meta.get("chosen_link"),
            "analysis_source_count": 1,
            "snapshot_used": True,
            "refresh_error": live_error,
        }
    return {"context_text": "", "reason": live_error or "검수 근거를 복구하지 못했습니다."}


def _extract_manifest(raw: str) -> str:
    match = _ALGORITHM_MANIFEST_RE.search(raw or "")
    return match.group(0) if match else ""


def _update_frontmatter(front: str, title: str, summary: str) -> str:
    title_line = f"title: {json.dumps(title, ensure_ascii=False)}"
    summary_line = f"summary: {json.dumps(summary, ensure_ascii=False)}"
    if re.search(r"(?m)^title:\s*.*$", front):
        front = re.sub(r"(?m)^title:\s*.*$", lambda _: title_line, front, count=1)
    else:
        front = title_line + "\n" + front
    if re.search(r"(?m)^summary:\s*.*$", front):
        front = re.sub(r"(?m)^summary:\s*.*$", lambda _: summary_line, front, count=1)
    else:
        front += "\n" + summary_line
    return front.strip()


def _render_maintained_article(
    *,
    path: Path,
    original_front: str,
    source_footer: str,
    images: dict[str, list[str]],
    raw: str,
    spec,
    meta: dict,
) -> tuple[str, dict] | None:
    data = parse_note_text(raw, spec.section_names, allow_dynamic_sections=spec.flexible_sections)
    if not data or not data.get("title") or not data.get("summary") or not any((data.get("sections") or {}).values()):
        return None
    manifest = _extract_manifest(raw)
    if spec.key == "algorithm" and not manifest:
        # Preserve the old test manifest; the deterministic algorithm runner will
        # still reject it if the repaired code no longer matches those cases.
        old = path.read_text(encoding="utf-8")
        original_body = _FRONTMATTER_RE.match(old).group("body")
        manifest = _extract_manifest(original_body)
        if not manifest:
            return None

    from output.note import normalize_code_fences
    from verify.mdx import normalize_mdx_text

    body_parts = []
    if manifest:
        body_parts.append(manifest)
    for heading, content in (data.get("sections") or {}).items():
        section = normalize_code_fences(str(content or "").strip())
        if not section:
            continue
        prior_images = images.get(heading, [])
        if prior_images:
            section = section.rstrip() + "\n\n" + "\n".join(prior_images)
        body_parts.append(f"## {heading}\n\n{section}\n")
    if source_footer:
        body_parts.append(source_footer)
    body = "\n\n".join(body_parts).strip() + "\n"
    rendered, issues = normalize_mdx_text(body)
    if issues:
        return None
    front = _update_frontmatter(original_front, data["title"], data["summary"])
    return (f"---\n{front}\n---\n\n{rendered}", data)


def _save_review_state(meta_path: Path, meta: dict, *, passed: bool, details: dict) -> None:
    meta["review_passed"] = passed
    meta["maintenance_review"] = {
        "updated_at": _now(),
        "passed": passed,
        **details,
    }
    _write_json(meta_path, meta)



def _preflight_backlog_publication(
    path: Path,
    meta: dict,
    spec,
    *,
    require_english: bool,
) -> dict | None:
    """Return a held result when a destination already contains different content."""
    from publish.git_publish import preflight_note

    result = preflight_note(
        path,
        title=str(meta.get("title") or path.stem),
        content_type=spec.key,
        image_files=meta.get("image_files", []) if isinstance(meta.get("image_files"), list) else [],
        require_english=require_english,
    )
    conflicts = result.get("conflicts") if isinstance(result.get("conflicts"), list) else []
    if not conflicts:
        return None

    meta["publication_preflight"] = {
        "status": "held_conflict",
        "checked_at": _now(),
        "targets": [
            {
                "target": item.get("target"),
                "stage": item.get("stage"),
                "message": str(item.get("message") or "")[:1200],
            }
            for item in conflicts
        ],
    }
    _write_json(path.with_suffix(".meta.json"), meta)
    details = "\n".join(str(item.get("message") or "") for item in conflicts)
    return {
        "ok": False,
        "held": True,
        "reason": (
            "기존 게시글/이미지와 경로 충돌이 확인되어 자동 수정·발행을 보류했습니다. "
            "기존 게시글은 덮어쓰지 않았습니다.\n" + details
        ),
    }



def _has_publish_destination_conflict(result: dict) -> bool:
    """Distinguish a known destination collision from unrelated Git/preflight errors."""
    targets = result.get("targets") if isinstance(result.get("targets"), list) else []
    return any(
        (
            item.get("stage") == "기존 게시글 충돌 확인"
            and "같은 경로에 다른 내용" in str(item.get("message") or "")
        ) or (
            item.get("stage") == "기존 이미지 충돌 확인"
            and "같은 이름의 다른 이미지" in str(item.get("message") or "")
        )
        for item in targets if isinstance(item, dict)
    )


def _review_and_publish(path: Path, meta: dict, spec) -> dict:
    from crew_builder import build_writer_agent, build_reviewer_agent
    from topics._common import _writer_prompt, _deterministic_check, _refine_with_retries
    from verify.mdx import validate_mdx_markup

    meta_path = path.with_suffix(".meta.json")
    parsed = _parse_frontmatter(path, meta)
    if not parsed:
        return {"ok": False, "reason": "frontmatter 또는 본문을 읽을 수 없습니다."}
    original_front, body, _ = parsed
    article = _article_data(path, meta, spec)
    if not article:
        return {"ok": False, "reason": "제목/요약/섹션 구조를 파싱할 수 없습니다."}
    data, original_raw, images, source_footer = article

    # A known destination collision cannot be repaired by changing the draft.
    # Detect it before spending tokens on review and translation.
    preflight_hold = _preflight_backlog_publication(
        path, meta, spec, require_english=False,
    )
    if preflight_hold:
        return preflight_hold

    context = _refresh_context(spec.key, meta, spec)
    evidence_text = str(context.get("review_context") or context.get("context_text") or "").strip()
    if len(evidence_text) < 200:
        return {
            "ok": False,
            "held": True,
            "reason": context.get("reason") or "검수에 사용할 원문 근거가 부족해 자동 정비를 보류합니다.",
        }

    if HOLD_THIRD_PARTY and (
        bool(meta.get("image_files"))
        or bool(context.get("third_party"))
        or bool(context.get("images"))
    ):
        return {
            "ok": False,
            "held": True,
            "reason": "제3자 이미지/자료의 사용 허가 확인이 필요한 초안은 자동 발행하지 않습니다.",
        }

    evidence_text = evidence_text[:_MAX_EVIDENCE_CHARS]
    chosen_title = str(meta.get("chosen_candidate") or meta.get("title") or data["title"])
    initial_prompt = _writer_prompt(spec, chosen_title, str(context.get("context_text") or evidence_text))
    initial_prompt += (
        "\n\n[기존 미발행 초안 재검수 및 수정 작업]\n"
        "아래 기존 초안은 검토·수정 대상이다. 새 주제를 만들지 말고 이 초안의 기술적 의미와 섹션 구조를 최대한 유지하라.\n"
        "원문 근거와 대조해 사실 오류, 불명확한 설명, 재현 불가능한 코드, 누락된 필수 요소를 고치고 "
        "필요한 경우에만 문장을 보강하라. 근거가 없는 내용을 새로 추가하지 말라.\n"
        "ALGORITHM_TESTS 주석이 있다면 테스트 입력과 기대값을 유지하되, 코드를 바꿨다면 테스트 결과가 일치해야 한다.\n"
        "기존 글에 포함된 MDX 컴포넌트 이름, 속성, 중첩 구조를 보존하고 허용된 컴포넌트 외의 태그를 만들지 말라.\n"
        "기존 초안의 이미지 임베드는 별도 시스템이 보존하므로 본문에 새 이미지 마크업을 추가하지 말라.\n\n"
        "--- 기존 초안 ---\n"
        + original_raw[:50000]
        + "\n--- 기존 초안 끝 ---\n"
        "위 초안의 내용을 바탕으로 최초 작성 형식에 맞는 수정본만 출력하라."
    )

    review_context = evidence_text
    deterministic = _deterministic_check(
        spec,
        context.get("tree_paths"),
        bool(context.get("tree_complete", False)),
        review_context=review_context,
    )

    # If this exact file and the exact evidence snapshot already passed a previous
    # maintenance review, re-run deterministic checks and reuse that approval.
    # This avoids paying for another Korean Writer/Reviewer cycle when only English
    # translation or Git publication failed on the previous daily run.
    import hashlib
    current_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    previous_review = meta.get("maintenance_review")
    same_evidence = (
        isinstance(meta.get("review_context_snapshot"), str)
        and meta.get("review_context_snapshot", "").strip() == evidence_text.strip()
    )
    review_reusable = (
        isinstance(previous_review, dict)
        and previous_review.get("passed") is True
        and previous_review.get("current_sha256") == current_hash
        and same_evidence
        and deterministic(original_raw).get("passed") is True
    )

    if review_reusable:
        refined = {
            "passed": True,
            "raw": original_raw,
            "rounds": 0,
            "history": [],
            "review_reused": True,
        }
        print(f"[기존 초안 재검수:{spec.key}] 파일과 근거가 이전 승인본과 동일해 결정론적 검사를 다시 실행하고 승인 결과를 재사용합니다.")
    else:
        writer = build_writer_agent(
            role=spec.writer_role,
            goal=spec.writer_goal,
            backstory=spec.writer_backstory,
            long_form=bool(spec.long_form_guidance),
            conversational_polite=spec.flexible_sections,
        )
        reviewer = build_reviewer_agent(
            role=spec.reviewer_role,
            goal=spec.reviewer_goal,
            checklist=spec.reviewer_checklist,
            long_form=bool(spec.long_form_guidance),
        )
        refined = _refine_with_retries(
            writer_agent=writer,
            critic_agent=reviewer,
            initial_prompt=initial_prompt,
            critique_instructions=f"기존 '{spec.label}' 초안을 원문 근거 및 다음 기준으로 재검수하고 수정하라: {spec.reviewer_checklist}",
            expected_output="'제목:'/'요약:' 줄과 본문 섹션으로 구성된 수정 MDX 원고",
            deterministic_check_fn=deterministic,
            max_rounds=spec.max_rounds,
            log_prefix=f"[기존 초안 재검수:{spec.key}] ",
            stop_on_repeated_issues=True,
            review_context=review_context,
            revision_guidance=spec.revision_guidance,
        )
    if not refined.get("passed"):
        _save_review_state(meta_path, meta, passed=False, details={
            "reason": "재검수/수정 루프 미통과",
            "issues": refined.get("final_issues") or (
                (refined.get("history") or [{}])[-1].get("issues") or []
            ),
            "rounds": refined.get("rounds", 0),
        })
        return {"ok": False, "reason": "재검수/수정 루프 미통과"}

    raw = str(refined.get("raw") or "")
    if spec.key == "algorithm" and not _extract_manifest(raw):
        old_manifest = _extract_manifest(original_raw)
        if old_manifest:
            raw = old_manifest + "\n\n" + raw
    maintained = _render_maintained_article(
        path=path,
        original_front=original_front,
        source_footer=source_footer,
        images=images,
        raw=raw,
        spec=spec,
        meta=meta,
    )
    if not maintained:
        _save_review_state(meta_path, meta, passed=False, details={
            "reason": "수정본을 기존 MDX 구조로 안전하게 렌더링하지 못했습니다.",
            "rounds": refined.get("rounds", 0),
        })
        return {"ok": False, "reason": "수정본 MDX 렌더링 실패"}

    new_mdx, new_data = maintained
    issues = validate_mdx_markup(new_mdx, allowed_components=MDX_ALLOWED_COMPONENTS)
    if issues:
        _save_review_state(meta_path, meta, passed=False, details={
            "reason": "최종 MDX 마크업 검사 미통과",
            "issues": issues,
            "rounds": refined.get("rounds", 0),
        })
        return {"ok": False, "reason": "최종 MDX 마크업 검사 미통과", "issues": issues}

    previous_hash = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    new_hash = __import__("hashlib").sha256(new_mdx.encode("utf-8")).hexdigest()
    if previous_hash != new_hash:
        path.write_text(new_mdx, encoding="utf-8", newline="\n")
    meta["title"] = new_data["title"]
    meta["review_context_snapshot"] = evidence_text
    meta["review_passed"] = True
    meta["refine_rounds"] = refined.get("rounds", 0)
    meta["maintenance_review"] = {
        "updated_at": _now(),
        "passed": True,
        "source_snapshot_used": bool(context.get("snapshot_used")),
        "rounds": refined.get("rounds", 0),
        "review_reused": bool(refined.get("review_reused", False)),
        "changes_applied": previous_hash != new_hash,
        "previous_sha256": previous_hash,
        "current_sha256": new_hash,
        "issues": [],
    }
    if meta.get("chosen_link"):
        try:
            import history
            history.mark_used(spec.key, meta.get("chosen_link"), meta.get("chosen_candidate") or new_data["title"])
            history.update_attempt_status(
                spec.key, meta.get("chosen_link"),
                meta.get("chosen_candidate") or new_data["title"],
                "review_passed",
            )
        except Exception as exc:
            print(f"[이력] 검수 통과 이력 저장 실패: {type(exc).__name__}: {exc}")
    _write_json(meta_path, meta)

    if _translation_required() and not _translation_is_ready(path, meta):
        translated = _translate_article(path, meta, spec, new_data)
        if not translated.get("ok"):
            return {"ok": False, "reason": translated.get("reason") or "영문 번역 실패"}
        meta = _read_json(meta_path) or meta
    elif _translation_required():
        print("[영문 번역] 기존 번역본이 현재 한국어 초안과 일치하고 검증도 통과해 재번역을 건너뜁니다.")

    publish_result = _publish_unconfirmed_targets(
        path,
        title=str(meta.get("title") or new_data["title"]),
        content_type=spec.key,
        image_files=meta.get("image_files", []),
        meta=meta,
    )
    meta["publication"] = {
        "status": (
            "pushed" if publish_result.get("ok") and publish_result.get("pushed")
            else "committed_or_already_present" if publish_result.get("ok")
            else "held_for_conflict" if _has_publish_destination_conflict(publish_result)
            else "partial_publish" if any(item.get("ok") for item in publish_result.get("targets", []))
            else "publish_failed"
        ),
        "updated_at": _now(),
        "auto_push": AUTO_PUSH,
        "reason": publish_result.get("message", ""),
        "targets": publish_result.get("targets", []),
    }
    _write_json(meta_path, meta)
    return {
        "ok": bool(publish_result.get("ok")),
        "held": _has_publish_destination_conflict(publish_result),
        "reason": publish_result.get("message", ""),
        "publish": publish_result,
        "path": str(path),
        "title": meta.get("title", ""),
    }


def _publish_reviewed_article(path: Path, meta: dict, spec) -> dict:
    """Publish an already-reviewed draft without invoking Writer, Reviewer, or Translator."""
    if meta.get("review_passed") is not True:
        return {"ok": False, "reason": "한국어 검수 통과 기록이 없어 발행하지 않습니다."}

    preflight_hold = _preflight_backlog_publication(
        path, meta, spec, require_english=True,
    )
    if preflight_hold:
        return preflight_hold

    if HOLD_THIRD_PARTY:
        # Preserve the same rights gate as full maintenance. This mode skips LLM
        # review, but it must not skip source/third-party permission checks.
        context = _refresh_context(spec.key, meta, spec)
        evidence_text = str(context.get("review_context") or context.get("context_text") or "").strip()
        if len(evidence_text) < 200:
            return {
                "ok": False,
                "held": True,
                "reason": "원문 근거/권리 상태를 다시 확인할 수 없어 자동 발행을 보류합니다. 전체 초안 정비 또는 수동 확인이 필요합니다.",
            }
        if context.get("snapshot_used"):
            return {
                "ok": False,
                "held": True,
                "reason": "저장된 검수 근거만 확인되어 제3자 자료의 최신 권리 상태를 확인할 수 없습니다. 전체 초안 정비 또는 수동 확인이 필요합니다.",
            }
        if (
            bool(meta.get("has_third_party"))
            or bool(meta.get("image_files"))
            or bool(meta.get("third_party"))
            or bool(context.get("third_party"))
            or bool(context.get("images"))
        ):
            return {
                "ok": False,
                "held": True,
                "reason": "제3자 이미지/자료 사용 허가 확인이 필요한 초안입니다.",
            }

    if _translation_required() and not _translation_is_ready(path, meta):
        return {
            "ok": False,
            "reason": "영문 번역이 없거나 최신 한국어 초안과 일치하지 않아 발행하지 않습니다. 먼저 영문 번역을 다시 처리하세요.",
        }

    from verify.mdx import validate_mdx_markup
    try:
        korean_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return {"ok": False, "reason": f"한국어 MDX를 읽지 못했습니다: {exc}"}
    korean_issues = validate_mdx_markup(
        korean_text,
        allowed_components=MDX_ALLOWED_COMPONENTS,
    )
    if korean_issues:
        return {"ok": False, "reason": f"한국어 MDX 검증 미통과: {korean_issues}"}

    result = _publish_unconfirmed_targets(
        path,
        title=str(meta.get("title") or path.stem),
        content_type=spec.key,
        image_files=meta.get("image_files", []) if isinstance(meta.get("image_files"), list) else [],
        meta=meta,
    )
    meta["publication"] = {
        "status": (
            "pushed" if result.get("ok") and result.get("pushed")
            else "committed_or_already_present" if result.get("ok")
            else "held_for_conflict" if _has_publish_destination_conflict(result)
            else "partial_publish" if any(item.get("ok") for item in result.get("targets", []))
            else "publish_failed"
        ),
        "updated_at": _now(),
        "auto_push": AUTO_PUSH,
        "reason": result.get("message", ""),
        "targets": result.get("targets", []),
    }
    _write_json(path.with_suffix(".meta.json"), meta)
    print(f"[검수 완료 초안 발행] {result.get('message', '')}")
    return {
        "ok": bool(result.get("ok")),
        "held": _has_publish_destination_conflict(result),
        "reason": result.get("message", ""),
        "publish": result,
        "path": str(path),
        "title": meta.get("title", ""),
    }


def _destination_paths(target: dict, article: Path, topic: str) -> list[str]:
    category = _CATEGORY_DIR.get(topic, topic)
    posts = Path(target["posts_dir"])
    if target.get("category_subdirs"):
        posts = posts / category
    paths = [str(posts / article.name).replace("\\", "/")]
    if target.get("en_posts_dir"):
        english = Path(target["en_posts_dir"])
        if target.get("category_subdirs"):
            english = english / category
        paths.append(str(english / article.name).replace("\\", "/"))
    return paths


def _remote_matches(target: dict, article: Path, topic: str, *, refresh: bool = False) -> bool:
    repo = Path(target["repo_path"]).expanduser()
    if not (repo / ".git").exists():
        return False
    branch = str(target.get("branch") or "main")
    if refresh:
        subprocess.run(
            ["git", "fetch", "origin", branch],
            cwd=str(repo), capture_output=True, text=True, timeout=90,
        )
    paths = _destination_paths(target, article, topic)
    sources = [article, _english_path(article)] if target.get("en_posts_dir") else [article]
    if any(not source.is_file() for source in sources):
        return False
    for relative, local_path in zip(paths, sources):
        shown = subprocess.run(
            ["git", "show", f"origin/{branch}:{relative}"],
            cwd=str(repo), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=45,
        )
        if shown.returncode != 0:
            return False
        try:
            from verify.mdx import normalize_mdx_text
            expected, _ = normalize_mdx_text(local_path.read_text(encoding="utf-8"))
            remote, _ = normalize_mdx_text(shown.stdout)
        except (OSError, UnicodeError):
            return False
        prefix = str(target.get("image_url_prefix") or "/blogs")
        if prefix != "/blogs":
            expected = expected.replace("/blogs/", prefix.rstrip("/") + "/")
        if expected.strip() != remote.strip():
            return False
    return True


def _publish_unconfirmed_targets(
    article: Path,
    *,
    title: str,
    content_type: str,
    image_files: list | None,
    meta: dict,
) -> dict:
    """Publish only to targets not already confirmed on their current remote branch.

    A target that succeeded during a previous partial run is rechecked against origin.
    If the exact article is still present there, it is retained as successful and is
    not pushed again. If the remote content changed or disappeared, that target becomes
    eligible for publication again. Conflicting different content remains a failure;
    it is never overwritten automatically.
    """
    from publish.git_publish import publish_note

    previous_publication = meta.get("publication")
    previous_targets = (
        previous_publication.get("targets", [])
        if isinstance(previous_publication, dict) else []
    )
    previous_by_name = {
        str(item.get("target")): item
        for item in previous_targets
        if isinstance(item, dict) and item.get("target")
    }

    confirmed: set[str] = set()
    for target in PUBLISH_TARGETS:
        name = str(target.get("name") or "")
        previous = previous_by_name.get(name)
        if not name or not previous or not previous.get("ok"):
            continue
        try:
            still_matches = _remote_matches(target, article, content_type, refresh=False)
        except (OSError, subprocess.SubprocessError):
            still_matches = False
        if still_matches:
            confirmed.add(name)

    pending_names = [
        str(target["name"])
        for target in PUBLISH_TARGETS
        if str(target.get("name") or "") not in confirmed
    ]

    if pending_names:
        current_result = publish_note(
            article,
            title=title,
            content_type=content_type,
            image_files=image_files,
            overwrite_existing=False,
            target_names=pending_names,
        )
    else:
        current_result = {
            "ok": True,
            "committed": False,
            "pushed": False,
            "targets": [],
            "message": "모든 발행 대상에서 현재 게시글을 확인했습니다.",
        }

    current_by_name = {
        str(item.get("target")): item
        for item in current_result.get("targets", [])
        if isinstance(item, dict) and item.get("target")
    }

    merged_targets = []
    messages = []
    for target in PUBLISH_TARGETS:
        name = str(target.get("name") or "")
        if name in confirmed:
            old = previous_by_name[name]
            item = {
                **old,
                "target": name,
                "ok": True,
                "stage": "이전 발행 확인",
                "message": f"{name}: 이전 실행에서 원격 게시글 일치를 확인해 재발행을 건너뛰었습니다.",
            }
        else:
            item = current_by_name.get(name) or {
                "target": name,
                "ok": False,
                "committed": False,
                "pushed": False,
                "stage": "발행 결과 확인",
                "message": f"{name}: 이번 발행 시도에서 결과를 받지 못했습니다.",
            }
        merged_targets.append(item)
        messages.append(str(item.get("message") or f"{name}: 결과 메시지 없음"))

    all_succeeded = bool(merged_targets) and all(item.get("ok") for item in merged_targets)
    return {
        **current_result,
        "ok": all_succeeded,
        "committed": any(item.get("committed") for item in merged_targets),
        "pushed": any(item.get("pushed") for item in merged_targets),
        "targets": merged_targets,
        "attempted_targets": pending_names,
        "skipped_confirmed_targets": sorted(confirmed),
        "message": "\n".join(messages),
    }


def _already_published_everywhere(article: Path, topic: str, *, refresh: bool = False) -> bool:
    if not PUBLISH_TARGETS:
        return False
    return all(_remote_matches(target, article, topic, refresh=refresh) for target in PUBLISH_TARGETS)


def _refresh_publish_remotes() -> list[str]:
    """Fetch each configured target once, not once per local article."""
    errors = []
    for target in PUBLISH_TARGETS:
        repo = Path(target["repo_path"]).expanduser()
        if not (repo / ".git").exists():
            errors.append(f"{target.get('name', repo.name)}: Git 저장소가 아닙니다.")
            continue
        branch = str(target.get("branch") or "main")
        try:
            result = subprocess.run(
                ["git", "fetch", "origin", branch],
                cwd=str(repo), capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=90,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"{target.get('name', repo.name)}: {type(exc).__name__}: {exc}")
            continue
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()[:300]
            errors.append(f"{target.get('name', repo.name)}: 원격 새로고침 실패: {detail}")
    return errors


def scan_backlog(
    *,
    mode: str = "all",
    refresh_remotes: bool = False,
    retry_attempted: bool = False,
) -> list[dict]:
    """Return eligible local drafts in oldest-first order; no files are changed."""
    remote_snapshot_valid = True
    if refresh_remotes and mode in {"all", "publish"}:
        refresh_errors = _refresh_publish_remotes()
        for error in refresh_errors:
            print(f"[백로그 원격 검사 경고] {error}")
        # A stale origin/<branch> ref must never be used to conclude that a post
        # is already published when the current fetch failed.
        remote_snapshot_valid = not refresh_errors
    root = Path(OUTPUT_DIR).expanduser().resolve()
    rows = []
    for topic, module in TOPICS.items():
        directory = root / topic
        if not directory.is_dir():
            continue
        spec = getattr(module, "SPEC", None)
        if spec is None:
            continue
        for path in directory.glob("*.mdx"):
            if not path.is_file() or path.is_symlink():
                continue
            meta_path = path.with_suffix(".meta.json")
            meta = _read_json(meta_path) if meta_path.is_file() else None
            if not meta or meta.get("content_type") not in {topic, "paper" if topic == "paper-review" else topic}:
                continue
            if not isinstance(meta.get("review_passed"), bool):
                continue
            publication = meta.get("publication") if isinstance(meta.get("publication"), dict) else {}
            pub_status = str(publication.get("status") or "")
            if pub_status in {"held_for_permission", "skipped_no_publish"}:
                continue
            if mode == "translate":
                if meta.get("review_passed") is not True or not _translation_required():
                    continue
                if _translation_is_ready(path, meta):
                    continue
            elif mode == "publish":
                if meta.get("review_passed") is not True:
                    continue
                if not _translation_is_ready(path, meta):
                    continue

            if mode != "translate" and remote_snapshot_valid and _already_published_everywhere(
                path, topic, refresh=False
            ):
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                mtime = float("inf")
            maintenance_state = meta.get("backlog_maintenance") if isinstance(meta.get("backlog_maintenance"), dict) else {}
            try:
                attempt_count = max(0, int(maintenance_state.get("attempt_count", 0)))
            except (TypeError, ValueError):
                attempt_count = 0
            last_outcome = str(maintenance_state.get("last_outcome") or "")
            if retry_attempted and (
                attempt_count < 1 or last_outcome not in {"failed", "held"}
            ):
                continue
            last_attempt = str(maintenance_state.get("last_attempt_at") or "")
            try:
                last_attempt_epoch = datetime.fromisoformat(last_attempt.replace("Z", "+00:00")).timestamp() if last_attempt else 0.0
                previous_hash = str(maintenance_state.get("last_attempt_file_sha256") or "")
                current_hash = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
                if previous_hash and previous_hash != current_hash:
                    # A manually or externally edited draft becomes eligible before
                    # untouched drafts, even if it was attempted in an older run.
                    last_attempt_epoch = 0.0
            except (ValueError, OSError):
                last_attempt_epoch = 0.0
            rows.append({
                "topic": topic,
                "path": path,
                "meta_path": meta_path,
                "meta": meta,
                "spec": spec,
                "mtime": mtime,
                "last_attempt_epoch": last_attempt_epoch,
                "attempt_count": attempt_count,
                "last_outcome": last_outcome,
                "status": pub_status or ("review_passed" if meta.get("review_passed") else "review_failed"),
            })
    # Default mode spreads work across untouched and previously attempted drafts.
    # Explicit retry mode filters to previously failed/held items only.
    rows.sort(key=lambda row: (row["last_attempt_epoch"], row["mtime"], str(row["path"]).casefold()))
    return rows


def run_backlog_maintenance(
    *,
    mode: str = "all",
    limit: int | None = None,
    refresh_remotes: bool = True,
    retry_attempted: bool = False,
) -> dict:
    """Run English-only recovery or full source-backed review/repair/publication."""
    if mode not in {"translate", "publish", "all"}:
        raise ValueError("mode는 'translate', 'publish', 'all' 중 하나여야 합니다.")
    if not PUBLISH_TARGETS:
        return {"ok": False, "processed": 0, "reason": "PUBLISH_TARGETS가 비어 있습니다.", "items": []}
    if mode in {"publish", "all"} and not AUTO_PUSH:
        return {
            "ok": False,
            "processed": 0,
            "reason": "AUTO_PUSH=false라 원격 자동 발행을 수행할 수 없습니다. 일일 자동 발행은 AUTO_PUSH=true가 필요합니다.",
            "items": [],
        }
    if limit is None:
        limit = BACKLOG_MAX_PER_RUN
    limit = max(1, int(limit))

    rows = scan_backlog(
        mode=mode,
        refresh_remotes=refresh_remotes,
        retry_attempted=retry_attempted,
    )
    selected = rows[:limit]
    results = []
    for index, row in enumerate(selected, 1):
        path, meta, spec = row["path"], row["meta"], row["spec"]
        print(f"\n[백로그 {index}/{len(selected)}] [{row['topic']}] {meta.get('title') or path.name}")
        try:
            if mode == "translate":
                result = _translate_article(path, meta, spec)
            elif mode == "publish":
                result = _publish_reviewed_article(path, meta, spec)
            else:
                result = _review_and_publish(path, meta, spec)
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            result = {"ok": False, "reason": f"{type(exc).__name__}: {str(exc)[:500]}"}
        # The review/translation/publisher may already have changed metadata.
        # Reload before recording scheduling state so those updates are not lost.
        latest_meta = _read_json(row["meta_path"]) or dict(meta)
        maintenance_state = latest_meta.get("backlog_maintenance")
        if not isinstance(maintenance_state, dict):
            maintenance_state = {}
        try:
            previous_attempt_count = max(0, int(maintenance_state.get("attempt_count", 0)))
        except (TypeError, ValueError):
            previous_attempt_count = 0
        try:
            current_file_hash = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
        except OSError:
            current_file_hash = ""
        maintenance_state.update({
            "attempt_count": previous_attempt_count + 1,
            "last_attempt_at": _now(),
            "last_attempt_file_sha256": current_file_hash,
            "last_outcome": "success" if result.get("ok") else ("held" if result.get("held") else "failed"),
            "last_reason": str(result.get("reason") or "")[:1000],
        })
        latest_meta["backlog_maintenance"] = maintenance_state
        _write_json(row["meta_path"], latest_meta)

        results.append({
            "topic": row["topic"],
            "path": str(path),
            "title": latest_meta.get("title", meta.get("title", "")),
            "ok": bool(result.get("ok")),
            "held": bool(result.get("held")),
            "reason": str(result.get("reason") or ""),
            "attempt_count": maintenance_state["attempt_count"],
        })
        print(f"[백로그] {'완료' if result.get('ok') else '보류/실패'}: {result.get('reason') or path}")

    completed = sum(1 for item in results if item["ok"])
    held = sum(1 for item in results if item["held"])
    report = {
        "generated_at": _now(),
        "mode": mode,
        "retry_attempted": retry_attempted,
        "selected": len(selected),
        "remaining": max(0, len(rows) - len(selected)),
        "completed": completed,
        "held": held,
        "failed": len(results) - completed - held,
        "items": results,
    }
    report_dir = Path(OUTPUT_DIR) / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"backlog_{datetime.now():%Y%m%d_%H%M%S}.json"
    _write_json(report_path, report)
    _write_json(report_dir / "backlog_latest.json", report)
    mode_label = {
        "translate": "영문 번역만",
        "publish": "검수 완료 초안 발행만",
        "all": "누적 초안 재검수·번역·발행",
    }.get(mode, mode)
    if retry_attempted:
        mode_label += " (이전 실패/보류 초안만)"
    print(
        f"\n[백로그 결과: {mode_label}] 처리 {len(results)}건 | 완료 {completed}건 | "
        f"권한/근거/경로 보류 {held}건 | 실패 {report['failed']}건 | 남은 후보 {report['remaining']}건"
    )
    print(f"[백로그 보고서] {report_path}")
    return {**report, "ok": report["failed"] == 0 and report["held"] == 0, "report_path": str(report_path)}
