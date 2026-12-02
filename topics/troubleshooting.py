"""
코드 트러블슈팅 — 파이썬/라이브러리에서 흔하게 만나는 에러 (구조화 노트)
========================================================================
소재: sources/registry.py의 TROUBLESHOOTING_SEEDS(흔한 에러 목록)에서 무작위로 골라
StackOverflow의 "채택 답변 + 높은 추천 수" Q&A를 후보로 삼습니다. 해결책이 없는 글을
쓰게 되는 문제(예: "접근 권한 대기")를 막으려고 답변이 실제로 있는 후보만 씁니다.
보조: 티스토리/velog의 한국어 글은 정확한 주제 일치가 확인된 텍스트만 참고합니다. 이미지 후보로는 사용하지 않습니다.
섹션: 현상 / 원인 / 해결 방법 / 다른 해결 방법 / 추가 참고사항
출처는 글 맨 아래 "출처" 섹션에 한꺼번에 표기됩니다.
"""

from config import OUTPUT_DIR
import history
from sources.registry import (
    TROUBLESHOOTING_USE_GITHUB, TROUBLESHOOTING_GITHUB_MAX_CANDIDATES,
    BLOG_MAX_ARTICLES,
)
from sources.web import (
    stackoverflow_seed_candidates, stackoverflow_common_errors,
    github_issue_common_errors, stackoverflow_answer_detail,
    github_issue_comments_detail, _strip_html,
)
from sources import net
from sources.blogs import blog_references
from sources.images_capture import capture_images
from verify.troubleshooting_eligibility import evaluate_troubleshooting_topic
from topics._common import TopicSpec, run_topic

KEY = "troubleshooting"
LABEL = "코드 트러블슈팅"
SECTION_NAMES = ["현상", "원인", "해결 방법", "다른 해결 방법", "추가 참고사항"]
MIN_ANSWER_CHARS = 80   # 답변 본문이 이보다 짧으면 해결 단서가 없다고 보고 건너뜀


def _gather_candidates() -> list:
    seed_candidates = stackoverflow_seed_candidates(
        exclude_links=history.used_links(KEY),
        existing_topics=history.known_topics(KEY),
    )
    broad_candidates = stackoverflow_common_errors(limit=8)
    github_candidates = (
        github_issue_common_errors(limit=TROUBLESHOOTING_GITHUB_MAX_CANDIDATES)
        if TROUBLESHOOTING_USE_GITHUB else []
    )

    # Interleave discovery sources so the first Scout window is not monopolized
    # by one source, while retaining extra candidates as a fallback pool.
    pools = [seed_candidates, broad_candidates, github_candidates]
    candidates = []
    for index in range(max((len(pool) for pool in pools), default=0)):
        for pool in pools:
            if index < len(pool):
                candidates.append(pool[index])

    print(
        f"[트러블슈팅 후보] Stack Overflow 시드/전체 검색 {len(seed_candidates)}개, "
        f"일반 오류 검색 {len(broad_candidates)}개, GitHub closed issue {len(github_candidates)}개"
    )
    return candidates

PANDAS_COW_DOC_URL = "https://pandas.pydata.org/docs/user_guide/copy_on_write.html"


def _load_official_reference(chosen: dict) -> dict:
    """Fetch current pandas CoW docs for pandas slice/chained-assignment topics."""
    haystack = " ".join(str(chosen.get(key, "")) for key in ("title", "seed", "meta", "body_excerpt")).casefold()
    is_pandas_topic = (
        "pandas" in haystack
        or "settingwithcopy" in haystack
        or "chained-assignment" in haystack
    )
    if not is_pandas_topic:
        return {}

    try:
        html_text = net.get_text(PANDAS_COW_DOC_URL, timeout=15, quiet=True)
    except Exception as exc:
        print(f"[pandas 공식 문서 수집 실패, 원문 자료로 계속 진행] {type(exc).__name__}: {str(exc)[:180]}")
        return {}
    if not html_text:
        print(f"[pandas 공식 문서 누락] {PANDAS_COW_DOC_URL} 응답이 비어 있습니다. 이번 글은 현재 버전 근거 없이 작성됩니다.")
        return {}

    clean = _strip_html(html_text)
    # The version history appears BEFORE the "Previous behavior" heading.
    # Start at the introductory CoW note so 1.5.0 / 2.0 / 2.1 / 3.0 are all retained.
    start = clean.find("Copy-on-Write is now the default")
    if start < 0:
        start = clean.find("Copy-on-Write was first introduced")
    if start < 0:
        print("[pandas 공식 문서 누락] 버전 안내 문구를 찾지 못했습니다. 이전 동작 설명만으로 현재 버전을 추정하지 않습니다.")
        return {}
    end = clean.find("Read-only NumPy arrays", start if start >= 0 else 0)
    if start < 0 or end <= start:
        print("[pandas 공식 문서 누락] Copy-on-Write 버전 안내 구간을 추출하지 못했습니다.")
        return {}
    excerpt = clean[start:end].strip()[:9000]
    if len(excerpt) < 300:
        print("[pandas 공식 문서 누락] 추출된 근거가 너무 짧아 검수 자료로 사용하지 않습니다.")
        return {}

    return {
        "platform": "pandas 공식 문서",
        "title": "Copy-on-Write (CoW)",
        "url": PANDAS_COW_DOC_URL,
        "text": excerpt,
    }


def _build_context(chosen: dict) -> dict:
    empty = {"context_text": "", "source_url": None}
    link = chosen.get("link", "")
    is_so = "stackoverflow.com" in link
    platform = "StackOverflow" if is_so else "GitHub"

    # Re-check the original question/issue immediately before collecting answers,
    # images, or asking the Writer. An accepted answer cannot create a symptom
    # that the question itself never reported.
    eligibility_result = evaluate_troubleshooting_topic(
        chosen.get("title", ""),
        chosen.get("body_excerpt", ""),
        source_type=platform,
    )
    topic_eligibility = {
        "eligible": eligibility_result["eligible"],
        "reason": eligibility_result["reason"],
        "signals": eligibility_result["signals"],
        "source_type": eligibility_result["source_type"],
    }
    if not topic_eligibility["eligible"]:
        print(
            f"[트러블슈팅 주제 부적합] '{str(chosen.get('title', ''))[:80]}': "
            f"{topic_eligibility['reason']}"
        )
        return {
            **empty,
            "topic_eligibility": topic_eligibility,
        }

    if is_so:
        detail = stackoverflow_answer_detail(link)
    elif "github.com" in link:
        detail = github_issue_comments_detail(link)
    else:
        return empty

    answer_text = detail["text"]
    if len(answer_text) < MIN_ANSWER_CHARS:
        return empty   # 해결 단서가 없는 후보는 쓰지 않음

    official_reference = _load_official_reference(chosen)
    parts = [f"제목: {chosen['title']}", f"출처: {link}"]
    if chosen.get("meta"):
        parts.append(f"메타: {chosen['meta']}")
    if chosen.get("body_excerpt"):
        parts += ["", "질문/원문 내용:", chosen["body_excerpt"]]
    parts += ["", "채택 답변/코멘트(해결 단서):", answer_text]
    if official_reference:
        parts += [
            "",
            f"[최신 공식 문서: {official_reference['title']}] ({official_reference['url']})",
            "아래 공식 문서는 StackOverflow 질문보다 최신일 수 있습니다. 버전별 동작 차이를 확인할 때 우선 근거로 사용하세요.",
            official_reference["text"],
        ]

    source_combined = "\n".join([
        str(chosen.get("title", "")),
        str(chosen.get("body_excerpt", "")),
        answer_text,
    ])
    is_pandas_copy_warning = (
        "pandas" in source_combined.casefold()
        and "settingwithcopywarning" in source_combined.casefold()
    )
    if is_pandas_copy_warning:
        source_note = (
            "원문 해석상 주의: StackOverflow 질문의 실제 연산은 df['quantity'] *= -1 이며 "
            "질문자는 pandas 0.16.2를 사용했다고 밝혔다. 질문에는 df 생성 과정이 나오지 않는다. "
            "댓글과 답변은 df가 상위 DataFrame에서 필터링된 슬라이스였을 가능성을 지적하고, "
            "독립된 부분 데이터가 목적이면 슬라이스를 만드는 시점에 .copy()를 적용하라고 설명한다. "
            "df[['quantity']] 자체가 원문 경고를 재현한다고 지어내지 말 것. "
            "상위 DataFrame을 수정하려면 original_df.loc[mask, 'quantity']에 직접 할당하고, "
            "독립된 부분 데이터가 목적이면 df = original_df.loc[mask].copy() 후 수정할 것. "
            "Copy-on-Write 도입/기본값 전환의 pandas 버전을 공식 문서와 일치시킬 것."
        )
        if official_reference:
            source_note += (
                "공식 문서는 Copy-on-Write가 1.5.0에서 처음 도입되었고, 2.0/2.1에서 지원이 확대되었으며, "
                "3.0에서 기본이자 유일한 모드가 되었다고 설명한다. 이 순서를 바꾸지 말 것."
            )
        else:
            source_note += (
                "현재 공식 문서를 가져오지 못했다. 따라서 Copy-on-Write의 최초 도입 버전이나 "
                "현재 기본값 전환 버전을 단정하지 말고, 버전별 동작은 확인되지 않았다고 명시하거나 생략할 것."
            )
        parts += ["", "[원문 기반 편집 메모 — 본문에 그대로 복사하지 말고 정확한 설명에 활용]", source_note]

    q_author, a_author = chosen.get("author"), detail.get("author")
    author = ", ".join(x for x in (f"{q_author}(질문)" if q_author else None,
                                   f"{a_author}(답변)" if a_author else None) if x) or None
    sources = [{"platform": platform, "title": chosen["title"], "url": link, "author": author}]
    if official_reference:
        sources.append({
            "platform": official_reference["platform"],
            "title": official_reference["title"],
            "url": official_reference["url"],
        })

    # 이미지 후보는 질문/이슈 원문과 해결 답변에서만 수집한다.
    # 보조 블로그 이미지가 검색 결과 순서에 따라 현상/해결 섹션에 배정되던 경로를 제거한다.
    image_items = [
        {
            "section": "현상",
            "raw_body": chosen.get("raw_body", ""),
            "source_url": link,
            "source_title": chosen.get("title", ""),
            "context_text": chosen.get("body_excerpt", ""),
            "platform": platform,
            "author": q_author,
        },
        {
            "section": "해결 방법",
            "raw_body": detail.get("raw_body", ""),
            "source_url": link,
            "source_title": chosen.get("title", ""),
            "context_text": answer_text,
            "platform": platform,
            "author": a_author,
        },
    ]

    # 한국어 블로그는 정확한 주제 제목과 본문 근거가 함께 일치할 때만
    # 텍스트 보조 자료로 사용한다. 블로그에서 가져온 이미지는 Writer/Renderer에 전달하지 않는다.
    third_party = False
    blog_relevance_context = "\n".join([
        str(chosen.get("title", "")),
        str(chosen.get("body_excerpt", "")),
        answer_text,
    ])
    try:
        articles = blog_references(
            f"파이썬 {chosen['title']} 해결",
            max_articles=BLOG_MAX_ARTICLES,
            relevance_context=blog_relevance_context,
            topic_title=chosen.get("title", ""),
        )
    except Exception as e:  # 네트워크/파싱 어떤 이유든 블로그 때문에 전체가 멈추면 안 됨
        print(f"[블로그 참고 자료 수집 실패, 건너뜀] {e}")
        articles = []
    for n, art in enumerate(articles, 1):
        parts += ["", f"[한국어 블로그 참고 {n}: {art['platform']} - {art['title']}] (문장을 베끼지 말고 참고만)",
                  art["text"][:1800]]
        sources.append({"platform": art["platform"], "title": art["title"], "url": art["url"], "author": art["author"]})
        third_party = True

    slug_hint = "".join(ch for ch in chosen["title"] if ch.isalnum())[:20].lower() or "note"
    image_audit = []
    images = capture_images(
        items=image_items,
        out_dir=OUTPUT_DIR / KEY / "images",
        slug_hint=slug_hint,
        topic_title=chosen.get("title", ""),
        topic_context=blog_relevance_context,
        audit=image_audit,
    )

    # Give the Verifier primary evidence plus clearly labeled secondary references.
    review_parts = [
        f"1차 출처 플랫폼: {platform}",
        f"1차 출처 제목: {chosen['title']}",
        f"1차 출처 URL: {link}",
    ]
    if chosen.get("meta"):
        review_parts.append(f"원문 메타데이터: {chosen['meta']}")
    if chosen.get("body_excerpt"):
        review_parts += ["원문 질문/이슈 본문:", chosen["body_excerpt"][:3000]]
    review_parts += ["채택 답변/해결 코멘트:", answer_text[:3500]]
    if official_reference:
        review_parts += [
            f"공식 문서: {official_reference['title']}",
            f"공식 문서 URL: {official_reference['url']}",
            "공식 문서 발췌:",
            official_reference["text"][:9000],
        ]
    elif is_pandas_copy_warning:
        review_parts += [
            "현재 공식 문서 조회 상태: pandas 공식 Copy-on-Write 문서를 가져오지 못했다.",
            "따라서 Copy-on-Write의 최초 도입 버전이나 현재 기본값 전환 버전에 대한 단정은 근거가 없다. 해당 주장은 생략하거나 확인되지 않았다고 표시한다.",
        ]
    # Deterministic troubleshooting checks use only primary/official evidence.
    # The LLM Verifier additionally receives every secondary source shown to the Writer,
    # explicitly marked as lower-priority, so unsupported claims can be traced.
    review_context = "\n\n".join(review_parts)
    verifier_parts = list(review_parts)
    for n, art in enumerate(articles, 1):
        verifier_parts += [
            "",
            f"[보조 참고 자료 {n}: {art['platform']} - {art['title']}]",
            f"URL: {art['url']}",
            "주의: 이 자료는 제3자 보조 자료이며 1차 Q&A 및 공식 문서보다 우선하지 않습니다. "
            "내용이 충돌하면 1차 Q&A의 당시 조건과 공식 문서의 현재 동작을 우선하고, "
            "보조 자료만으로 핵심 기술 사실을 단정하지 마세요.",
            art["text"][:1800],
        ]
    verifier_context = "\n\n".join(verifier_parts)
    return {"context_text": "\n".join(parts), "source_url": link, "sources": sources,
            "images": images, "image_audit": image_audit, "third_party": third_party,
            "topic_eligibility": topic_eligibility,
            "review_context": review_context, "verifier_context": verifier_context}


SPEC = TopicSpec(
    key=KEY,
    label=LABEL,
    category_prefix="[트러블슈팅]",
    tag="Troubleshooting",
    section_names=SECTION_NAMES,
    gather_candidates=_gather_candidates,
    scout_criteria=(
        "아래 후보는 StackOverflow/GitHub에서 수집한 Python 문제 사례다. 먼저 원문 질문/이슈 자체에 "
        "실제 오류, 실패, 예상과 다른 결과, 재현 가능한 동작 문제, 명시적인 성능/자원 증상이 있는지 확인한다. "
        "정상적인 사용법·구현 방법·일반 개념을 묻는 질문은 선택하지 않는다. 채택 답변이 있다는 사실만으로 "
        "트러블슈팅 소재가 되는 것은 아니다. 원문에 없는 느린 실행, 메모리 문제, 장애 증상을 만들어내지 말 것. "
        "문제의 재현 조건과 해결 근거가 코드로 설명 가능하고 지금도 유효한 후보를 우선한다."
    ),
    writer_role="파이썬 트러블슈팅 노트 작성자",
    writer_goal="주어진 자료를 바탕으로 현상-원인-해결 구조의 명확한 파이썬 에러 해결 노트를 작성한다",
    writer_backstory=(
        "파이썬 개발자들이 자주 겪는 에러를 현상-원인-해결 구조로 정리해 레퍼런스 문서처럼 "
        "제공하는 작성자. 장황한 설명 없이 핵심만, 실제로 따라 하면 해결되는 코드로 전달한다."
    ),
    reviewer_role="기술 문서 검수자",
    reviewer_goal="노트가 정확하고 실용적이며 발행 가능한 수준인지 검토한다",
    reviewer_checklist=(
        "원문에서 확인되는 증상과 오류 조건을 정확히 설명했는가, 원인 설명이 Python/라이브러리 동작과 일치하는가, "
        "주 해결 코드가 실제 오류 원인을 제거하고 자료형·입력·출력에 맞는가, "
        "대안이 있다면 적용 조건과 첫 해결책과의 차이를 정확히 설명했는가, "
        "버전·환경·위험한 시스템 변경 명령을 근거와 함께 안전하게 설명했는가. "
        "Python 코드의 오류는 실패 사유지만 REPL, traceback, 출력, 흐름도는 해당 언어 펜스로 구분한다. "
        "변수명을 바꾼 합리적인 수정이나 선택적인 추가 설명 부족은 실패 사유가 아니다."
    ),
    build_context=_build_context,
    category_prefix_en="[Troubleshooting]",
    section_names_en=("Symptom", "Cause", "Solution", "Alternative Solutions", "Additional Notes"),
    code_required_sections=("현상", "해결 방법"),
    max_rounds=3,
    revision_guidance=(
        "현상·원인·해결 방법이 하나의 흐름으로 연결되는지 다시 확인할 것. "
        "원문 질문과 채택 답변의 실제 입력, 자료형, 오류 조건을 먼저 대조하고 최소 재현 예시가 같은 문제를 일으키는지 확인할 것. "
        "Python 코드 펜스에는 실행 가능한 코드만 두고, 대화형 프롬프트는 pycon, 오류 출력은 text, 설명용 흐름은 flow로 분리할 것. "
        "수정 코드는 잘못된 동작을 직접 바로잡아야 하며, 변수명이나 API를 바꾸는 경우 바뀐 데이터 흐름과 이유가 설명되면 허용할 것. "
        "대안은 실제로 다른 적용 조건이나 trade-off가 있을 때만 제시하고, 첫 방법과 동등하지 않은 동작을 같은 해결책처럼 소개하지 말 것. "
        "버전·환경·명령어는 제공된 원문과 현재 공식 문서로 확인하고, 시스템 설정을 바꾸는 절차는 영향 범위와 되돌리는 방법을 함께 설명할 것. "
        "근거가 부족한 주변 설명은 추측하지 말고 생략하거나 조건부로 표현할 것."
    ),
    forbidden_phrases={"해결 방법": ("기다려야", "수정할 수 없", "해결할 수 없", "불가능합니다",
                                      "방법이 없", "코드 수정 불가")},
    extra_writer_rules=(
        "- 현상에는 원문 질문/이슈에 실제로 나타난 실패·오류·예상 밖의 동작만 설명한다. 원문이 단순 사용법 질문이면 성능 병목이나 메모리 문제를 만들어내지 않는다.\n"
        "- 원문에서 오류 메시지나 traceback이 확인되지 않으면 임의의 예외 메시지를 만들지 말고, 실제로 보고된 잘못된 동작과 입력/출력 차이만 재현한다.\n"
        "- 현상에는 원문 조건을 재현하는 최소 Python 코드와 오류 메시지를 분리해 제시한다. 오류 메시지/traceback은 text, 대화형 입력은 pycon 펜스를 사용한다.\n"
        "- 원인 설명은 실제 Python 또는 라이브러리 동작을 중심으로 작성하고, 설명용 의사코드를 Python 코드처럼 표시하지 않는다.\n"
        "- 해결 방법에는 필요한 import를 포함한 완전한 수정 코드를 넣고, 수정 후 기대 결과는 별도의 text 블록으로 구분한다.\n"
        "- 다른 해결 방법은 실제로 다른 상황·접근·trade-off가 있을 때만 제시하고, 그 방법이 유효한 전제 조건을 설명한다. 억지로 동등하지 않은 대안을 만들지 않는다.\n"
        "- 버전이나 환경은 원문 또는 제공된 공식 문서에서 확인된 경우에만 구체적으로 쓴다. 확인되지 않은 최신성/호환성을 단정하지 않는다.\n"
        "- 위험한 명령이나 환경 변경은 대상, 지속성, 영향 범위, 되돌리는 방법을 설명하고 기존 설정을 보존하는 절차를 우선한다.\n"
        "- 셸 명령은 CMD, PowerShell, Bash 등 대상 셸을 분명히 표시하고 해당 문법에 맞는 언어 펜스를 사용할 것. 임시 세션 변경과 영구 설정을 구분하고, 변경 범위·기존 값 보존·되돌리는 방법을 설명할 것.\n"
        "- Python 패키지 설치는 가능한 경우 해당 인터프리터와 연결되는 python -m pip 또는 py -m pip 형식을 사용할 것.\n"
        "- 출처 섹션과 숨김 검수용 JSON은 직접 작성하지 않는다. 출처와 내부 검수 메타데이터는 시스템이 자동으로 추가한다.\n"
        "- 문장은 자연스럽고 구체적으로 쓰되, 모든 섹션을 길게 만들거나 같은 원인을 반복하지 않는다.\n"
    ),
)


def run() -> dict:
    return run_topic(SPEC)
