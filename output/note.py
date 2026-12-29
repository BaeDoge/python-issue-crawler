"""
구조화 노트 렌더러 — 트러블슈팅/알고리즘 공용
========================================================
블로그 narrative가 아니라 "현상/원인/해결방법/..." 같은 고정 섹션으로 구성된
담백한 기술 노트를 mdx로 렌더링합니다. 포트폴리오 Next.js 블로그가 기대하는
frontmatter(title/publishedAt/summary/tag) 형식을 그대로 따릅니다.

- 출처는 본문 중간에 달지 않고 글 맨 아래 "## 출처" 섹션에 한 번에 모읍니다.
- 이미지는 mdx와 같은 폴더의 public/blogs/ 아래에 복사해둡니다(포트폴리오 레포와 같은
  구조). 그래서 mdx와 public/ 폴더를 통째로 레포에 복사해도 이미지가 깨지지 않고,
  발행 단계(publish/git_publish.py)도 이 파일들을 그대로 커밋합니다.
- LLM이 코드블록(```)을 문장 중간에 한 줄로 붙여 쓰는 경우가 많아서(렌더링이 깨짐),
  저장 전에 항상 올바른 형태(앞뒤 빈 줄 + 줄바꿈)로 정규화합니다.
"""

import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from verify.mdx import normalize_mdx_text
from verify.code_blocks import normalize_fenced_code_blocks

PUBLIC_IMAGE_DIR = "public/blogs"   # 포트폴리오 레포 안에서 이미지가 저장되는 위치
PUBLIC_IMAGE_URL_PREFIX = "/blogs"  # mdx에서 참조하는 URL 경로

_KNOWN_LANGS = {
    "python", "py", "bash", "sh", "shell", "zsh", "powershell", "ps1", "cmd", "bat", "console",
    "text", "txt", "json", "yaml", "yml", "toml", "ini", "sql", "diff", "html", "css", "xml", "flow",
    "javascript", "js", "typescript", "ts", "tsx", "jsx", "java", "c", "cpp", "go", "rust", "dockerfile",
}


def normalize_code_fences(text: str) -> str:
    """Normalize backtick/tilde Markdown fences before rendering MDX."""
    out = normalize_fenced_code_blocks(text)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _yaml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _slugify(
    title: str,
    content_type: str,
    sources: list[dict] | None = None,
) -> str:
    """Create a readable, stable slug from the title or its original source.

    Korean titles often contain no ASCII characters. In that case, use the
    original question/problem/repository title or a meaningful source URL path
    instead of making the post URL look like a timestamped generated file.
    """
    def ascii_slug(value: str) -> str:
        plain = re.sub(r"^\[[^\]]+\]\s*", "", str(value or ""))
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", plain).strip("-").lower()
        return slug[:60] if len(slug) >= 4 else ""

    candidates = [title]
    candidates.extend(
        str(source.get("title") or "")
        for source in (sources or [])
        if isinstance(source, dict)
    )
    for candidate in candidates:
        slug = ascii_slug(candidate)
        if slug:
            return slug

    ignored_segments = {
        "description", "questions", "question", "posts", "issues",
        "pull", "pulls", "releases", "blob", "tree", "view",
        "article", "articles", "abs", "pdf", "html",
    }
    for source in (sources or []):
        if not isinstance(source, dict):
            continue
        raw_url = str(source.get("url") or "").strip()
        if not raw_url:
            continue
        try:
            parsed = urlsplit(raw_url)
        except ValueError:
            continue
        segments = [part for part in parsed.path.split("/") if part]
        host = (parsed.hostname or "").casefold()

        if "leetcode.com" in host and "problems" in segments:
            index = segments.index("problems")
            segments = segments[index + 1:index + 2]
        elif "stackoverflow.com" in host and "questions" in segments:
            index = segments.index("questions")
            segments = segments[index + 2:index + 3]
        elif "github.com" in host and len(segments) >= 2:
            if "issues" in segments:
                index = segments.index("issues")
                segments = segments[index + 1:]
            elif "pull" in segments:
                index = segments.index("pull")
                segments = segments[index + 1:]
            else:
                segments = segments[1:2]

        for segment in reversed(segments):
            if segment.isdigit() or segment.casefold() in ignored_segments:
                continue
            slug = ascii_slug(segment.replace("_", "-"))
            if slug:
                return slug

    identity = "\n".join(
        str(source.get("url") or source.get("title") or "")
        for source in (sources or [])
        if isinstance(source, dict)
    ) or str(title or "")
    digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:8]
    return f"{content_type}-{digest}"


def _source_url_key(url: str | None) -> str:
    """Canonical key for duplicate DOI and ordinary source URLs."""
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip().rstrip("/").casefold()
    host = (parts.hostname or "").casefold()
    path = (parts.path or "").rstrip("/")
    if host in {"doi.org", "www.doi.org", "dx.doi.org"}:
        return "doi:" + path.lstrip("/").casefold()
    return f"{host}{path}".casefold()


def _dedupe_sources(sources: list[dict] | None) -> list[dict]:
    """Keep the first useful label for a URL and suppress duplicate links."""
    unique = []
    seen = set()
    for source in sources or []:
        url = source.get("url")
        key = _source_url_key(url)
        if not url or not key or key in seen:
            continue
        seen.add(key)
        unique.append(source)
    return unique


def _markdown_label(value: str) -> str:
    """Escape literal HTML/JSX markers in Markdown link text."""
    value = str(value)
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("[", "\\[").replace("]", "\\]")


def _markdown_url(value: str) -> str:
    """Encode angle brackets and spaces in a Markdown URL destination."""
    return quote(str(value), safe=":/?#[]@!&()*+,;=%")


def _source_line(src: dict, *, language: str = "ko") -> str:
    """Render an escaped source citation using the requested article language."""
    is_english = str(language).casefold().startswith("en")
    platform = _markdown_label(src.get("platform") or ("Source" if is_english else "원문"))
    label = _markdown_label(src.get("title") or src["url"])
    url = _markdown_url(src["url"])
    line = f"- {platform}: [{label}]({url})"
    author = src.get("author")
    if author:
        if is_english:
            author = author.replace("(질문)", "(question)").replace("(답변)", "(answer)")
        author_label = "Author" if is_english else "작성자"
        line += f" — {author_label}: {_markdown_label(author)}"
    if src.get("platform") == "StackOverflow":
        line += " (CC BY-SA)"
    return line


def _source_line_en(src: dict) -> str:
    """Backward-compatible wrapper for callers using the former English helper."""
    return _source_line(src, language="en")


def _extra_frontmatter_lines(extra: dict | None) -> str:
    """Serialize a small allowlist of source-backed metadata fields."""
    if not isinstance(extra, dict):
        return ""
    lines = []
    difficulty = extra.get("difficulty")
    if difficulty in {"Easy", "Medium", "Hard"}:
        lines.append(f"difficulty: {_yaml_str(difficulty)}")
    topics = extra.get("topics")
    if isinstance(topics, (list, tuple)):
        values = []
        for topic in topics:
            value = str(topic or "").strip()
            if value and value not in values:
                values.append(value)
        if values:
            lines.append("topics:")
            lines.extend(f"  - {_yaml_str(value)}" for value in values[:12])
    return "".join(line + "\n" for line in lines)


def _render_frontmatter(*, title: str, summary: str, tag: str, extra: dict | None = None) -> str:
    """Build the identical frontmatter envelope for Korean and English notes."""
    return (
        "---\n"
        f"title: {_yaml_str(title)}\n"
        f"publishedAt: {_yaml_str(f'{datetime.now():%Y-%m-%d}')}\n"
        f"summary: {_yaml_str(summary)}\n"
        f"tag: {_yaml_str(tag)}\n"
        + _extra_frontmatter_lines(extra)
        + "---\n\n"
    )


def render_note(
    *, content_type: str, title: str, summary: str, tag: str,
    sections: dict, out_dir: Path, refine_meta: dict | None = None,
    sources: list | None = None, images: list | None = None,
    extra_frontmatter: dict | None = None,
) -> dict:
    """sections: {"현상": "...", ...} — 순서 보존 dict.
    sources: [{"platform","title","url","author"}]  images: [{"section","local_path","source_url","platform","author","alt"}]
    반환: {"path","meta_path","slug","image_files"}  (image_files의 local_path는 out_dir/public/blogs 안의 복사본)"""
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = list(sources or [])
    images = images or []

    slug = _slugify(title, content_type, sources)
    out_path = out_dir / f"{slug}.mdx"
    if out_path.exists():
        identity = "\n".join(
            str(source.get("url") or source.get("title") or "")
            for source in sources
        ) or str(title)
        suffix = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:6]
        slug = f"{slug}-{suffix}"
        out_path = out_dir / f"{slug}.mdx"
        if out_path.exists():
            raise FileExistsError(
                f"같은 소재로 만든 글 파일이 이미 있습니다: {out_path.name}. "
                "기존 초안을 확인하거나 제목·출처를 검토한 뒤 다시 생성하세요."
            )

    # Renderer에서도 승인 이력을 다시 확인합니다. 호출자가 검수 전 이미지를 넘겨도 발행되지 않습니다.
    image_files = []
    section_images: dict = {}
    for img in images:
        review = img.get("vision_review") or {}
        approved = (
            review.get("approved") is True
            and review.get("relevant") is True
            and review.get("directly_relevant") is True
            and bool(str(img.get("alt", "")).strip())
            and bool(str(img.get("alt_en", "")).strip())
        )
        if not approved:
            continue
        src_path = Path(img["local_path"])
        if not src_path.exists() or src_path.stat().st_size == 0:
            continue
        n = len(image_files) + 1
        public_name = f"{slug}-{n}{src_path.suffix or '.png'}"
        bundle_path = out_dir / PUBLIC_IMAGE_DIR / public_name
        bundle_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_path, bundle_path)
        image_files.append({"local_path": str(bundle_path), "repo_path": f"{PUBLIC_IMAGE_DIR}/{public_name}"})
        section_images.setdefault(img["section"], []).append({**img, "url": f"{PUBLIC_IMAGE_URL_PREFIX}/{public_name}"})
        if img.get("source_url") and not any(s["url"] == img["source_url"] for s in sources):
            sources.append({"platform": img.get("platform"), "title": None,
                            "url": img["source_url"], "author": img.get("author")})

    sources = _dedupe_sources(sources)

    frontmatter = _render_frontmatter(
        title=title,
        summary=summary,
        tag=tag,
        extra=extra_frontmatter,
    )

    body_parts = []
    for header, content in sections.items():
        normalized_header = "".join(ch for ch in header.casefold() if ch.isalnum())
        if normalized_header.startswith(("출처", "sources", "references", "참고문헌", "참고자료")):
            continue
        safe_content, _ = normalize_mdx_text(normalize_code_fences(content))
        block = f"## {header}\n\n{safe_content}\n"
        for img in section_images.get(header, []):
            alt = _markdown_label(img.get("alt", header))
            url = _markdown_url(img["url"])
            block += f"\n![{alt}]({url})\n"
        body_parts.append(block)

    if sources:
        src_block = "## 출처\n\n" + "\n".join(_source_line(s) for s in sources) + "\n"
        if image_files:
            src_block += "\n본문 이미지는 위 출처에서 가져왔습니다.\n"
        body_parts.append(src_block)

    out_path.write_text(frontmatter + "\n".join(body_parts), encoding="utf-8")

    meta_path = out_dir / f"{slug}.meta.json"
    meta_path.write_text(json.dumps({
        "content_type": content_type, "title": title, "tag": tag,
        "sources": sources, "image_files": image_files, **(refine_meta or {}),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    image_refs = [
        {"section": section, "url": image["url"], "alt": image.get("alt", section),
         "alt_en": image.get("alt_en", "")}
        for section, section_items in section_images.items()
        for image in section_items
    ]
    return {
        "path": out_path, "meta_path": meta_path, "slug": slug,
        "image_files": image_files, "image_refs": image_refs, "sources": sources,
        "frontmatter_extra": extra_frontmatter or {},
    }





def render_note_en(
    *, ko_result: dict, title: str, summary: str, tag: str,
    sections: dict, section_map: dict, out_dir: Path,
) -> dict:
    """Write an English MDX beside the Korean note, reusing the Korean note's slug and image assets."""
    en_dir = out_dir / "en"
    en_dir.mkdir(parents=True, exist_ok=True)
    out_path = en_dir / f"{ko_result['slug']}.mdx"

    section_images: dict = {}
    for ref in ko_result.get("image_refs", []):
        en_section = section_map.get(ref["section"], ref["section"])
        section_images.setdefault(en_section, []).append({
            "url": ref["url"], "alt": ref.get("alt_en") or f"{en_section} screenshot",
        })

    frontmatter = _render_frontmatter(
        title=title,
        summary=summary,
        tag=tag,
        extra=ko_result.get("frontmatter_extra"),
    )
    body_parts = []
    for header, content in sections.items():
        safe_content, _ = normalize_mdx_text(normalize_code_fences(content))
        block = f"## {header}\n\n{safe_content}\n"
        for img in section_images.get(header, []):
            alt = _markdown_label(img["alt"])
            url = _markdown_url(img["url"])
            block += f"\n![{alt}]({url})\n"
        body_parts.append(block)

    sources = _dedupe_sources(ko_result.get("sources", []))
    if sources:
        src_block = "## Sources\n\n" + "\n".join(_source_line(s, language="en") for s in sources) + "\n"
        if ko_result.get("image_files"):
            src_block += "\nImages are taken from the sources above.\n"
        body_parts.append(src_block)

    out_path.write_text(frontmatter + "\n".join(body_parts), encoding="utf-8")
    return {"en_path": out_path}
