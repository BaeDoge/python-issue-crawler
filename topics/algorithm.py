"""
알고리즘 / 코딩테스트 문제 풀이 — 구조화 노트
========================================================
소스: LeetCode (난이도·태그·지문 전부 공개 GraphQL로 제공)
섹션: 문제 / 접근 방법 / 풀이 / 다른 풀이 방법 / 추가 참고사항

LeetCode 문제는 영어라 Writer가 한국어로 번역/요약하도록 프롬프트에 명시했고,
지문을 그대로 복사하지 않습니다. 원문 링크는 항상 노트 하단에 자동으로 붙습니다.
"""

from sources.algorithm import leetcode_candidates, problem_context_text
from topics._common import TopicSpec, run_topic

KEY = "algorithm"
LABEL = "알고리즘 문제 풀이"
SECTION_NAMES = ["문제", "접근 방법", "풀이", "다른 풀이 방법", "추가 참고사항"]


def _gather_candidates() -> list:
    return leetcode_candidates(limit=36)


def _build_context(chosen: dict):
    title_slug = chosen.get("title_slug")
    if not title_slug:
        return {"context_text": "", "source_url": None}
    context = problem_context_text(title_slug)
    if not context:
        return {"context_text": "", "source_url": None}
    tags = ", ".join(chosen.get("tags", []))
    if tags:
        context += f"\n\n관련 태그(참고용, 다른 풀이 방법 섹션에 활용 가능): {tags}"
    source_evidence = (
        "[LeetCode 원문 문제 지문 및 제약 조건 — Writer/Reviewer 공통 근거]\n"
        + f"문제 제목: {chosen.get('title', '')}\n"
        + f"원문 URL: {chosen.get('link', '')}\n\n"
        + context
    )
    difficulty = chosen.get("signal")
    topic_tags = [
        str(tag).strip()
        for tag in (chosen.get("tags") or [])
        if str(tag).strip()
    ]
    frontmatter = {}
    if difficulty in {"Easy", "Medium", "Hard"}:
        frontmatter["difficulty"] = difficulty
    if topic_tags:
        frontmatter["topics"] = topic_tags[:12]

    return {
        "context_text": context,
        "review_context": source_evidence,
        "source_url": chosen.get("link"),
        "sources": [{"platform": "LeetCode", "title": chosen["title"], "url": chosen.get("link"), "author": None}],
        "frontmatter": frontmatter,
    }


SPEC = TopicSpec(
    key=KEY,
    label=LABEL,
    category_prefix="[코딩테스트]",
    tag="Algorithm",
    section_names=SECTION_NAMES,
    gather_candidates=_gather_candidates,
    scout_criteria=(
        "아래 후보는 LeetCode에서 가져온 문제들이며 각 후보의 tags에는 문제의 공식 주제 태그가 있다. "
        "문제의 난이도와 설명 가능성을 고려하되, 최근 글에서 반복된 배열·문자열·트리 유형에만 치우치지 말고 "
        "그래프 탐색, 동적 계획법, 그리디, 백트래킹, 힙, 스택/큐, 이진 탐색, 유니온 파인드, "
        "구간, 수학, 비트 연산 등 서로 다른 핵심 접근을 고르게 탐색한다. "
        "후보 목록에서 아직 덜 나타난 태그 조합과 기존 글의 접근 방식과 실질적으로 다른 문제를 우선한다. "
        "태그 이름이 다르다는 이유만으로 다른 유형이라고 판단하지 말고, 문제의 핵심 상태·자료구조·풀이 전략을 비교한다. "
        "기존 related_existing_topics와 동일하거나 사실상 같은 풀이를 반복하는 후보는 피한다."
    ),
    writer_role="알고리즘 문제 풀이 노트 작성자",
    writer_goal="주어진 영어 문제 지문을 바탕으로 문제-접근-풀이 구조의 한국어 노트를 작성한다",
    writer_backstory=(
        "코딩테스트 풀이를 문제-접근-풀이 구조로 정리해 레퍼런스처럼 제공하는 "
        "작성자. 영어 문제 지문을 한국어로 정확하게 번역/요약하되 원문을 그대로 "
        "베끼지 않고 핵심만 정리하며, 코드는 실제로 동작할 법한 수준으로 구체적으로 "
        "작성한다. 시간복잡도를 항상 명시한다."
    ),
    reviewer_role="알고리즘 풀이 검수자",
    reviewer_goal="풀이가 정확하고 실제로 동작할 법한 코드인지, 번역이 정확한지 검토한다",
    reviewer_checklist=(
        "문제 설명과 제약 조건이 원문과 일치하는가, 각 풀이 코드가 실행 가능하고 공식 예시 및 중요한 경계 사례에서 올바른 결과를 내는가, "
        "알고리즘 접근과 시간·공간 복잡도 설명이 실제 구현과 일치하는가. 복잡도는 핵심 반복문과 자료구조 연산을 코드에서 직접 도출하고, 반복 스윕·완화 방식은 한 번의 전체 순회 비용과 전체 반복 횟수 상한을 각각 증명했는가. "
        "대안 풀이가 있다면 실제로 다른 접근이며, 주 풀이와 동일한 테스트를 통과하고 복잡도 설명도 코드 구조로 뒷받침되는가. 복잡도 상한을 근거 있게 설명할 수 없는 대안은 추가하지 않았는가. "
        "문체나 설명 순서의 취향, 선택적인 추가 예시 부족은 실패 사유가 아니다."
    ),
    build_context=_build_context,
    category_prefix_en="[Coding Test]",
    section_names_en=("Problem", "Approach", "Solution", "Alternative Approaches", "Additional Notes"),
    code_required_sections=("풀이",),
    revision_guidance=(
        "ALGORITHM_TESTS 공식 예시 표식이 누락되었다는 기계적 지적이 있으면 본문 문장을 다시 쓰지 말고 숨김 JSON 명세만 정확히 수정할 것. "
        "각 solutions 항목의 cases에서 원문 문제 지문의 입력과 기대 출력이 정확히 일치하는 기존 객체를 찾아 \"source_example\": true(Boolean, 따옴표 없는 true)를 추가할 것. "
        "기존 args/expected를 변경하거나 공식 예시에 없는 사례를 공식 예시로 표시하지 말 것. "
        "여러 풀이가 명세에 있으면 각 풀이별 공식 예시 표시를 확인하고 JSON 주석의 유효성을 다시 점검할 것."
    ),
    extra_writer_rules=(
        "- YAML frontmatter를 본문에 직접 출력하지 말 것. 발행기가 LeetCode 후보 원문에서 확인한 난이도와 공식 태그를 frontmatter에 자동 기록한다. 본문은 제목/요약/섹션 형식만 유지할 것\\n"
        "- 문제와 접근 방법 다음, 주요 풀이 코드 전에 접이식 학습 단계를 배치할 것: <Spoiler title=\"힌트 1\">...</Spoiler>, <Spoiler title=\"힌트 2\">...</Spoiler>, <Spoiler title=\"풀이 순서\">...</Spoiler>. 힌트 1은 방향만, 힌트 2는 핵심 관찰이나 자료구조를, 풀이 순서는 코드 없는 구현 단계만 담을 것\\n"
        "- 접이식 힌트에는 정답 코드를 복사하지 말고, 각 단계는 짧고 구체적인 설명으로 작성할 것\\n"
        "- 제목은 [코딩테스트]로 시작하되, '핵심 키워드' 같은 임시 표현을 쓰지 말고 실제 문제명 또는 핵심 알고리즘을 구체적으로 나타낼 것\n"
        "- 문제 지문에 포함된 모든 예시와 핵심 제약 조건을 원문과 대조하고, 예시 입력·출력을 임의로 바꾸지 말 것\n"
        "- 풀이: 제출 가능한 전체 코드를 코드블록으로 넣고, 시간복잡도와 공간복잡도를 실제 구현 기준으로 설명할 것\n"
        "- 모든 Python 코드블록은 각각 독립적으로 복사해 실행할 수 있도록 필요한 import를 포함할 것. 앞 코드블록에서 import했다고 가정하지 말 것\n"
        "- 풀이와 대안 코드는 Python으로 작성할 것. Java, C++, JavaScript 등 다른 언어의 코드를 Python 풀이처럼 섞지 말 것. 입력/출력 예시만 필요한 경우에는 text 펜스를 사용할 것\n"
        "- TreeNode/ListNode/Node 등 LeetCode 실행기가 제공하는 타입은 플랫폼 제공 타입임을 설명하고, 로컬 실행 예시가 필요하면 최소 정의를 함께 제공할 것\n"
        "- TreeNode 테스트 입력은 { \"__type__\": \"TreeNode\", \"level_order\": [1,2,3] }, ListNode는 { \"__type__\": \"ListNode\", \"values\": [1,2,3] }, GraphNode는 { \"__type__\": \"GraphNode\", \"adjacency_list\": [[2],[1]] }로 표현할 것\n"
        "- N-ary Tree 입력은 `__type__: NaryTreeNode`와 `val`, `children`을 가진 중첩 객체로 표현할 것. 각 자식도 같은 형태를 사용하고 루트가 없는 경우에는 null을 사용할 것\n"
        "- 트리 노드 참조 동일성이 핵심인 문제는 세 번째 인자 등에 { \"__type__\": \"TreeNodeRef\", \"path\": \"LR\" }를 사용해 첫 번째 트리의 좌/우 경로로 대상 노드를 지정하고, expected_node_path에 복제 트리에서 기대하는 경로를 지정할 것\n"
        "- pass, ..., NotImplementedError만 있는 함수 뼈대나 최상위 return 문을 풀이/대안 코드로 제시하지 말 것\n"
        "- 각 풀이 코드는 실행 테스트 명세를 함께 작성할 것. 테스트 명세는 첫 섹션 헤더(## 문제) 앞에 MDX에서 안전한 JSX 주석으로 넣어 본문에는 노출되지 않게 할 것\n"
        "- JSX 주석 내부 JSON 문자열에 `*/`가 그대로 들어가지 않도록 할 것(필요하면 JSON의 `\\/` 이스케이프를 사용할 것).\n"
        "- 숨겨진 테스트 명세 형식은 다음 JSON 구조를 정확히 지킬 것: {/* ALGORITHM_TESTS { \"solutions\": [ { \"section\": \"풀이\", \"block_index\": 0, \"entrypoint\": \"Solution.twoSum\", \"cases\": [ { \"args\": [[2,7,11,15],9], \"expected\": [0,1], \"comparison\": \"unordered_list\", \"source_example\": true }, { \"args\": [[3,2,4],6], \"expected\": [1,2], \"comparison\": \"unordered_list\" }, { \"args\": [[3,3],6], \"expected\": [0,1], \"comparison\": \"unordered_list\" } ] } ] } */}\n"
        "- solutions 배열의 각 항목은 section(풀이/다른 풀이 방법), block_index(해당 섹션의 Python 코드 블록 기준 0부터), entrypoint(함수명 또는 Solution.method명), cases를 포함할 것. 다른 풀이 방법에 Python 코드가 있으면 그 풀이도 별도 테스트할 것\n"
        "- 각 풀이별 cases는 3~8개를 제공할 것. 원문 지문에 실제로 제시된 공식 예시의 args와 expected를 그대로 옮긴 기존 테스트 객체에 반드시 \"source_example\": true를 추가할 것. true는 문자열이 아닌 JSON Boolean이며 따옴표로 감싸지 않는다. 공식 예시를 새로 지어내거나 args/expected를 변형하지 말 것.\n"
        "- 테스트 args는 함수에 전달할 위치 인자 배열이며 kwargs는 선택적 객체다. 출력 순서가 무관한 배열만 comparison: \"unordered_list\"를 사용하고 그 외에는 exact 비교를 사용할 것. 입력을 제자리 수정하는 문제는 expected_args도 지정할 것\n"
        "- TreeNode 입력은 { \"__type__\": \"TreeNode\", \"level_order\": [1,2,3] }, ListNode 입력은 { \"__type__\": \"ListNode\", \"values\": [1,2,3] }로 표현할 것\n"
        "- entrypoint 예: 클래스 풀이 \"Solution.twoSum\", 독립 함수 풀이 \"two_sum\". 각 코드 블록은 필요한 import를 포함하고 독립 실행 가능해야 함\n"
        "- 테스트 기대값을 임의로 만들지 말고 공식 예시는 원문과 대조할 것. 추가 경계 테스트의 기대값도 알고리즘을 직접 추적해 검증할 것\n"
        "- 다른 풀이 방법: 접근이 실제로 다른 풀이만(예: 완전탐색 vs 해시맵), 복잡도 비교 포함"
    ),
)


def run() -> dict:
    return run_topic(SPEC)
