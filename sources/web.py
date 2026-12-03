"""
트러블슈팅 소재 수집 — GitHub 이슈 / StackOverflow
========================================================
파이썬이 먼저 실행해서 후보 목록(텍스트)을 만들고, 그걸 그대로 프롬프트에
박아 넣습니다. 에이전트에게 검색 툴 호출을 직접 맡기지 않는 이유는 로컬/소형
모델이 "툴 호출 -> 결과 반영" 왕복에서 자주 실패하기 때문입니다.

네트워크 실패는 전부 조용히 빈 리스트로 폴백합니다 — 소스 하나가 막혀도
파이프라인 전체가 죽지 않게.

각 후보/상세 정보에는 raw_body(이미지 추출용 원문)와 author(출처 표기용)를
같이 담아둡니다 — sources/images_capture.py가 이걸 가지고 실제 스크린샷을
다운로드합니다.
"""

import os
import html
import re
import time
import random
import datetime
import urllib.parse

from bs4 import BeautifulSoup

from sources import net

from sources.registry import (
    TROUBLESHOOTING_GITHUB_QUERY, TROUBLESHOOTING_MAX_AGE_YEARS,
    TROUBLESHOOTING_SEEDS, TROUBLESHOOTING_MIN_SCORE, TROUBLESHOOTING_EXCLUDED_TAGS,
    TROUBLESHOOTING_SEEDS_PER_RUN, TROUBLESHOOTING_PER_SEED,
    TROUBLESHOOTING_MAX_SEED_QUERIES, TROUBLESHOOTING_TARGET_CANDIDATES,
    TROUBLESHOOTING_BROAD_PAGESIZE, TROUBLESHOOTING_BROAD_MIN_SCORE,
    TROUBLESHOOTING_BROAD_LANES,
)

from verify.troubleshooting_eligibility import evaluate_troubleshooting_topic


def _get_json(url: str, headers: dict | None = None, timeout: int = 12):
    """실패하면 원인을 화면에 출력하고 None (sources/net.py 참고)."""
    return net.get_json(url, headers=headers, timeout=timeout)


def _github_headers() -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _strip_html(s: str) -> str:
    """StackOverflow HTML -> 텍스트. <pre>는 ``` 코드블록으로, <code>는 `백틱`으로 바꾸고 HTML 엔티티
    (&quot; &lt; 등)를 풀어준다. 그렇지 않으면 코드가 &lt;...&gt;로 남아서 Writer 컨텍스트가 지저분해진다."""
    if not s:
        return ""
    soup = BeautifulSoup(s, "html.parser")
    for pre in soup.find_all("pre"):
        pre.replace_with("\n```\n" + pre.get_text().strip("\n") + "\n```\n")
    for code in soup.find_all("code"):
        code.replace_with(f"`{code.get_text()}`")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(["p", "li", "h1", "h2", "h3", "blockquote"]):
        tag.append("\n")
    return re.sub(r"\n{3,}", "\n\n", soup.get_text()).strip()


def _unescape(s):
    """StackExchange API는 제목/이름을 HTML 엔티티로 인코딩해서 준다(&quot; 등)."""
    return html.unescape(s) if isinstance(s, str) else s


def github_issue_common_errors(limit: int = 6) -> list:
    """제목에 error가 들어가고 댓글이 많이 달린 이슈 = 여러 사람이 실제로
    부딪힌 문제일 가능성이 높음."""
    since = (datetime.date.today() - datetime.timedelta(days=365 * TROUBLESHOOTING_MAX_AGE_YEARS)).isoformat()
    url = (
        "https://api.github.com/search/issues"
        f"?q={TROUBLESHOOTING_GITHUB_QUERY}+created:>{since}&sort=reactions&order=desc&per_page={limit}"
    )
    data = _get_json(url, headers=_github_headers())
    if not data:
        return []
    out = []
    for item in data.get("items", []):
        if not item.get("title"):
            continue
        if (item.get("user") or {}).get("type") == "Bot":
            continue
        raw_body = item.get("body") or ""
        eligibility = evaluate_troubleshooting_topic(
            item.get("title", ""), raw_body, source_type="GitHubIssue"
        )
        if not eligibility["eligible"]:
            continue
        out.append({
            "source": "GitHubIssue",
            "title": item.get("title", ""),
            "signal": f"💬{item.get('comments', 0)}",
            "link": item.get("html_url"),
            "body_excerpt": raw_body[:1200],  # LLM 컨텍스트용 (에러 원문이 잘리지 않을 정도로)
            "raw_body": raw_body,              # 이미지 추출용 (원문 그대로)
            "topic_eligibility": eligibility,
            "author": (item.get("user") or {}).get("login"),
            "meta": "{} · {} · {}".format(
                (item.get("repository_url") or "").split("/repos/")[-1] or "repo?",
                (item.get("created_at") or "")[:4] or "연도?",
                item.get("state", ""),
            ),
        })
    return out


def _stackexchange_get(url: str) -> list:
    key = os.getenv("STACKEXCHANGE_KEY")
    if key:
        url += f"&key={key}"
    data = _get_json(url, headers={"Accept": "application/json"})
    return (data or {}).get("items", [])


def stackoverflow_common_errors(limit: int = 6) -> list:
    """채택 답변이 있는 'error' 질문 — 원인+해결이 둘 다 확보되는 소재."""
    url = (
        "https://api.stackexchange.com/2.3/search/advanced"
        "?order=desc&sort=hot&q=error&accepted=True&answers=1&tagged=python&nottagged=" + urllib.parse.quote(TROUBLESHOOTING_EXCLUDED_TAGS) + "&min=10"
        f"&site=stackoverflow&pagesize={limit}&filter=withbody"
    )
    items = _stackexchange_get(url)
    out = []
    for item in items:
        if not item.get("title"):
            continue
        raw_body = item.get("body") or ""  # StackExchange filter=withbody는 HTML로 줌
        body_text = _strip_html(raw_body)
        eligibility = evaluate_troubleshooting_topic(
            item.get("title", ""), body_text, source_type="StackOverflow"
        )
        if not eligibility["eligible"]:
            continue
        out.append({
            "source": "StackOverflow",
            "title": item.get("title", ""),
            "signal": f"👀{item.get('view_count', 0)}",
            "link": item.get("link"),
            "body_excerpt": body_text[:1200],
            "raw_body": raw_body,
            "topic_eligibility": eligibility,
            "author": (item.get("owner") or {}).get("display_name"),
            "meta": "StackOverflow · {} · score {}".format(
                datetime.datetime.fromtimestamp(item.get("creation_date", 0)).year if item.get("creation_date") else "연도?",
                item.get("score", "?"),
            ),
        })
    return out


def _title_matches_seed(title: str, seed: str) -> bool:
    """q 검색은 본문/답변에 단어만 들어 있어도 걸려서 에러와 무관한 인기 질문이 섞인다
    (실제로 'What does if __name__ == "__main__" do?'가 나왔음). 시드의 핵심 단어가 제목에
    60% 이상 들어 있는 질문만 인정한다."""
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9_]{4,}", seed)]
    if not words:
        return True
    tl = title.lower()
    return sum(1 for w in words if w in tl) / len(words) >= 0.6


def stackoverflow_for_seed(seed: str, limit: int = 4, min_score: int | None = None, relaxed_title: bool = False) -> list:
    """시드(에러 메시지/증상)로 검색 — 파이썬 태그, 채택 답변 있음, 추천 수 높은 순.
    흔하고 검증된 Q&A만 나오게 하는 용도라 연도 제한은 두지 않음(파이썬 에러는 시간이
    지나도 유효한 경우가 대부분이고, 파이썬2 글은 태그로 제외)."""
    params = {
        "order": "desc", "sort": "votes", "q": seed, "accepted": "True", "answers": "1",
        "tagged": "python", "nottagged": TROUBLESHOOTING_EXCLUDED_TAGS,
        "min": str(TROUBLESHOOTING_MIN_SCORE if min_score is None else min_score),
        "site": "stackoverflow", "pagesize": "20", "filter": "withbody",
    }
    url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode(params)
    out = []
    for item in _stackexchange_get(url):
        title = _unescape(item.get("title", ""))
        if not title:
            continue
        if not _title_matches_seed(title, seed):
            if not relaxed_title:
                continue
            seed_terms = [w.lower() for w in re.findall(r"[A-Za-z0-9_]{4,}", seed)]
            title_terms = set(re.findall(r"[A-Za-z0-9_]{4,}", title.lower()))
            if not any(term in title_terms for term in seed_terms):
                continue
        if len(out) >= limit:
            break
        raw_body = item.get("body") or ""
        body_text = _strip_html(raw_body)
        eligibility = evaluate_troubleshooting_topic(
            title, body_text, source_type="StackOverflow"
        )
        if not eligibility["eligible"]:
            continue
        year = datetime.datetime.fromtimestamp(item["creation_date"]).year if item.get("creation_date") else "연도?"
        out.append({
            "source": "StackOverflow",
            "title": title,
            "signal": f"👍{item.get('score', '?')} 👀{item.get('view_count', 0)}",
            "link": item.get("link"),
            "body_excerpt": body_text[:1500],
            "raw_body": raw_body,
            "topic_eligibility": eligibility,
            "author": _unescape((item.get("owner") or {}).get("display_name")),
            "meta": f"StackOverflow · {year} · score {item.get('score', '?')} · seed: {seed}",
            "seed": seed,
        })
    return out


def _looks_like_python_error_title(title: str) -> bool:
    patterns = (
        "error", "exception", "warning", "cannot import", "no module named",
        "not callable", "not subscriptable", "not iterable", "has no attribute",
        "list index out of range", "keyerror", "typeerror", "valueerror",
        "attributeerror", "importerror", "modulenotfounderror", "syntaxerror",
        "indentationerror", "unboundlocalerror", "unicode", "settingwithcopy",
    )
    lower = (title or "").casefold()
    return any(pattern in lower for pattern in patterns)


def _looks_like_python_problem_title(title: str, body: str = "") -> bool:
    """Compatibility wrapper: a troubleshooting candidate needs an observable problem."""
    return bool(evaluate_troubleshooting_topic(title, body).get("eligible"))


def _broad_discovery_page(lane: str) -> tuple[int, list[dict] | None]:
    """Fetch one rotating page from the full Python Q&A corpus.

    Page cursors are persisted locally so later runs explore different parts of
    Stack Overflow instead of repeatedly sampling only the top popular page.
    """
    import json
    from config import OUTPUT_DIR

    state_path = OUTPUT_DIR / "troubleshooting_discovery_state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        if not isinstance(state, dict):
            state = {}
    except (ValueError, OSError):
        state = {}

    if state.get(f"{lane}_exhausted"):
        return max(1, int(state.get(lane, 25) or 25)), []

    page = max(1, min(25, int(state.get(lane, 1) or 1)))
    params = {
        "order": "desc",
        "sort": lane,
        "accepted": "True",
        "answers": "1",
        "tagged": "python",
        "nottagged": TROUBLESHOOTING_EXCLUDED_TAGS,
        "site": "stackoverflow",
        "pagesize": str(TROUBLESHOOTING_BROAD_PAGESIZE),
        "page": str(page),
        "filter": "withbody",
    }
    if lane == "votes":
        params["min"] = str(TROUBLESHOOTING_BROAD_MIN_SCORE)
    elif lane == "creation":
        params["fromdate"] = str(int((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=365 * 6)).timestamp()))

    url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode(params)
    key = os.getenv("STACKEXCHANGE_KEY")
    if key:
        url += f"&key={urllib.parse.quote(key)}"
    data = _get_json(url, headers={"Accept": "application/json"})
    if data is None or not isinstance(data.get("items"), list):
        return page, None

    # Stack Exchange documents page 25 as the anonymous-access ceiling.
    # Do not wrap to page 1 after the end; that would repeatedly rediscover old topics.
    has_more = bool(data.get("has_more", False))
    if page >= 25 or not has_more:
        state[f"{lane}_exhausted"] = True
        state[lane] = page
    else:
        state[lane] = page + 1
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(state_path)

    candidates = []
    for item in data["items"]:
        if not item.get("accepted_answer_id"):
            continue
        title = _unescape(item.get("title", ""))
        body = item.get("body") or ""
        body_text = _strip_html(body)
        eligibility = evaluate_troubleshooting_topic(
            title, body_text, source_type="StackOverflow"
        )
        if not title or not eligibility["eligible"]:
            continue
        score = int(item.get("score") or 0)
        if lane != "votes" and score < 2:
            continue
        year = datetime.datetime.fromtimestamp(
            item.get("creation_date", 0), tz=datetime.timezone.utc
        ).year if item.get("creation_date") else "연도?"
        tags = item.get("tags") or []
        candidates.append({
            "source": "StackOverflow",
            "title": title,
            "signal": f"👍{score} 👀{item.get('view_count', 0)}",
            "link": item.get("link"),
            "body_excerpt": body_text[:1500],
            "raw_body": body,
            "author": _unescape((item.get("owner") or {}).get("display_name")),
            "meta": f"StackOverflow · {year} · score {score} · tags: {', '.join(tags[:6])} · broad:{lane}:page{page}",
            "seed": f"broad:{lane}",
            "topic_eligibility": eligibility,
            "accepted_answer_id": item.get("accepted_answer_id"),
        })
    return page, candidates


def stackoverflow_seed_candidates(
    exclude_links: set[str] | None = None,
    existing_topics: list[dict] | None = None,
) -> list:
    """Combine targeted seed searches with rotating, corpus-wide Python Q&A discovery."""
    from history import _canonical_link
    from verify.topic_dedup import find_duplicate_topic

    excluded = {_canonical_link(link) for link in (exclude_links or set())}
    existing = list(existing_topics or [])
    seeds = list(TROUBLESHOOTING_SEEDS)
    random.shuffle(seeds)
    initial_count = min(TROUBLESHOOTING_SEEDS_PER_RUN, len(seeds))
    query_limit = min(TROUBLESHOOTING_MAX_SEED_QUERIES, len(seeds))
    out: list[dict] = []
    seen: set[str] = set()
    accepted_records: list[dict] = []
    queried = 0
    skipped_used = 0
    skipped_duplicate = 0

    def add_candidate(candidate: dict) -> None:
        nonlocal skipped_used, skipped_duplicate
        title = str(candidate.get("title") or "").strip()
        link = candidate.get("link")
        canonical = _canonical_link(link)
        if not title or not canonical or canonical in seen:
            return
        if canonical in excluded:
            skipped_used += 1
            seen.add(canonical)
            return
        duplicate = find_duplicate_topic(title, link, [*existing, *accepted_records])
        if duplicate:
            skipped_duplicate += 1
            seen.add(canonical)
            return
        seen.add(canonical)
        out.append(candidate)
        accepted_records.append({"title": title, "link": link})

    for index, seed in enumerate(seeds[:query_limit]):
        queried += 1
        relaxed = index >= initial_count
        min_score = TROUBLESHOOTING_MIN_SCORE if not relaxed else min(5, TROUBLESHOOTING_MIN_SCORE)
        results = stackoverflow_for_seed(
            seed,
            limit=max(TROUBLESHOOTING_PER_SEED, 6),
            min_score=min_score,
            relaxed_title=relaxed,
        )
        for candidate in results:
            add_candidate(candidate)
        if len(out) >= TROUBLESHOOTING_TARGET_CANDIDATES:
            break

    broad_pages: list[str] = []
    if len(out) < TROUBLESHOOTING_TARGET_CANDIDATES:
        # The static seed set is only a starting point. Sweep accepted-answer Python
        # questions by votes, recent activity, and creation date, with persisted pages.
        for lane in TROUBLESHOOTING_BROAD_LANES:
            page, candidates = _broad_discovery_page(lane)
            if candidates is None:
                print(f"[트러블슈팅 후보] 전체 검색 실패: sort={lane}, page={page}")
                continue
            broad_pages.append(f"{lane}:{page}")
            for candidate in candidates:
                add_candidate(candidate)
                if len(out) >= TROUBLESHOOTING_TARGET_CANDIDATES:
                    break
            if len(out) >= TROUBLESHOOTING_TARGET_CANDIDATES:
                break

    print(
        f"[트러블슈팅 후보] 시드 검색 {queried}/{len(seeds)}개 + 전체 Python Q&A "
        f"{','.join(broad_pages) if broad_pages else '미실행'}; "
        f"고유 후보 {len(out)}개, 이미 사용한 링크 {skipped_used}개, "
        f"기존 주제와 의미상 중복 {skipped_duplicate}개 제외"
    )
    if not out:
        print(
            "[트러블슈팅 후보] 이번 검색 페이지에서 새 후보를 찾지 못했습니다. "
            "전역 후보가 고갈된 것은 아니며 다음 실행에서는 다른 페이지를 탐색합니다."
        )
    return out


# =====================================================================
# 선택된 후보의 "해결까지 포함한" 상세 정보 가져오기 — Scout가 하나를 고른 뒤,
# Writer에게 줄 컨텍스트를 채우는 용도 (질문/이슈 본문만으로는 해결책이 없는
# 경우가 많아서, 채택 답변/코멘트까지 같이 가져옵니다)
# =====================================================================
def stackoverflow_answer_detail(question_link: str, max_chars: int = 2500) -> dict:
    """반환: {"text": LLM용 요약 텍스트, "raw_body": 이미지 추출용 원문 HTML, "author": str|None}"""
    empty = {"text": "", "raw_body": "", "author": None}
    m = re.search(r"stackoverflow\.com/questions/(\d+)", question_link or "")
    if not m:
        return empty
    qid = m.group(1)
    url = (
        f"https://api.stackexchange.com/2.3/questions/{qid}/answers"
        f"?order=desc&sort=votes&site=stackoverflow&filter=withbody"
    )
    items = _stackexchange_get(url)
    if not items:
        return empty
    accepted = next((a for a in items if a.get("is_accepted")), items[0])
    raw_body = accepted.get("body", "")
    return {
        "text": _strip_html(raw_body)[:max_chars],
        "raw_body": raw_body,
        "author": _unescape((accepted.get("owner") or {}).get("display_name")),
    }


def github_issue_comments_detail(issue_link: str, limit: int = 5, max_chars: int = 1500) -> dict:
    """반환: {"text": LLM용 요약 텍스트, "raw_body": 이미지 추출용 원문(코멘트 전체 결합), "author": str|None(첫 코멘트 작성자)}"""
    empty = {"text": "", "raw_body": "", "author": None}
    m = re.search(r"github\.com/([^/]+)/([^/]+)/issues/(\d+)", issue_link or "")
    if not m:
        return empty
    owner, repo, number = m.groups()
    url = f"https://api.github.com/repos/{owner}/{repo}/issues/{number}/comments?per_page={limit}"
    data = _get_json(url, headers=_github_headers())
    if not data:
        return empty
    bodies = [(c.get("body") or "") for c in data[:limit]]
    combined_raw = "\n---\n".join(bodies)
    combined_text = "\n---\n".join(b[:400] for b in bodies)
    first_author = (data[0].get("user") or {}).get("login") if data else None
    return {"text": combined_text[:max_chars], "raw_body": combined_raw, "author": first_author}

def fetch_existing_troubleshooting_candidate(link: str) -> dict | None:
    """Re-fetch the original Stack Overflow question or GitHub issue for draft maintenance."""
    value = str(link or "").strip()
    so_match = re.search(r"stackoverflow\.com/questions/(\d+)", value, re.I)
    if so_match:
        question_id = so_match.group(1)
        url = (
            f"https://api.stackexchange.com/2.3/questions/{question_id}"
            "?site=stackoverflow&filter=withbody"
        )
        items = _stackexchange_get(url)
        if not items:
            return None
        item = items[0]
        raw_body = item.get("body") or ""
        body = _strip_html(raw_body)
        title = _unescape(item.get("title") or "")
        if not title or not body.strip():
            return None
        owner = (item.get("owner") or {}).get("display_name")
        return {
            "source": "StackOverflow",
            "title": title,
            "link": item.get("link") or value,
            "body_excerpt": body[:6000],
            "raw_body": raw_body,
            "author": _unescape(owner),
            "meta": (
                f"score={item.get('score', 0)}; answers={item.get('answer_count', 0)}; "
                f"tags={', '.join(item.get('tags') or [])}"
            ),
        }

    gh_match = re.search(r"github\.com/([^/]+)/([^/]+)/issues/(\d+)", value, re.I)
    if gh_match:
        owner, repository, number = gh_match.groups()
        api_url = (
            f"https://api.github.com/repos/{owner}/{repository}/issues/{number}"
        )
        item = _get_json(api_url, headers=_github_headers(), timeout=20)
        if not isinstance(item, dict) or item.get("message") or item.get("pull_request"):
            return None
        raw_body = str(item.get("body") or "")
        title = _unescape(item.get("title") or "")
        if not title or not raw_body.strip():
            return None
        labels = [
            str(label.get("name") or "")
            for label in item.get("labels", [])
            if isinstance(label, dict) and label.get("name")
        ]
        return {
            "source": "GitHub",
            "title": title,
            "link": item.get("html_url") or value,
            "body_excerpt": raw_body[:6000],
            "raw_body": raw_body,
            "author": (item.get("user") or {}).get("login"),
            "meta": (
                f"repository={owner}/{repository}; state={item.get('state', 'unknown')}; "
                f"labels={', '.join(labels)}"
            ),
        }
    return None

