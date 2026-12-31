"""Deterministic editorial checks for generated Markdown/MDX articles."""

from __future__ import annotations

import os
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


READABILITY = {
    "ko": {
        "max_paragraph_chars": 450,
        "max_sentence_chars": 110,
        "min_sentences": 4,
    },
    "en": {
        "max_paragraph_words": 90,
        "max_sentence_words": 40,
        "min_sentences": 4,
    },
}
LEGACY_MAX_PARAGRAPH_CHARS = 620


def _readability_enabled() -> bool:
    return os.getenv("READABILITY_LANGUAGE_AWARE", "true").strip().casefold() not in {
        "0", "false", "no", "off",
    }


def build_plain_text_for_style(
    title: str,
    summary: str,
    sections: dict[str, str],
) -> str:
    """Join real prose with paragraph breaks while excluding fenced code blocks."""
    parts = [title or "", summary or ""]
    parts.extend((content or "") for content in (sections or {}).values())
    return "\n\n".join(
        masked.strip()
        for part in parts
        if (masked := mask_fenced_code_blocks(part)).strip()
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



_EDITORIAL_BOILERPLATE_PATTERNS = {
    "ko": (
        ("형식적인 도움이 되길 바라는 마무리", re.compile(
            r"(?:도움이\s*되셨길\s*바랍니다|도움이\s*되었으면\s*좋겠습니다|도움이\s*되셨으면\s*(?:합니다|좋겠습니다)|도움이\s*되길\s*바랍니다|도움이\s*되기를\s*바랍니다)"
        )),
        ("질문이나 연락을 유도하는 상투 문구", re.compile(
            r"(?:질문|궁금한\s*점)(?:이|은)?\s*있으시면.{0,80}(?:문의|연락|남겨)"
        )),
        ("일반적인 전문가 상담 면책 문구", re.compile(
            r"(?:전문가와\s*상담하시기\s*바랍니다|전문가의\s*조언을\s*구하시기\s*바랍니다|전문가와\s*상의하세요)"
        )),
        ("정보 제공 목적만을 내세우는 면책 문구", re.compile(
            r"(?:정보\s*제공(?:을|만을)?\s*목적(?:으로|으로만)\s*(?:작성|제공)|전문적인\s*조언을\s*대신하지\s*않)"
        )),
        ("문제 해결을 기원하는 형식적인 마무리", re.compile(
            r"(?:문제가|오류가)\s*잘\s*해결되(?:길|기를)\s*바랍니다"
        )),
    ),
    "en": (
        ("formulaic closing", re.compile(
            r"\b(?:i\s+hope\s+this\s+helps|hope\s+this\s+helps|thanks\s+for\s+reading)\b",
            re.IGNORECASE,
        )),
        ("reader contact invitation", re.compile(
            r"\b(?:please\s+)?feel\s+free\s+to\s+(?:reach\s+out|contact\s+me|ask)|"
            r"if\s+you\s+have\s+(?:any\s+)?questions.{0,100}(?:contact|reach\s+out|let\s+me\s+know)\b",
            re.IGNORECASE,
        )),
        ("professional-advice disclaimer", re.compile(
            r"\b(?:consult|seek\s+advice\s+from)\s+(?:a\s+|an\s+)?(?:qualified\s+)?(?:professional|expert)\b|"
            r"for\s+informational\s+purposes\s+only|not\s+a\s+substitute\s+for\s+professional\s+advice",
            re.IGNORECASE,
        )),
    ),
}

_AUTHOR_FACING_META_PATTERNS = {
    "ko": (
        ("논문 전문이나 원문을 추가 확인하라는 작성자 메타 문구", re.compile(
            r"(?:현재\s*확인한|이\s*리뷰에서\s*확인한|본\s*분석은|본\s*리뷰는|이\s*리뷰는|"
            r"현재\s*제공된\s*자료|제공된\s*참고\s*자료|요약\s*자료만으로|논문\s*초록만으로|초록만으로는|"
            r"자료\s*범위.{0,20}).{0,400}"
            r"(?:논문\s*(?:전문|본문|원문)|논문\s*전체|본문과\s*부록|추가\s*자료).{0,120}"
            r"(?:확인해야|확인할\s*필요가|확인이\s*필요|추가로\s*확인|검토해야|살펴봐야|대조해야|확인|검토|살펴)",
            re.IGNORECASE,
        )),
        ("자료 부족을 말한 뒤 작성자에게 원문 확인을 요구하는 문구", re.compile(
            r"(?:현재|제공된|공개된|확인한)\s*(?:자료|요약|초록).{0,120}"
            r"(?:따라서|그러므로|재현하려면|구현하려면).{0,140}"
            r"(?:논문|원문|전문|본문|부록).{0,80}(?:확인|검토|살펴)",
            re.IGNORECASE,
        )),
        ("초록의 정보 부족을 재현 지시로 연결하는 문구", re.compile(
            r"(?:초록만으로는|공개\s*초록에는|요약\s*자료에는).{0,140}"
            r"(?:세부\s*사항|세부\s*정보|실험\s*설정|상세\s*정보).{0,100}"
            r"(?:부족|제시되어\s*있지|포함되어\s*있지|드러나\s*있지).{0,120}"
            r"(?:따라서|그러므로|하므로|때문에|재현을\s*위해|재현하려면|유효성을\s*입증하려면).{0,140}"
            r"(?:실제\s*코드.{0,60}재현|재현\s*과정을\s*거쳐야|논문\s*전문.{0,40}확인|추가로\s*확인)",
            re.IGNORECASE,
        )),
    ),
    "en": (
        ("instruction to check the full paper or source material", re.compile(
            r"(?:this\s+review|this\s+analysis|the\s+provided\s+materials|the\s+available\s+abstract|"
            r"based\s+on\s+the\s+abstract|the\s+source\s+material\s+available).{0,350}"
            r"(?:full\s+paper|full\s+text|main\s+text|original\s+paper|appendix).{0,120}"
            r"(?:must|need\s+to|needs\s+to|should).{0,70}(?:check|review|verify|consult|inspect)"
            r"|(?:this\s+review|this\s+analysis).{0,250}"
            r"(?:to\s+reproduce|for\s+reproducibility|to\s+assess).{0,120}"
            r"(?:full\s+paper|full\s+text|appendix).{0,100}(?:check|review|verify|consult)"
            r"|(?:the\s+abstract|abstract\s+alone|available\s+abstract).{0,150}"
            r"(?:does\s+not|doesn't|lacks|omits|is\s+missing).{0,130}"
            r"(?:therefore|thus|to\s+reproduce|for\s+reproducibility).{0,140}"
            r"(?:full\s+paper|full\s+text|actual\s+code|reproduce\s+the\s+experiment).{0,100}"
            r"(?:should|must|need\s+to|needs\s+to|requires).{0,80}(?:review|check|reproduce|verify)",
            re.IGNORECASE,
        )),
    ),
}

_SOURCE_NARRATION_PATTERNS = {
    "ko": re.compile(
        r"(?:원문|질문|답변|이슈)\s*(?:에서|에)\s*(?:보고된|언급된|기록된|제시된)|"
        r"원문에서\s*(?:보고한|언급한|기록한)|질문에서는|답변에서는",
        re.IGNORECASE,
    ),
    "en": re.compile(
        r"(?:the original (?:post|question|issue)|the question|the answer)\s+(?:reports?|mentions?|records?|shows?)",
        re.IGNORECASE,
    ),
}

_AUTHOR_FACING_SECTION_PATTERNS = {
    "ko": re.compile(
        r"^(?:초록만으로는\s*알\s*수\s*없는\s*점|"
        r"재현을\s*위한\s*필요\s*정보(?:\s*\([^)]*확인해야[^)]*\))?|"
        r"재현에\s*필요한\s*추가\s*정보|논문\s*전문에서\s*확인할\s*사항)$",
        re.IGNORECASE,
    ),
    "en": re.compile(
        r"^(?:what\s+the\s+abstract\s+does\s+not\s+tell\s+us|"
        r"details\s+to\s+verify\s+in\s+the\s+full\s+paper)$",
        re.IGNORECASE,
    ),
}


def validate_opensource_introduction(sections: dict[str, str], *, language: str = "ko") -> list[str]:
    """Require the first sentence to state both project type and purpose."""
    normalized_language = "en" if str(language).casefold().startswith("en") else "ko"
    intro = (
        (sections or {}).get("한눈에 보는 프로젝트와 해결하려는 문제")
        or (sections or {}).get("Project at a Glance and the Problem It Solves")
        or ""
    )
    prose = _visible_editorial_text(intro)
    first_sentence = re.split(r"(?<=[.!?。])\s+", prose, maxsplit=1)[0].strip()
    if not first_sentence:
        return ["오픈소스 소개 첫 문장이 비어 있습니다. 프로젝트의 목적과 종류를 먼저 설명할 것."]
    if normalized_language == "ko":
        type_pattern = re.compile(r"(도구|플랫폼|서비스|애플리케이션|웹\s*앱|라이브러리|프레임워크|컬렉션|아카이브|런타임|엔진|빌더|제작기|모노레포|프로젝트)")
        purpose_pattern = re.compile(r"(만들|제작|생성|관리|검색|수집|변환|실행|분석|시각화|학습|배포|구축|자동화|렌더링|패킹|편집|처리|제공|지원|돕|묶|포장|구성)")
        negative_start = re.search(r"(?:아닙니다|아니며|아니라|아닌\s)", first_sentence)
    else:
        type_pattern = re.compile(r"\b(tool|platform|service|application|app|library|framework|collection|archive|runtime|engine|builder|monorepo|project)\b", re.IGNORECASE)
        purpose_pattern = re.compile(r"\b(build|create|generate|manage|search|collect|convert|run|analy[sz]e|visuali[sz]e|learn|deploy|automate|render|pack|package|bundle|edit|process|provide|support|help|index)\b", re.IGNORECASE)
        negative_start = re.search(r"\b(?:is|are) not\b|\bnot a\b", first_sentence, re.IGNORECASE)
    if negative_start or not type_pattern.search(first_sentence) or not purpose_pattern.search(first_sentence):
        return [
            "오픈소스 소개 첫 문장에서 프로젝트 종류와 목적을 함께 파악하기 어렵습니다. "
            "'무엇을 위해 만든 어떤 도구/서비스/라이브러리인지'를 긍정적인 문장으로 먼저 설명할 것."
        ]
    return []


def _editorial_boilerplate_issues(section: str, content: str, *, language: str) -> list[str]:
    """Reject formulaic filler and author-facing source-check instructions while preserving reader guidance."""
    visible = _visible_editorial_text(content or "")
    combined = _visible_editorial_text(f"{section}\n{content or ''}")
    issues = []
    if _AUTHOR_FACING_SECTION_PATTERNS.get(language, re.compile(r"(?!x)x")).search(section.strip()):
        issues.append(
            f"'{section}' 섹션 제목은 자료 수집·작성 과정에 대한 내부 메모입니다. "
            "해당 섹션을 삭제하고 독자가 읽을 수 있는 분석 내용만 남길 것."
        )
    if section.strip() in {"현상", "Symptom"}:
        narration = _SOURCE_NARRATION_PATTERNS.get(language)
        if narration and narration.search(visible):
            issues.append(
                f"'{section}' 섹션에 출처를 제3자 시점으로 중계하는 문구가 있습니다. "
                "'원문에서 보고된 로그' 대신 'nginx 로그에는 ...가 기록됩니다'처럼 문제 상황을 직접 설명할 것."
            )
    for label, pattern in _AUTHOR_FACING_META_PATTERNS.get(language, ()):
        match = pattern.search(combined)
        if match:
            excerpt = " ".join(match.group(0).split())[:110]
            issues.append(
                f"'{section}' 섹션에 작성자에게 원문·추가 자료 확인을 요구하는 메타 문구({label})가 있습니다: "
                f"'{excerpt}'. 확인된 사실만 서술하고 확인 요청 문장은 삭제할 것."
            )
    for label, pattern in _EDITORIAL_BOILERPLATE_PATTERNS.get(language, ()):
        match = pattern.search(visible)
        if match:
            excerpt = " ".join(match.group(0).split())[:90]
            issues.append(
                f"'{section}' 섹션에 상투적인 면책·마무리 문구({label})가 있습니다: "
                f"'{excerpt}'. 일반적인 맺음말은 삭제하고 기술적 사실이나 구체적인 조치만 남길 것."
            )
    return issues

def _split_prose_sentences(value: str) -> list[str]:
    return [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?。])\s+", value or "")
        if sentence.strip()
    ]


def _paragraph_readability_issues(
    section: str,
    index: int,
    visible: str,
    *,
    language: str,
    enabled: bool,
) -> list[str]:
    rules = READABILITY.get(language, READABILITY["ko"])
    sentences = _split_prose_sentences(visible)
    minimum_sentences = int(rules["min_sentences"])
    issues: list[str] = []

    if not enabled:
        if len(visible) >= LEGACY_MAX_PARAGRAPH_CHARS and len(sentences) >= minimum_sentences:
            issues.append(
                f"'{section}' 섹션 {index}번째 문단이 {len(visible)}자로 너무 깁니다. "
                "핵심 설명을 유지하면서 2~4문장 단위로 나누고 문단마다 한 가지 논점을 설명할 것."
            )
        return issues

    if language == "en":
        word_count = len(visible.split())
        max_words = int(rules["max_paragraph_words"])
        if word_count > max_words:
            issues.append(
                f"'{section}' 섹션 {index}번째 영문 문단이 {word_count}단어로 너무 깁니다 "
                f"(문단 기준: {max_words}단어 초과). "
                "기존 정보와 문장 순서를 유지하면서 자연스러운 문장 경계에서 문단을 나눌 것."
            )
        max_sentence_words = int(rules["max_sentence_words"])
        for sentence_index, sentence in enumerate(sentences, 1):
            sentence_words = len(sentence.split())
            if sentence_words > max_sentence_words:
                excerpt = sentence.strip()
                if len(excerpt) > 180:
                    excerpt = excerpt[:177].rstrip() + "..."
                issues.append(
                    f"'{section}' 섹션 {index}번째 문단의 {sentence_index}번째 영문 문장이 "
                    f"{sentence_words}단어로 너무 깁니다(문장 기준: {max_sentence_words}단어). "
                    f"검사 대상 문장: \"{excerpt}\". 문장 의미를 유지하며 자연스러운 경계에서 나눌 것."
                )
                if len(issues) >= 4:
                    break
        return issues

    paragraph_chars = len(visible)
    max_chars = int(rules["max_paragraph_chars"])
    if paragraph_chars > max_chars and len(sentences) >= minimum_sentences:
        issues.append(
            f"'{section}' 섹션 {index}번째 한국어 문단이 {paragraph_chars}자로 너무 깁니다 "
            f"(기준: {minimum_sentences}문장 이상일 때 {max_chars}자 초과). "
            "핵심 설명을 유지하면서 2~4문장 단위로 나누고 문단마다 한 가지 논점을 설명할 것."
        )
    max_sentence_chars = int(rules["max_sentence_chars"])
    for sentence_index, sentence in enumerate(sentences, 1):
        sentence_chars = len(sentence)
        if sentence_chars > max_sentence_chars:
            excerpt = sentence.strip()
            if len(excerpt) > 180:
                excerpt = excerpt[:177].rstrip() + "..."
            issues.append(
                f"'{section}' 섹션 {index}번째 문단의 {sentence_index}번째 한국어 문장이 "
                f"{sentence_chars}자로 너무 깁니다(문장 기준: {max_sentence_chars}자). "
                f"검사 대상 문장: \"{excerpt}\". 한 문장에 여러 논점을 넣지 말고 자연스럽게 나눌 것."
            )
            if len(issues) >= 4:
                break
    return issues


def validate_editorial_readability(
    sections: dict[str, str],
    *,
    language: str = "ko",
) -> list[str]:
    """Reject language-specific long prose and list-only sections."""
    normalized_language = "en" if str(language).casefold().startswith("en") else "ko"
    enabled = _readability_enabled()
    issues: list[str] = []

    for section, content in (sections or {}).items():
        issues.extend(_editorial_boilerplate_issues(
            section,
            content or "",
            language=normalized_language,
        ))
        if len(issues) >= 8:
            return issues[:8]

        source = mask_fenced_code_blocks(content or "")
        source = re.sub(r"\{/\*[\s\S]*?\*/\}", " ", source)
        source = re.sub(r"<!--[\s\S]*?-->", " ", source, flags=re.DOTALL)

        paragraphs = re.split(r"\n\s*\n", source)
        for index, paragraph in enumerate(paragraphs, 1):
            raw = paragraph.strip()
            if not raw or re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", raw):
                continue
            visible = _visible_editorial_text(raw)
            issues.extend(_paragraph_readability_issues(
                section, index, visible,
                language=normalized_language,
                enabled=enabled,
            ))
            if len(issues) >= 8:
                return issues[:8]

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

    # A single finding may be emitted by more than one deterministic rule.
    # Preserve order and wording, but do not ask the writer to fix the same item twice.
    return list(dict.fromkeys(issues))[:8]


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
