"""
한국어 블로그(티스토리 / velog) 참고 자료 수집
========================================================================
선택된 에러에 대해 한국어로 정리된 블로그 글을 찾아서, 본문 텍스트를 보조 컨텍스트로 가져옵니다.
보조 글은 제목과 본문에서 주제 일치가 충분히 확인된 경우에만 사용합니다.
이 모듈에서 추출한 이미지는 글에 전달하지 않습니다. 이미지 검수는 별도의 비전 검수기가
원본 픽셀과 문맥을 대조한 경우에만 허용합니다.

검색 백엔드 (둘 중 되는 것을 씀):
1. Tavily — TAVILY_API_KEY가 .env에 있으면 사용. 무료 티어가 있고(월 1,000 크레딧,
   https://tavily.com), 도메인 지정 검색이 안정적입니다.
2. DuckDuckGo HTML — 키 없이 동작하지만 마크업이 바뀌면 깨질 수 있는 스크래핑입니다.

⚠️ 이 모듈은 제가 작업한 환경에서 실제 검색/페이지 접속을 못 해봐서, 아래 항목은
직접 돌려보셔야 확인됩니다: (1) 검색 결과가 실제로 나오는지, (2) 티스토리/velog 본문
추출이 잘 되는지. 실패하면 조용히 빈 결과를 돌려주고, 그 경우 노트는 StackOverflow
자료만으로 만들어집니다(파이프라인이 멈추지 않음).
"""

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
import unicodedata
import urllib.parse

from bs4 import BeautifulSoup

from sources import net

from sources.images_capture import filter_image_urls
from sources.registry import BLOG_DOMAINS

def _platform_of(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    if "tistory.com" in host:
        return "Tistory"
    if "velog.io" in host:
        return "Velog"
    return host or "블로그"


def _tavily_search(query: str, api_key: str, limit: int) -> list:
    data = net.post_json("https://api.tavily.com/search", {
        "api_key": api_key, "query": query, "max_results": limit,
        "search_depth": "basic", "include_domains": BLOG_DOMAINS,
    }, timeout=20)
    if not data:
        return []
    return [{"title": r.get("title", ""), "url": r["url"]} for r in data.get("results", []) if r.get("url")]


def _ddg_search(query: str, limit: int) -> list:
    site_filter = " OR ".join(f"site:{d}" for d in BLOG_DOMAINS)
    q = f"{query} ({site_filter})"
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": q})
    html = net.get_text(url, timeout=15, headers={"Accept-Language": "ko-KR,ko;q=0.9"})
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for a in soup.select("a.result__a"):
        href = a.get("href", "")
        # DuckDuckGo는 //duckduckgo.com/l/?uddg=<인코딩된 실제 URL> 형태로 감싸서 줌
        m = re.search(r"uddg=([^&]+)", href)
        real = urllib.parse.unquote(m.group(1)) if m else href
        if real.startswith("http") and any(d in real for d in BLOG_DOMAINS):
            out.append({"title": a.get_text(strip=True), "url": real})
        if len(out) >= limit:
            break
    if not out:
        text = re.sub(r'\\s+', ' ', html[:120])
        net.note_error(url, "DuckDuckGo가 검색 결과를 주지 않음(봇 차단 또는 마크업 변경). "
                            "안정적으로 쓰려면 .env에 TAVILY_API_KEY(무료)를 설정하세요. "
                            f"응답 앞부분: {text}")
    return out


def search_blog_posts(query: str, limit: int = 4) -> list:
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if key:
        results = _tavily_search(query, key, limit)
        if results:
            return results
    return _ddg_search(query, limit)


# 본문 영역 후보 선택자 (티스토리 스킨은 제각각이라 여러 개를 시도하고, 못 찾으면 가장 긴 텍스트 블록을 씀)
_CONTENT_SELECTORS = [
    "div.tt_article_useless_p_margin", "div.contents_style", "div.entry-content",
    "div.article-view", "div#article-view", "article", "div.post-content",
    "div[class*=atom-one]", "div[class*=content]", "div[id*=content]",
]


def parse_article_html(html: str, url: str) -> dict:
    """페이지 HTML에서 제목/본문 텍스트/본문 이미지 URL을 추출한다 (네트워크 없이 테스트 가능하게 분리)."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "iframe"]):
        tag.decompose()

    title = ""
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"].strip()
    elif soup.title:
        title = soup.title.get_text(strip=True)

    author = None
    meta_author = soup.find("meta", attrs={"name": "author"}) or soup.find("meta", property="og:site_name")
    if meta_author and meta_author.get("content"):
        author = meta_author["content"].strip()

    container = None
    for sel in _CONTENT_SELECTORS:
        found = soup.select(sel)
        if found:
            container = max(found, key=lambda el: len(el.get_text(strip=True)))
            if len(container.get_text(strip=True)) > 200:
                break
    if container is None or len(container.get_text(strip=True)) <= 200:
        blocks = soup.find_all(["div", "section", "main"])
        container = max(blocks, key=lambda el: len(el.get_text(strip=True)), default=soup)

    # 코드(<pre>)는 줄바꿈을 살리고, 나머지는 문단 단위로
    parts = []
    for el in container.find_all(["p", "pre", "h1", "h2", "h3", "li"]):
        txt = el.get_text("\n" if el.name == "pre" else " ", strip=True)
        if not txt:
            continue
        parts.append(f"```\n{txt}\n```" if el.name == "pre" else txt)
    text = "\n".join(parts)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    img_urls = []
    for img in container.find_all("img"):
        src = img.get("data-src") or img.get("src") or ""
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http"):
            img_urls.append(src)

    return {
        "title": title, "url": url, "author": author, "platform": _platform_of(url),
        "text": text, "image_urls": filter_image_urls(img_urls, limit=4),
    }


def fetch_blog_article(url: str, max_chars: int = 3500) -> dict | None:
    html = net.get_text(url, timeout=15, headers={"Accept-Language": "ko-KR,ko;q=0.9"}, quiet=True)
    if not html:
        return None
    article = parse_article_html(html, url)
    if len(article["text"]) < 200:
        return None  # 본문 추출 실패(로그인 벽, 비공개 글, 구조 불일치)
    article["text"] = article["text"][:max_chars]
    return article



_TOKEN_RE = re.compile(r"[a-z][a-z0-9_]{2,}|[가-힣]{2,}", re.I)
_ERROR_MARKER_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9_]*(?:Error|Warning|Exception)\b", re.I)
_TOPIC_STOP_WORDS = {
    "python", "python3", "파이썬", "pandas", "판다스", "dataframe", "데이터프레임",
    "error", "exception", "warning", "해결", "방법", "오류", "에러", "문제",
    "사용", "관련", "대한", "실행", "설치", "발생", "해결법",
    "how", "what", "when", "where", "with", "from", "into", "your",
    "this", "that", "the", "and", "for", "are", "was", "use", "using",
    "data", "frame", "column", "entire", "scalar", "guide", "tutorial",
}
_ERROR_ALIASES = {
    "settingwithcopywarning": (
        "settingwithcopywarning", "chained assignment", "chained_assignment",
        "copy-on-write", "copy on write", "view versus copy", "views versus copies",
        "슬라이스 복사본", "슬라이스 할당", "뷰와 복사본", "체이닝 할당", "연쇄 할당",
    ),
    "elasticsearchsecurityexception": (
        "elasticsearchsecurityexception", "x-pack security", "security exception",
        "authentication failed", "failed authentication", "unauthorized", "forbidden",
    ),
    "circuitbreakingexception": (
        "circuitbreakingexception", "circuit breaker", "parent data too large",
        "data too large", "memory circuit breaker",
    ),
    "modulenotfounderror": (
        "modulenotfounderror", "no module named", "module not found",
        "cannot find module", "failed to import",
    ),
    "sslerror": (
        "sslerror", "ssl certificate", "tls certificate",
        "certificate verify failed", "ssl handshake",
    ),
    "connecttimeouterror": (
        "connecttimeouterror", "connect timeout", "connection timeout",
        "timed out connecting", "request timeout",
    ),
}


def _normalized_match_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "").casefold()
    return re.sub(r"[^a-z0-9가-힣]+", "", value)


def _tokens(value: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    return {token for token in _TOKEN_RE.findall(normalized) if token not in _TOPIC_STOP_WORDS}


def _issue_aliases(source_context: str) -> list[tuple[str, ...]]:
    aliases: list[tuple[str, ...]] = []
    seen: set[str] = set()
    for marker in _ERROR_MARKER_RE.findall(source_context or ""):
        key = marker.casefold()
        if key in seen:
            continue
        seen.add(key)
        aliases.append(_ERROR_ALIASES.get(key, (marker,)))
    return aliases


def _ordered_topic_tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    out = []
    for token in _TOKEN_RE.findall(normalized):
        if token not in _TOPIC_STOP_WORDS and token not in out:
            out.append(token)
    return out


def evaluate_blog_relevance(
    *,
    query: str,
    relevance_context: str = "",
    topic_title: str = "",
    title: str = "",
    text: str = "",
) -> dict:
    """Return an auditable lexical relevance decision for one Korean blog article."""
    source_context = relevance_context.strip() or query
    anchor_text = topic_title.strip() or query
    topic_tokens = set(_tokens(anchor_text))
    candidate_title = _tokens(title)
    candidate_body = _tokens((text or "")[:5000])

    if len(topic_tokens) < 2:
        topic_tokens = _tokens(source_context)
    if len(topic_tokens) < 2:
        return {
            "relevant": False, "reason": "topic_terms_insufficient",
            "title_overlap": [], "body_overlap": [], "coverage": 0.0,
        }

    title_overlap = topic_tokens & candidate_title
    body_overlap = topic_tokens & candidate_body
    required_title_overlap = 2 if len(topic_tokens) >= 4 else 1
    title_matches = sorted(title_overlap)
    body_matches = sorted(body_overlap)
    coverage = len(title_overlap | body_overlap) / max(1, min(len(topic_tokens), 8))

    if len(title_overlap) < required_title_overlap:
        reason = "title_topic_terms_missing"
    elif len(body_overlap) < 2:
        reason = "body_topic_evidence_missing"
    else:
        candidate_opening = _normalized_match_text(f"{title}\n{(text or '')[:1800]}")
        missing_markers = []
        for alternatives in _issue_aliases(source_context):
            if not any(_normalized_match_text(item) in candidate_opening for item in alternatives):
                missing_markers.append(alternatives[0])
        if missing_markers:
            reason = "error_marker_missing"
        elif coverage < 0.30:
            reason = "topic_coverage_low"
        else:
            reason = "accepted"

    return {
        "relevant": reason == "accepted",
        "reason": reason,
        "title_overlap": title_matches,
        "body_overlap": body_matches,
        "coverage": round(coverage, 3),
    }


def is_relevant_blog_article(
    *,
    query: str,
    relevance_context: str = "",
    topic_title: str = "",
    title: str = "",
    text: str = "",
) -> bool:
    """Compatibility wrapper for callers that need a simple boolean decision."""
    return evaluate_blog_relevance(
        query=query,
        relevance_context=relevance_context,
        topic_title=topic_title,
        title=title,
        text=text,
    )["relevant"]


def blog_references(
    query: str,
    max_articles: int = 3,
    *,
    search_limit: int = 18,
    relevance_context: str = "",
    topic_title: str = "",
) -> list:
    """Search a wider result pool, then keep only articles that pass topic checks."""
    articles = []
    search_queries = [query.strip()]
    keyword_terms = _ordered_topic_tokens(topic_title or query)
    keyword_query = " ".join(keyword_terms[:6]) + " 오류 해결"
    if keyword_query.casefold() != search_queries[0].casefold():
        search_queries.append(keyword_query)

    total_limit = max(1, int(search_limit))
    per_query_limit = max(1, (total_limit + len(search_queries) - 1) // len(search_queries))
    started = time.perf_counter()
    hits = []
    seen_urls = set()
    for search_query in search_queries:
        for hit in search_blog_posts(search_query, limit=per_query_limit):
            url = str(hit.get("url") or "").strip()
            canonical = url.rstrip("/").casefold()
            if not canonical or canonical in seen_urls:
                continue
            seen_urls.add(canonical)
            hits.append(hit)
            if len(hits) >= total_limit:
                break
        if len(hits) >= total_limit:
            break
    search_seconds = time.perf_counter() - started

    rejected = {}
    unavailable = 0
    body_collected = 0
    processed = 0

    def _fetch(hit: dict) -> dict | None:
        try:
            return fetch_blog_article(hit["url"])
        except Exception:
            return None

    fetch_started = time.perf_counter()
    workers = min(4, len(hits)) if hits else 1
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="blog-reference") as executor:
        for start in range(0, len(hits), workers):
            batch = hits[start:start + workers]
            fetched = list(executor.map(_fetch, batch))
            for hit, article in zip(batch, fetched):
                processed += 1
                if not article:
                    unavailable += 1
                    continue
                body_collected += 1
                if not article["title"]:
                    article["title"] = hit["title"]
                decision = evaluate_blog_relevance(
                    query=query,
                    relevance_context=relevance_context,
                    topic_title=topic_title,
                    title=article["title"],
                    text=article["text"],
                )
                if not decision["relevant"]:
                    reason = decision["reason"]
                    rejected[reason] = rejected.get(reason, 0) + 1
                    continue
                article["relevance"] = decision
                articles.append(article)
                if len(articles) >= max_articles:
                    break
            if len(articles) >= max_articles:
                break
    fetch_seconds = time.perf_counter() - fetch_started

    reason_labels = {
        "title_topic_terms_missing": "제목 주제어 부족",
        "body_topic_evidence_missing": "본문 근거 부족",
        "error_marker_missing": "오류 단서 불일치",
        "topic_coverage_low": "주제 일치 범위 부족",
        "topic_terms_insufficient": "비교할 주제어 부족",
    }
    rejected_text = " · ".join(
        f"{reason_labels.get(reason, reason)} {count}건"
        for reason, count in sorted(rejected.items(), key=lambda item: (-item[1], item[0]))
    )
    details = [
        f"검색 {len(search_queries)}회 / 결과 {len(hits)}건",
        f"본문 읽기 성공 {body_collected}건",
        f"참고 채택 {len(articles)}건",
        f"관련성 제외 {sum(rejected.values())}건",
    ]
    if rejected_text:
        details.append(f"제외 이유: {rejected_text}")
    if unavailable:
        details.append(f"본문 읽기 실패 {unavailable}건")
    not_checked = max(0, len(hits) - processed)
    if not_checked:
        details.append(f"미확인 {not_checked}건")
    details.append(f"검색 {search_seconds:.1f}초 / 본문 확인 {fetch_seconds:.1f}초")
    print("[한국어 참고] " + " · ".join(details))
    return articles

