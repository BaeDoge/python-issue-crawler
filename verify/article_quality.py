"""Deterministic editorial checks for generated Markdown/MDX articles."""

from __future__ import annotations

import re

from verify.code_blocks import mask_fenced_code_blocks


_INLINE_CODE_RE = re.compile(r"(?<!\x60)\x60+[^\x60\n]*?\x60+(?!\x60)")
_URL_RE = re.compile(r"https?://\S+")
_TAG_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9._:-]*)(?:\s+[^<>]*?)?\s*/?>")
_SOURCE_LABEL_RE = re.compile(
    r"(?im)^\s*(?:\*\*|__)\s*(?:출처(?:\s*및\s*참고(?:\s*자료|\s*문헌))?|참고(?:\s*자료|문헌)|sources|references)\s*(?:\*\*|__)\s*:?\s*$"
)
_TASK_CHECKBOX_RE = re.compile(r"(?m)^\s{0,3}(?:[-*+]|(?:\d+[.)]))\s+\[\s\]\s+")
_STRAY_FRAGMENT_RE = re.compile(r"(?m)^\s*i\s*$")


def _paragraph_key(value: str) -> str:
    prose = re.sub(r"\{/\*[\s\S]*?\*/\}", " ", value or "")
    prose = re.sub(r"<!--[\s\S]*?-->", " ", prose)
    prose = _INLINE_CODE_RE.sub(" ", prose)
    prose = _URL_RE.sub(" ", prose)
    prose = _TAG_RE.sub(" ", prose)
    prose = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", prose)
    prose = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", prose)
    prose = re.sub(r"(?m)^\s{0,3}(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)", "", prose)
    prose = re.sub(r"[*_~>#\x60|]", " ", prose)
    prose = re.sub(r"[^\w가-힣]+", " ", prose.casefold())
    return " ".join(prose.split())


def validate_korean_polite_style(value: str) -> list[str]:
    """Reject Korean plain-style sentence endings in generated article prose."""
    prose = mask_fenced_code_blocks(value or "")
    prose = re.sub(r"\{\/\*[\s\S]*?\*\/\}", " ", prose)
    prose = re.sub(r"<!--.*?-->", " ", prose, flags=re.DOTALL)
    prose = _INLINE_CODE_RE.sub(" ", prose)
    prose = _URL_RE.sub(" ", prose)
    prose = _TAG_RE.sub(" ", prose)
    prose = re.sub(r"(?m)^\s{0,3}(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)", "", prose)

    # '-습니다/-입니다' ends in '니다' and is intentionally excluded.
    plain_ending = re.compile(r"(?<!니)다\s*[.!?。]?$")
    issues = []
    sentences = re.split(r"(?<=[.!?。])\s+|\n+", prose)
    for sentence in sentences:
        cleaned = sentence.strip().strip("*_~")
        if cleaned and plain_ending.search(cleaned):
            issues.append(
                "한국어 문체가 존댓말로 통일되지 않았습니다. "
                f"문장 끝을 '-습니다/-입니다'체로 수정할 것: …{cleaned[-70:]}"
            )
            if len(issues) >= 8:
                break
    return issues


def validate_article_prose(sections: dict[str, str]) -> list[str]:
    """Reject exact repeated substantial prose paragraphs across sections."""
    seen: dict[str, tuple[str, int]] = {}
    issues: list[str] = []

    for section, content in (sections or {}).items():
        prose = mask_fenced_code_blocks(content or "")
        visible_prose = re.sub(r"\{/\*[\s\S]*?\*/\}", " ", prose)
        visible_prose = re.sub(r"<!--.*?-->", " ", visible_prose, flags=re.DOTALL)
        visible_prose = _INLINE_CODE_RE.sub(" ", visible_prose)

        if _TASK_CHECKBOX_RE.search(visible_prose):
            issues.append(
                f"'{section}' 섹션에 미완성 Markdown 체크박스가 남아 있습니다. "
                "체크리스트 컴포넌트로 의도해 작성하거나 일반 문장/목록으로 바꿀 것."
            )
        if _STRAY_FRAGMENT_RE.search(visible_prose):
            issues.append(
                f"'{section}' 섹션에 단독 문자 'i'가 있습니다. "
                "번역·복사 과정에서 남은 불완전한 문장을 확인할 것."
            )
        if "\ufffd" in visible_prose:
            issues.append(
                f"'{section}' 섹션에 깨진 문자(�)가 있습니다. 원문 인코딩과 번역 결과를 확인할 것."
            )

        if _SOURCE_LABEL_RE.search(prose):
            issues.append(
                f"'{section}' 섹션 안에 별도 출처 목록 제목이 있습니다. "
                "출처는 발행기가 자동으로 추가하므로 본문 안의 수동 출처 제목과 목록을 제거할 것."
            )
        for index, paragraph in enumerate(re.split(r"\n\s*\n", prose), 1):
            key = _paragraph_key(paragraph)
            if len(key) < 100 or len(key.split()) < 12:
                continue
            previous = seen.get(key)
            if previous:
                old_section, old_index = previous
                issues.append(
                    f"본문의 긴 설명 문단이 반복됩니다: '{old_section}' 섹션 {old_index}번째 문단과 "
                    f"'{section}' 섹션 {index}번째 문단을 하나로 통합하거나 서로 다른 정보를 제공할 것."
                )
            else:
                seen[key] = (section, index)

    return issues[:8]

_MARKDOWN_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)", re.IGNORECASE)
_REFERENCE_IMAGE_RE = re.compile(r"!\[[^\]]*\]\[[^\]]*\]", re.IGNORECASE)
_HTML_IMAGE_RE = re.compile(r"<\s*img\b", re.IGNORECASE)
_UNVERIFIED_IMAGE_COMPONENT_RE = re.compile(
    r"<\s*(?:Figure|Media|Image|ImageGrid)\b[^>]*(?:\bsrc\s*=|\bimages\s*=)",
    re.IGNORECASE,
)


def validate_unreviewed_images(text: str) -> list[str]:
    """
    Reject image embeds authored directly by the LLM.
    The renderer may add images only through the separate, vision-approved asset path.
    """
    prose = mask_fenced_code_blocks(text or "")
    prose = re.sub(r"\{/\*.*?\*/\}", " ", prose, flags=re.DOTALL)
    prose = re.sub(r"<!--.*?-->", " ", prose, flags=re.DOTALL)
    prose = _INLINE_CODE_RE.sub(" ", prose)
    issues = []
    if _MARKDOWN_IMAGE_RE.search(prose) or _REFERENCE_IMAGE_RE.search(prose):
        issues.append(
            "본문에 검수되지 않은 Markdown 이미지가 있습니다. 이미지는 시스템의 비전 검수를 통과한 원본 자료만 렌더러가 삽입합니다. "
            "이미지 문법을 제거하고 필요한 설명은 코드·표·flow 블록으로 표현할 것."
        )
    if _HTML_IMAGE_RE.search(prose) or _UNVERIFIED_IMAGE_COMPONENT_RE.search(prose):
        issues.append(
            "본문에 검수되지 않은 HTML/MDX 이미지 요소가 있습니다. 임의의 img, Figure, Media, ImageGrid 삽입을 제거할 것."
        )
    return issues




def _visible_editorial_text(value: str) -> str:
    """Remove non-prose syntax while preserving text inside MDX blocks."""
    prose = mask_fenced_code_blocks(value or "")
    prose = re.sub(r"\{/\*[\s\S]*?\*/\}", " ", prose)
    prose = re.sub(r"<!--[\s\S]*?-->", " ", prose)
    prose = _INLINE_CODE_RE.sub(" ", prose)
    prose = _URL_RE.sub(" ", prose)
    prose = _TAG_RE.sub(" ", prose)
    prose = re.sub(r"\]\((?:<[^>]+>|[^)]+)\)", "]", prose)
    prose = re.sub(r"(?m)^\s{0,3}(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)", "", prose)
    return " ".join(prose.split())


def validate_editorial_readability(sections: dict[str, str]) -> list[str]:
    """Reject list-only sections and unusually long prose paragraphs."""
    issues: list[str] = []

    for section, content in (sections or {}).items():
        source = mask_fenced_code_blocks(content or "")
        source = re.sub(r"\{/\*[\s\S]*?\*/\}", " ", source)
        source = re.sub(r"<!--[\s\S]*?-->", " ", source, flags=re.DOTALL)

        paragraphs = re.split(r"\n\s*\n", source)
        for index, paragraph in enumerate(paragraphs, 1):
            raw = paragraph.strip()
            if not raw or re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", raw):
                continue
            visible = _visible_editorial_text(raw)
            sentence_count = len(re.findall(r"[.!?。](?:\s|$)", visible))
            if len(visible) >= 620 and sentence_count >= 4:
                issues.append(
                    f"'{section}' 섹션 {index}번째 문단이 {len(visible)}자로 너무 깁니다. "
                    "핵심 설명을 유지하면서 2~4문장 단위로 나누고 문단마다 한 가지 논점을 설명할 것."
                )
                if len(issues) >= 8:
                    return issues

        list_source = re.sub(
            r"<Checklist\b[^>]*>[\s\S]*?</Checklist\s*>",
            " ",
            source,
            flags=re.IGNORECASE,
        )
        lines = [line.strip() for line in list_source.splitlines() if line.strip()]
        list_lines = [
            line for line in lines
            if re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", line)
        ]
        if len(list_lines) >= 4:
            list_chars = sum(len(_visible_editorial_text(line)) for line in list_lines)
            all_chars = len(_visible_editorial_text(source))
            prose_chars = max(0, all_chars - list_chars)
            ratio = list_chars / max(1, all_chars)
            if ratio >= 0.72 and prose_chars < 140:
                issues.append(
                    f"'{section}' 섹션이 설명 없이 목록 항목만 나열하고 있습니다. "
                    "목록을 줄이고 각 선택지·단계가 필요한 이유, 작동 원리, 결과를 문단으로 설명할 것."
                )

    return issues[:8]


def validate_algorithm_hints(sections: dict[str, str], *, language: str = "ko") -> list[str]:
    """Require three progressive, non-empty Spoiler hints in the algorithm approach section."""
    approach = (
        (sections or {}).get("접근 방법")
        or (sections or {}).get("Approach")
        or ""
    )
    issues: list[str] = []
    matches = list(re.finditer(
        r"<Spoiler\b([^>]*)>([\s\S]*?)</Spoiler\s*>",
        approach,
        flags=re.IGNORECASE,
    ))
    expected = (
        ["힌트 1", "힌트 2", "풀이 순서"]
        if language.casefold().startswith("ko")
        else ["Hint 1", "Hint 2", "Solution Outline"]
    )
    title_re = re.compile(r"""\btitle\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
    observed: list[str] = []

    for match in matches:
        title_match = title_re.search(match.group(1))
        title = title_match.group(1).strip() if title_match else ""
        observed.append(title)
        visible = _visible_editorial_text(match.group(2))
        if len(visible) < 18:
            issues.append(
                f"접이식 힌트 '{title or '(제목 없음)'}'의 설명이 너무 짧습니다. "
                "정답을 노출하지 않는 구체적인 관찰이나 구현 단계를 작성할 것."
            )
        if chr(96) * 3 in match.group(2):
            issues.append(
                f"접이식 힌트 '{title or '(제목 없음)'}'에 코드가 포함되어 있습니다. "
                "힌트에는 풀이 방향만 설명하고 정답 코드는 풀이 섹션에 둘 것."
            )

    if observed != expected:
        expected_tags = " → ".join(f'<Spoiler title="{title}">' for title in expected)
        issues.append(
            "알고리즘 접근 방법에는 순서대로 "
            + expected_tags
            + "를 배치해야 합니다. 각 힌트는 독립적으로 접고 펼칠 수 있어야 하며 순서를 바꾸지 말 것."
        )
    return issues[:8]
