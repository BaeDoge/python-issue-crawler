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


def validate_article_prose(sections: dict[str, str]) -> list[str]:
    """Reject exact repeated substantial prose paragraphs across sections."""
    seen: dict[str, tuple[str, int]] = {}
    issues: list[str] = []

    for section, content in (sections or {}).items():
        prose = mask_fenced_code_blocks(content or "")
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
