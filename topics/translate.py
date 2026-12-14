"""
Generate an English MDX for every Korean note that targets an English-enabled repository.

Fixed-outline topics use their configured heading map. Flexible-outline topics (paper reviews)
translate the headings actually written by the author, preserving their order and count.
"""

import hashlib
import re
import time

from crewai import Task, Crew, Process

from crew_builder import build_translator_agent
from config import llm_translator_fallbacks, TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS, CREW_VERBOSE
from topics.note_format import parse_note_text
from verify.code_blocks import iter_fenced_code_blocks, mask_fenced_code_blocks, replace_fenced_code_blocks
from verify.rich_mdx import (
    extract_markdown_bold_spans,
    count_markdown_bold_spans,
    validate_rich_mdx_components,
)

MAX_ATTEMPTS = 3
_HANGUL = re.compile(r"[가-힣]")
_COMMENT_STARTS = ("#", "//", "--", "/*", "*")
_SECTION_MARKER = re.compile(r"^\[SECTION\s+(\d+)\]\s*(?:[-:—]\s*)?(.+?)\s*$", re.IGNORECASE)
_INLINE_COMMENT = re.compile(r"\s+(?:#|//|--)\s.*$")

_VERSION_ANCHOR_RE = re.compile(
    r"\b(?:python|pandas|numpy|django|flask|fastapi|pytorch|torch|node(?:\.js)?|"
    r"postgresql|mysql|cuda|ubuntu|windows|typescript|react|next\.js)\s+v?\d+(?:\.\d+){0,3}(?![\d.])",
    re.IGNORECASE,
)
_EXCEPTION_ANCHOR_RE = re.compile(r"\b[A-Z][A-Za-z0-9]*(?:Error|Exception|Warning)(?![A-Za-z0-9_])")
_CLI_FLAG_ANCHOR_RE = re.compile(r"(?<!\w)--[A-Za-z][A-Za-z0-9-]*")


def extract_technical_anchors(text: str) -> set[str]:
    """Return inline-code commands/identifiers, version claims, errors, and CLI flags."""
    value = text or ""
    fence_char = chr(96)
    inline_pattern = re.escape(fence_char) + r"([^" + fence_char + r"\n]{1,140})" + re.escape(fence_char)
    anchors = {
        match.group(1).strip()
        for match in re.finditer(inline_pattern, value)
        if match.group(1).strip()
    }
    anchors.update(match.group(0) for match in _VERSION_ANCHOR_RE.finditer(value))
    anchors.update(match.group(0) for match in _EXCEPTION_ANCHOR_RE.finditer(value))
    anchors.update(match.group(0) for match in _CLI_FLAG_ANCHOR_RE.finditer(value))
    return anchors


def missing_technical_anchors(korean_text: str, english_text: str) -> list[str]:
    """Find technical literals that disappeared during translation."""
    english = (english_text or "").casefold()
    return sorted(
        anchor for anchor in extract_technical_anchors(korean_text)
        if anchor.casefold() not in english
    )



_INLINE_LITERAL_RE = re.compile(r"(?<!\x60)\x60([^\x60\n]{1,180})\x60(?!\x60)")
_LINK_DESTINATION_RE = re.compile(r"\]\(\s*(?:<([^>\n]+)>|([^\s)]+))\s*\)")
_URL_LITERAL_RE = re.compile(r"https?://[^\s<>()]+")
_MDX_COMPONENT_RE = re.compile(r"</?([A-Z][A-Za-z0-9_.]*)\b")


def extract_literal_anchors(text: str) -> set[str]:
    """Extract exact literals that translation must preserve, excluding fenced examples."""
    value = mask_fenced_code_blocks(text or "")
    anchors = {f"inline:{match.group(1)}" for match in _INLINE_LITERAL_RE.finditer(value)}
    for match in _LINK_DESTINATION_RE.finditer(value):
        target = match.group(1) or match.group(2)
        if target:
            anchors.add(f"url:{target}")
    anchors.update(f"url:{match.group(0)}" for match in _URL_LITERAL_RE.finditer(value))
    anchors.update(f"component:{match.group(1)}" for match in _MDX_COMPONENT_RE.finditer(value))
    return anchors


def missing_literal_anchors(korean_text: str, english_text: str) -> list[str]:
    """Return inline-code, URL, and MDX component literals changed or missing."""
    english = mask_fenced_code_blocks(english_text or "")
    missing = []
    for anchor in extract_literal_anchors(korean_text):
        literal = anchor.split(":", 1)[1]
        if literal not in english:
            missing.append(anchor)
    return sorted(missing)


_GENERIC_TITLE_PLACEHOLDERS = {
    "core keyword", "core keywords", "key concept", "key concepts",
    "general overview", "overview", "introduction", "summary", "main topic",
}


def _title_specificity_issue(title: str, prefix: str) -> str | None:
    value = (title or "").strip()
    if value.startswith(prefix):
        value = value[len(prefix):].strip(" :：-–—")
    normalized = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    if normalized in _GENERIC_TITLE_PLACEHOLDERS:
        return "영문 제목이 일반적인 임시 제목입니다. 실제 문제명이나 알고리즘 주제를 구체적으로 번역할 것"
    if len(normalized.split()) == 1 and normalized in {"keyword", "keywords", "topic", "problem"}:
        return "영문 제목이 실제 소재를 식별하지 못합니다. 문제명이나 구체적인 기술 주제를 제목에 포함할 것"
    return None



def _blocks(text: str) -> list[str]:
    return [block.raw for block in iter_fenced_code_blocks(text or "")]

def _code_signature(block: str) -> list[str]:
    """Compare executable lines while ignoring comments that may be translated."""
    parsed = list(iter_fenced_code_blocks(block or ""))
    if not parsed:
        return []
    lines = []
    for line in parsed[0].body.splitlines():
        value = _INLINE_COMMENT.sub("", line.strip())
        if value and not value.startswith(_COMMENT_STARTS):
            lines.append(value)
    return lines

def _outside_code(text: str) -> str:
    text = mask_fenced_code_blocks(text or "")
    return re.sub(r"`[^`]*`", " ", text)

def _block_language(block: str) -> str:
    parsed = list(iter_fenced_code_blocks(block or ""))
    return parsed[0].language if parsed else ""

def _flow_structure(block: str) -> tuple:
    """Keep flow diagram line/arrow structure while allowing labels to be translated."""
    parsed = list(iter_fenced_code_blocks(block or ""))
    if not parsed:
        return (0, ())
    lines = parsed[0].body.splitlines()
    connectors = re.compile(r"(?:→|->|-->|⇒|⇢)")
    return len(lines), tuple(tuple(connectors.findall(line)) for line in lines)

def restore_code_blocks(en_text: str, ko_text: str) -> str:
    """Preserve executable code; allow flow labels to be translated without changing diagram structure."""
    ko_blocks = iter(_blocks(ko_text))

    def replace(block):
        original = next(ko_blocks, None)
        if original is None:
            return block.raw
        if _block_language(block.raw) != _block_language(original):
            return original
        if _block_language(original) == "flow":
            return block.raw if _flow_structure(block.raw) == _flow_structure(original) else original
        return block.raw if _code_signature(block.raw) == _code_signature(original) else original

    return replace_fenced_code_blocks(en_text, replace)

def _ko_markdown(spec, ko: dict) -> str:
    parts = [f"제목: {ko['title']}", f"요약: {ko['summary']}", ""]
    for name, body in ko["sections"].items():
        parts.append(f"## {name}\n{body}\n")
    return "\n".join(parts)


def _source_bold_emphasis_guidance(ko: dict) -> str:


_VISUAL_COMPONENT_NAMES = {
    "Callout", "Steps", "Step", "Compare", "ComparePanel", "Checklist",
    "StatGrid", "Stat", "Terminal", "FileTree", "Timeline", "TimelineItem",
}
_COMPONENT_TAG_SEQUENCE_RE = re.compile(r"</?([A-Z][A-Za-z0-9_.]*)\b[^<>]*?/?>", re.DOTALL)


def _visual_structure_contract(ko: dict) -> str:
    """Describe the exact component sequence the English translation must retain."""
    lines = [
        "",
        "--- REQUIRED MDX STRUCTURE CONTRACT ---",
        "This is a structural translation, not a redesign. Preserve the exact component tag sequence "
        "for every section. The sequence below is extracted from the Korean source outside code; "
        "the English section must contain the same opening/closing tags, nesting, and counts.",
    ]
    for heading, body in (ko.get("sections") or {}).items():
        source = mask_fenced_code_blocks(str(body or ""))
        source = re.sub(r"<!--[\s\S]*?-->", " ", source)
        source = _INLINE_LITERAL_RE.sub(" ", source)
        sequence = []
        counts: dict[str, int] = {}
        for match in _COMPONENT_TAG_SEQUENCE_RE.finditer(source):
            whole = match.group(0)
            name = match.group(1)
            if name not in _VISUAL_COMPONENT_NAMES:
                continue
            counts[name] = counts.get(name, 0) + 1
            if whole.startswith("</"):
                token = f"</{name}>"
            elif whole.rstrip().endswith("/>"):
                token = f"<{name} />"
            else:
                token = f"<{name}>"
            sequence.append(token)
        bold_count = count_markdown_bold_spans(body)
        if sequence:
            count_text = ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))
            lines.append(
                f"- Section '{heading}': {' → '.join(sequence)} (counts: {count_text}). "
                "Reproduce this sequence exactly; do not flatten nested components into Markdown."
            )
        lines.append(
            f"- Section '{heading}': the Korean source has {bold_count} short bold span(s). "
            "Keep all translated emphasis bold; the final English body must have at least two."
        )
    lines.extend([
        "- Do not omit a block because its inner text appears repetitive. Translate its text in place.",
        "- Do not move a component to another section or replace Steps/Compare/Checklist with a plain list or table.",
        "- Keep component tag names, self-closing syntax, nesting, and attribute names unchanged. Translate only human-readable attribute values.",
    ])
    return "\n".join(lines)

    """Tell the translator exactly which Korean emphasis spans must remain emphasized."""
    spans = []
    for body in (ko.get("sections") or {}).values():
        spans.extend(extract_markdown_bold_spans(body))
    items = "\n".join(f"{index}. {span}" for index, span in enumerate(spans, 1))
    guidance = [
        "",
        "--- TRANSLATION EMPHASIS REQUIREMENTS ---",
        "The final English body MUST contain at least two separate short Markdown bold spans "
        "using **...**. Do not bold headings or entire paragraphs.",
    ]
    if spans:
        guidance.extend([
            f"The Korean source marks these {len(spans)} phrase(s) as bold. Translate each phrase "
            "into English and keep each translated phrase bold. Do not copy Korean text or drop "
            "these emphasis markers.",
            items,
        ])
    else:
        guidance.append(
            "The source has no detectable bold spans. Add two brief, meaningful bold spans "
            "around translated key terms or conclusions without changing the source meaning."
        )
    if len(spans) < 2:
        guidance.append(
            "The source has fewer than two bold spans, so add enough additional short bold "
            "phrases in the English body to reach at least two."
        )
    return "\n".join(guidance)


def _fixed_translation_issues(spec, ko: dict, en: dict | None) -> list:
    if not en:
        return ["형식 파싱 실패 — Title/Summary와 지정된 영어 섹션 헤더 형식을 확인할 것"]
    issues = []
    if not en["title"].startswith(spec.category_prefix_en):
        issues.append(f"Title must start with '{spec.category_prefix_en}'")
    if not en.get("summary", "").strip():
        issues.append("영문 Summary가 비어 있음")
    ko_heading = (ko.get("title") or "") + " " + (ko.get("summary") or "")
    en_heading = (en.get("title") or "") + " " + (en.get("summary") or "")
    head_technical = missing_technical_anchors(ko_heading, en_heading)
    if head_technical:
        issues.append("Title/Summary의 기술 식별자·버전·명령이 누락되거나 변경됨: " + ", ".join(head_technical[:5]))
    head_literals = missing_literal_anchors(ko_heading, en_heading)
    if head_literals:
        issues.append("Title/Summary의 인라인 코드 또는 링크가 변경되거나 누락됨: " + ", ".join(head_literals[:5]))
    title_issue = _title_specificity_issue(en["title"], spec.category_prefix_en)
    if title_issue:
        issues.append(title_issue)
    if _HANGUL.search(_outside_code(en["title"] + " " + en["summary"])):
        issues.append("Title/Summary에 한글이 남아 있음")
    for ko_name, en_name in zip(spec.section_names, spec.section_names_en):
        ko_text = ko["sections"].get(ko_name, "")
        en_text = en["sections"].get(en_name, "")
        if not en_text.strip():
            issues.append(f"'## {en_name}' 섹션이 비어 있음")
            continue
        if any(not block.complete for block in iter_fenced_code_blocks(en_text)):
            issues.append(f"'{en_name}' 섹션에 닫히지 않은 코드 펜스가 있습니다.")
        if len(_blocks(en_text)) != len(_blocks(ko_text)):
            issues.append(f"'{en_name}' 섹션의 코드블록 개수가 원문({len(_blocks(ko_text))}개)과 다름")
        if _HANGUL.search(_outside_code(en_text)):
            issues.append(f"'{en_name}' 섹션의 코드 밖 문장에 한글이 남아 있음")
        missing_anchors = missing_technical_anchors(ko_text, en_text)
        if missing_anchors:
            preview = ", ".join(missing_anchors[:5])
            issues.append(f"'{en_name}' 섹션에서 기술 식별자/버전/명령이 누락되거나 변형됨: {preview}")
        missing_literals = missing_literal_anchors(ko_text, en_text)
        if missing_literals:
            preview = ", ".join(missing_literals[:5])
            issues.append(f"'{en_name}' 섹션에서 인라인 코드/링크/MDX 컴포넌트가 변경되거나 누락됨: {preview}")
    korean_body = "\n\n".join((ko.get("sections") or {}).values())
    if any(anchor.startswith("component:") for anchor in extract_literal_anchors(korean_body)):
        english_body = "\\n\\n".join((en.get("sections") or {}).values())
        issues.extend(validate_rich_mdx_components(english_body))
    return list(dict.fromkeys(issues))


def _flexible_translation_prompt(spec, ko: dict) -> str:
    sections = list(ko["sections"].items())
    output_sections = "\n\n".join(
        f"## [SECTION {index}] English heading translated naturally\n(Translate this section without adding or omitting information.)"
        for index, _ in enumerate(sections, 1)
    )
    source_sections = "\n\n".join(
        f"## [SECTION {index}] {heading}\n{body}"
        for index, (heading, body) in enumerate(sections, 1)
    )
    return (
        "Translate this Korean technical paper review into natural, readable English for software and AI developers.\n\n"
        "Rules:\n"
        "- Translate the actual section headings supplied below. Do not replace them with a generic fixed outline.\n"
        "- Preserve exactly the same number and order of sections. Do not merge, split, add, or omit sections.\n"
        "- Every output heading MUST begin with its matching marker, exactly '[SECTION N] ', followed by a concise English heading.\n"
        "- Keep executable code blocks (Python, shell, JSON, etc.) exactly as written. For fenced 'flow' diagrams only, translate visible labels into English while preserving every line and arrow connector in the same order.\n"
        "- Preserve all custom MDX component tag names, opening/closing structure, nesting, and attribute names exactly as the Korean source. These components are required document structure, not optional decoration.\n"
        "- Preserve the source's component structure and counts. When the source contains Callout plus Steps, Compare, StatGrid, Terminal, FileTree, Timeline, or Checklist, keep the matching components in the English output. Never flatten them into plain paragraphs.\n"
        "- The translated body must retain at least one real Callout with a non-empty English title, at least one additional visual component family beyond Callout, and at least two major visual blocks. Keep nested wrappers such as Steps/Step and Compare/ComparePanel intact.\n"
        "- Preserve every Markdown bold-emphasis span as a bold span. Translate the words inside **...**, but keep the surrounding double-asterisk markers. The final English body must contain at least two separate bold spans outside code blocks; do not bold entire paragraphs.\n"
        "- Preserve non-linguistic enum and technical values exactly, especially Callout type and ComparePanel tone.\n"
        "- Translate human-readable string attribute values such as title, label, detail, alt, and date into natural English, just like the surrounding prose. Never leave Korean UI text in these attributes.\n"
        "- Do not remove components, rename attributes, alter enum values, or replace a real Callout with a Markdown blockquote.\n"
        "- Translate the actual subject/problem name in the title. Never use generic placeholders such as Core Keywords, Core Keyword, Overview, or Key Concepts.\n"
        "- Do not add facts, examples, metrics, or claims. Translate only the supplied content.\n"
        "- Use clear, natural English. No Korean characters outside code blocks.\n"
        f"- The title must start with '{spec.category_prefix_en}'.\n"
        "- Keep links, URLs, identifiers, filenames, model names, and technical terms accurate.\n\n"
        "Output only this format, with no preface:\n"
        f"Title: {spec.category_prefix_en} ...\nSummary: one sentence\n\n"
        f"{output_sections}\n\n--- SOURCE ---\n"
        f"Title: {ko['title']}\nSummary: {ko['summary']}\n\n{source_sections}"
        + _source_bold_emphasis_guidance(ko)
        + "\n\n" + _visual_structure_contract(ko)
    )


def _fixed_translation_prompt(spec, ko: dict) -> str:
    header_map = "\n".join(
        f"- '## {ko_name}' -> '## {en_name}'"
        for ko_name, en_name in zip(spec.section_names, spec.section_names_en)
    )
    output_sections = "\n\n".join(
        f"## {name}\n(Translate this section.)" for name in spec.section_names_en
    )
    return (
        "Translate the following Korean developer note into natural English.\n\n"
        "Rules:\n"
        "- Keep executable code blocks exactly as is. In fenced 'flow' diagrams, translate visible labels but preserve line count and arrow connectors. Never change commands, error messages, filenames, or identifiers.\n"
        "- Preserve all custom MDX component tag names, opening/closing structure, nesting, and attribute names exactly as the Korean source. These components are required document structure, not optional decoration.\n"
        "- Preserve the source's component structure and counts. When the source contains Callout plus Steps, Compare, StatGrid, Terminal, FileTree, Timeline, or Checklist, keep the matching components in the English output. Never flatten them into plain paragraphs.\n"
        "- The translated body must retain at least one real Callout with a non-empty English title, at least one additional visual component family beyond Callout, and at least two major visual blocks. Keep nested wrappers such as Steps/Step and Compare/ComparePanel intact.\n"
        "- Preserve every Markdown bold-emphasis span as a bold span. Translate the words inside **...**, but keep the surrounding double-asterisk markers. The final English body must contain at least two separate bold spans outside code blocks; do not bold entire paragraphs.\n"
        "- Preserve non-linguistic enum and technical values exactly, especially Callout type and ComparePanel tone.\n"
        "- Translate human-readable string attribute values such as title, label, detail, alt, and date into natural English, just like the surrounding prose. Never leave Korean UI text in these attributes.\n"
        "- Do not remove components, rename attributes, alter enum values, or replace a real Callout with a Markdown blockquote.\n"
        "- Translate the actual subject/problem name in the title. Never use generic placeholders such as Core Keywords, Core Keyword, Overview, or Key Concepts.\n"
        "- Do not add or remove information. Keep the same number of code blocks in every section.\n"
        f"- The title must start with '{spec.category_prefix_en}'.\n"
        "- Section headers must use this exact mapping:\n" + header_map + "\n"
        "- Write concise English. No Korean characters outside code.\n\n"
        "Output format (nothing else):\n"
        f"Title: {spec.category_prefix_en} ...\nSummary: one sentence\n\n"
        f"{output_sections}\n\n--- SOURCE ---\n"
        f"{_ko_markdown(spec, ko)}"
        + _source_bold_emphasis_guidance(ko)
        + "\n\n" + _visual_structure_contract(ko)
    )


def _translate_flexible_result(spec, ko: dict, raw: str) -> tuple[dict | None, list[str]]:
    parsed = parse_note_text(raw, [], allow_dynamic_sections=True)
    if not parsed:
        return None, ["영문 결과를 Markdown 섹션 형식으로 파싱하지 못함"]
    issues = []
    if not parsed["title"].startswith(spec.category_prefix_en):
        issues.append(f"Title must start with '{spec.category_prefix_en}'")
    title_issue = _title_specificity_issue(parsed["title"], spec.category_prefix_en)
    if title_issue:
        issues.append(title_issue)
    if not parsed["summary"].strip():
        issues.append("영문 Summary가 비어 있음")
    ko_heading = (ko.get("title") or "") + " " + (ko.get("summary") or "")
    en_heading = (parsed.get("title") or "") + " " + (parsed.get("summary") or "")
    head_technical = missing_technical_anchors(ko_heading, en_heading)
    if head_technical:
        issues.append("Title/Summary의 기술 식별자·버전·명령이 누락되거나 변경됨: " + ", ".join(head_technical[:5]))
    head_literals = missing_literal_anchors(ko_heading, en_heading)
    if head_literals:
        issues.append("Title/Summary의 인라인 코드 또는 링크가 변경되거나 누락됨: " + ", ".join(head_literals[:5]))
    if _HANGUL.search(_outside_code(parsed["title"] + " " + parsed["summary"])):
        issues.append("Title/Summary에 한글이 남아 있음")

    ko_items = list(ko["sections"].items())
    en_items = list(parsed["sections"].items())
    if len(en_items) != len(ko_items):
        issues.append(f"섹션 수가 원문({len(ko_items)}개)과 다름: 번역 결과 {len(en_items)}개")

    translated_sections = {}
    section_map = {}
    for index, (ko_heading, ko_body) in enumerate(ko_items, 1):
        if index > len(en_items):
            continue
        marker_heading, en_body = en_items[index - 1]
        marker = _SECTION_MARKER.match(marker_heading)
        if not marker or int(marker.group(1)) != index:
            issues.append(f"{index}번째 영어 섹션에 [SECTION {index}] 마커가 없거나 순서가 바뀜")
            continue
        en_heading = marker.group(2).strip()
        if not en_heading:
            issues.append(f"{index}번째 영어 섹션 제목이 비어 있음")
            continue
        if _HANGUL.search(_outside_code(en_heading + " " + en_body)):
            issues.append(f"'{en_heading}' 섹션에 코드 밖 한글이 남아 있음")
        if any(not block.complete for block in iter_fenced_code_blocks(en_body)):
            issues.append(f"'{en_heading}' 섹션에 닫히지 않은 코드 펜스가 있습니다.")
        if len(_blocks(en_body)) != len(_blocks(ko_body)):
            issues.append(f"'{en_heading}' 섹션의 코드블록 개수가 원문과 다름")
        missing_technical = missing_technical_anchors(ko_body, en_body)
        if missing_technical:
            issues.append(f"'{en_heading}' 섹션의 기술 식별자/버전/명령이 누락되거나 변형됨: " + ", ".join(missing_technical[:5]))
        missing_literals = missing_literal_anchors(ko_body, en_body)
        if missing_literals:
            issues.append(f"'{en_heading}' 섹션의 인라인 코드/링크/MDX 컴포넌트가 변경되거나 누락됨: " + ", ".join(missing_literals[:5]))
        translated_sections[en_heading] = restore_code_blocks(en_body, ko_body)
        section_map[ko_heading] = en_heading

    if len(translated_sections) != len(ko_items):
        issues.append("영문 섹션 제목을 모두 추출하지 못함")
    korean_body = "\n\n".join(body for _, body in ko_items)
    if translated_sections and any(
        anchor.startswith("component:") for anchor in extract_literal_anchors(korean_body)
    ):
        issues.extend(validate_rich_mdx_components("\\n\\n".join(translated_sections.values())))
    if issues:
        return None, list(dict.fromkeys(issues))
    return {
        "title": parsed["title"],
        "summary": parsed["summary"],
        "sections": translated_sections,
        "section_map": section_map,
    }, []


def _translation_retry_prompt(
    base: str,
    issues: list[str],
    previous_output: str | None = None,
    *,
    structure_guidance: str = "",
) -> str:
    """Build a repair prompt that carries the exact failed draft into the next attempt."""
    parts = [base, "--- PREVIOUS TRANSLATION FAILED VALIDATION ---"]
    parts.extend(f"- {issue}" for issue in issues)
    if previous_output:
        parts.extend([
            "--- PREVIOUS TRANSLATION DRAFT TO REPAIR ---",
            previous_output.strip(),
            "--- REPAIR INSTRUCTIONS ---",
            "Repair the previous English draft above rather than starting from an unrelated rewrite. "
            "Keep every correct translation, section, technical literal, link, and MDX component. "
            "Change only what is needed to resolve the listed validation issues.",
        ])
    else:
        parts.append("Retry the translation while preserving the original meaning and structure.")
    if any("굵게 강조" in issue for issue in issues):
        parts.append(
            "The previous output did not contain at least two detectable bold spans. "
            "Use two or more separate short **English phrases** in the body, preferably in "
            "different sections or paragraphs. Do not bold headings or entire paragraphs. "
            "Check the final body for at least two distinct **...** spans."
        )
    if any("시각 구조" in issue or "시각 블록" in issue or "Callout" in issue for issue in issues):
        parts.append(
            "The previous draft failed the visual-structure gate. Repair the previous draft in place. "
            "Rebuild every missing wrapper and nested component from the exact source sequence below. "
            "Do not replace a component with prose, a Markdown quote, a list, or a table."
        )
        if structure_guidance:
            parts.append(structure_guidance)
    return "\n\n".join(parts)


def _translation_attempt_metrics(raw: str, spec, flexible: bool) -> dict:
    """Record enough metadata to tell whether retries produce identical text."""
    parsed = parse_note_text(
        raw,
        [] if flexible else list(spec.section_names_en),
        allow_dynamic_sections=flexible,
    )
    body = (
        "\n\n".join((parsed.get("sections") or {}).values())
        if parsed else raw
    )
    return {
        "output_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "output_chars": len(raw),
        "bold_span_count": count_markdown_bold_spans(body),
    }


_RETRY_AFTER_RE = re.compile(r"retry_after['\"]?\s*[:=]\s*['\"]?(\d+)", re.IGNORECASE)
_CIRCUIT_OPEN_MARKERS = (
    "provider_circuit_open",
    "circuit breaker is open",
    "circuit breaker open",
)


def _exception_text(exc: Exception) -> str:
    """Collect useful HTTP error details without depending on one SDK exception class."""
    parts = [str(exc)]
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            payload = response.json()
        except Exception:
            payload = None
        if payload is not None:
            parts.append(str(payload))
        body = getattr(response, "text", "")
        if body:
            parts.append(str(body))
        status = getattr(response, "status_code", None)
        if status is not None:
            parts.append(f"HTTP {status}")
    return " ".join(parts)


def provider_circuit_open_info(exc: Exception) -> dict | None:
    """Return circuit-breaker metadata, including OmniRoute retry_after when present."""
    detail = _exception_text(exc)
    lowered = detail.casefold()
    if not any(marker in lowered for marker in _CIRCUIT_OPEN_MARKERS):
        return None
    match = _RETRY_AFTER_RE.search(detail)
    retry_after = int(match.group(1)) if match else None
    return {
        "code": "provider_circuit_open",
        "retry_after_seconds": retry_after,
        "message": detail[:800],
    }


def translate_note(
    spec, ko: dict, *, diagnostics: list[dict] | None = None
) -> dict | None:
    """Translate with fallbacks and one bounded Retry-After wait for the final route."""
    if diagnostics is None:
        diagnostics = []
    flexible = bool(spec.flexible_sections)
    base = _flexible_translation_prompt(spec, ko) if flexible else _fixed_translation_prompt(spec, ko)
    structure_guidance = _visual_structure_contract(ko)
    routes = [("primary", build_translator_agent())]
    routes.extend(
        (f"fallback_{index}", build_translator_agent(llm_override=llm))
        for index, llm in enumerate(llm_translator_fallbacks, 1)
    )

    last_failed_output = None
    last_failed_issues: list[str] = []

    for route_index, (route_name, agent) in enumerate(routes):
        prompt = (
            _translation_retry_prompt(
                base, last_failed_issues, last_failed_output,
                structure_guidance=structure_guidance,
            )
            if last_failed_issues else base
        )
        waited_for_circuit = False
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                task = Task(
                    description=prompt,
                    expected_output="English note in the requested Markdown format",
                    agent=agent,
                )
                Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=CREW_VERBOSE).kickoff()
                raw = str(task.output.raw)
            except Exception as exc:
                circuit_info = provider_circuit_open_info(exc)
                issues = [f"번역 모델 호출 오류: {type(exc).__name__}: {str(exc)[:400]}"]
                item = {
                    "route": route_name,
                    "attempt": attempt,
                    "passed": False,
                    "issues": issues,
                    "error_type": type(exc).__name__,
                }
                if circuit_info:
                    item.update(circuit_info)
                    item["fallback_triggered"] = True
                if diagnostics is not None:
                    diagnostics.append(item)
                print(f"[번역 {route_name} {attempt}/{MAX_ATTEMPTS}] 오류: {issues}")

                if circuit_info:
                    wait = circuit_info.get("retry_after_seconds")
                    wait_text = f"{wait}초 후 재시도 가능" if wait is not None else "재시도 가능 시점 미확인"
                    has_next_route = route_index < len(routes) - 1
                    if has_next_route:
                        print(f"[번역 공급자] 회로 차단 감지 — 같은 공급자 재호출을 중단하고 대체 모델로 전환합니다. ({wait_text})")
                        break
                    can_wait = (
                        isinstance(wait, int)
                        and 0 <= wait <= TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS
                        and not waited_for_circuit
                    )
                    if can_wait:
                        print(f"[번역 공급자] 마지막 경로가 회로 차단 상태입니다. Retry-After에 따라 {wait}초 대기한 뒤 한 번 재시도합니다.")
                        time.sleep(wait)
                        waited_for_circuit = True
                        prompt = (
                            _translation_retry_prompt(
                base, last_failed_issues, last_failed_output,
                structure_guidance=structure_guidance,
            )
                            if last_failed_issues else base
                        )
                        continue
                    print(f"[번역 공급자] 회로 차단 상태입니다. 이 경로를 더 호출하지 않고 다음 실행으로 넘깁니다. ({wait_text})")
                    break

                last_failed_issues = [*last_failed_issues, *issues]
                prompt = _translation_retry_prompt(
                base, last_failed_issues, last_failed_output,
                structure_guidance=structure_guidance,
            )
                continue

            if flexible:
                translated, issues = _translate_flexible_result(spec, ko, raw)
                if translated:
                    if diagnostics is not None:
                        diagnostics.append({
                            "route": route_name,
                            "attempt": attempt,
                            "passed": True,
                            "issues": [],
                            **_translation_attempt_metrics(raw, spec, flexible),
                        })
                    return translated
            else:
                en = parse_note_text(raw, list(spec.section_names_en))
                issues = _fixed_translation_issues(spec, ko, en)
                if not issues:
                    for ko_name, en_name in zip(spec.section_names, spec.section_names_en):
                        en["sections"][en_name] = restore_code_blocks(
                            en["sections"][en_name], ko["sections"].get(ko_name, "")
                        )
                    if diagnostics is not None:
                        diagnostics.append({
                            "route": route_name,
                            "attempt": attempt,
                            "passed": True,
                            "issues": [],
                            **_translation_attempt_metrics(raw, spec, flexible),
                        })
                    return en

            if diagnostics is not None:
                diagnostics.append({
                    "route": route_name,
                    "attempt": attempt,
                    "passed": False,
                    "issues": list(issues),
                    **_translation_attempt_metrics(raw, spec, flexible),
                })
            print(f"[번역 {route_name} {attempt}/{MAX_ATTEMPTS}] 지적: {issues}")
            last_failed_output = raw
            last_failed_issues = list(issues)
            prompt = _translation_retry_prompt(
                base, last_failed_issues, last_failed_output,
                structure_guidance=structure_guidance,
            )

    circuit_open = [
        item for item in diagnostics
        if item.get("code") == "provider_circuit_open"
    ]
    if circuit_open:
        retry_values = [
            item.get("retry_after_seconds")
            for item in circuit_open
            if isinstance(item.get("retry_after_seconds"), int)
        ]
        diagnostics.append({
                "passed": False,
                "deferred": True,
                "reason": "모든 사용 가능한 번역 모델 경로가 회로 차단 상태이거나 일시적으로 사용할 수 없습니다.",
                "retry_after_seconds": min(retry_values) if retry_values else None,
            })
        print("[번역] 사용 가능한 모델이 일시적으로 차단되어 이번 실행을 보류합니다. 다음 자동 실행에서 다시 시도합니다.")
    return None

