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

_HINT_LABEL_RE = re.compile(
    r"(?im)^\s*(?:>\s*)?(?:[-*+]\s*)?(?:#{1,6}\s*)?(?:\*\*)?(?:힌트\s*\d+|hint\s*\d+)(?:\*\*)?\s*:?.*$"
)
_HINT_DETAILS_RE = re.compile(
    r"(?is)<\s*details\b(?:(?!</?details\b).){0,800}?(?:<\s*summary\b[^>]*>\s*(?:힌트|hint)\s*\d+)"
)
_SPOILER_TAG_RE = re.compile(r"<\s*/?\s*Spoiler\b", re.IGNORECASE)


def _paragraph_prose(value: str) -> str:
    html_comment_open = chr(60) + "!--"
    html_comment_close = "--" + chr(62)
    prose = re.sub(r"\{/\*[\s\S]*?\*/\}", " ", value or "")
    prose = re.sub(re.escape(html_comment_open) + r"[\s\S]*?" + re.escape(html_comment_close), " ", prose)
    prose = _INLINE_CODE_RE.sub(" ", prose)
    prose = _URL_RE.sub(" ", prose)
    prose = _TAG_RE.sub(" ", prose)
    prose = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", prose)
    prose = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", prose)
    return " ".join(prose.split())


def _is_structural_block(value: str) -> bool:
    html_comment_open = chr(60) + "!--"
    return bool(re.match(
        r"(?s)^\s*(?:#{1,6}\s|>\s|[-*+]\s|\d+[.)]\s|\||<|---|\x60{3,}|\{/\*)",
        value or "",
    )) or (value or "").lstrip().startswith(html_comment_open)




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

        # Hints are intentionally unsupported because both publishing renderers
        # do not share a reliable collapsible hint component.
        if _HINT_LABEL_RE.search(visible_prose) or _HINT_DETAILS_RE.search(prose):
            issues.append(
                f"'{section}' 섹션에 힌트 블록이 있습니다. 힌트 1/2 또는 details 힌트를 제거하고 "
                "'접근 방법'의 짧은 설명으로 통합할 것."
            )
        if _SPOILER_TAG_RE.search(prose):
            issues.append(
                f"'{section}' 섹션에 공통 렌더러에서 지원하지 않는 Spoiler 컴포넌트가 있습니다. "
                "힌트 접기 UI를 만들지 말고 핵심 관찰을 본문에 통합할 것."
            )

        for index, paragraph in enumerate(re.split(r"\n\s*\n", prose), 1):
            if _is_structural_block(paragraph):
                continue
            paragraph_text = _paragraph_prose(paragraph)
            if not paragraph_text:
                continue
            korean = bool(re.search(r"[가-힣]", paragraph_text))
            words = re.findall(r"\b[\w'-]+\b", paragraph_text)
            sentence_count = len(re.findall(r"[.!?。](?=\s|$)", paragraph_text))
            if korean:
                too_long = len(paragraph_text) > 360 or (
                    sentence_count >= 4 and len(paragraph_text) > 240
                )
                size_label = f"{len(paragraph_text)}자"
            else:
                too_long = len(words) > 85 or (
                    sentence_count >= 4 and len(words) > 58
                )
                size_label = f"{len(words)}단어"
            if too_long:
                issues.append(
                    f"'{section}' 섹션의 {index}번째 문단이 깁니다({size_label}, {sentence_count}문장). "
                    "핵심 주장 하나를 중심으로 1~3문장 단락으로 나누고, 이유·절차·예외는 빈 줄로 구분할 것."
                )
                if len(issues) >= 8:
                    return issues[:8]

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

