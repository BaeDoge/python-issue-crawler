"""
CrewAI 에이전트 공통 빌더
========================================================
주제(트러블슈팅/알고리즘)마다 완전히 새로운 Agent 인스턴스를 만듭니다. 같은
에이전트를 재사용하면 backstory가 다른 주제에 새어 들어가는 문제가 있었어서,
빌더 함수만 공유하고 실제 Agent는 topics/*.py가 매번 새로 만들게 합니다.
"""

from crewai import Agent
from config import (
    llm_scout, llm_writer, llm_verifier, llm_translator, llm_repairer,
    CREW_VERBOSE,
  )

COMMON_GUARDRAILS = (
    "⚠️ 항상 지킬 것: (1) 오직 한국어로만 쓴다 — 다른 언어 문자가 섞이면 안 된다. "
    "(2) 실제로 존재하는지 확신할 수 없는 내용을 지어내지 않는다 — 확실하지 않으면 "
    "주어진 자료 범위 안에서만 구체적으로 쓴다. (3) 요청받은 필드만 정확히 채운다. "
    "(4) 블로그 narrative체(길게 풀어쓰는 문체)가 아니라, 정보 전달 목적의 담백한 "
    "표준적인 정중한 '-습니다/-입니다' 문체로 통일한다. '-한다/-이다/-했다' 문장체와 반말, '-해요'체를 섞지 않는다. "
    "코드와 설명의 변수명·속성명·자료형·입력·출력을 서로 대조하고, 출처에 없는 경로·함수명·버전·실행 결과를 만들지 않는다. 섹션 사이 설명과 결론을 반복하지 않는다."
    " "
    "작성자에게 원문·논문 전문·부록·추가 자료를 확인하라고 요구하는 메타 문장, 일반적인 면책, 형식적인 맺음말, 불필요한 연락 유도와 감사 인사를 추가하지 않는다. 외부 독자에게 필요한 구체적인 사용·설치·운영·보안 안내는 유지한다. "
    "기술적으로 필요한 보안·호환성·운영 경고는 삭제하지 말고, 실제 위험과 영향을 사실 중심으로 설명한다."
)


def build_scout_agent(*, judging_criteria: str) -> Agent:
    return Agent(
        role="콘텐츠 스카우트",
        goal="주어진 후보 목록 중 이번 작업 기준에 가장 잘 맞는 것 하나를 고른다",
        backstory=f"후보를 골라주는 리서처. 판단 기준: {judging_criteria}",
        llm=llm_scout,
        verbose=CREW_VERBOSE,
        max_iter=2,
        respect_context_window=True,
    )


def build_writer_agent(
    *, role: str, goal: str, backstory: str, long_form: bool = False,
    conversational_polite: bool = False,
) -> Agent:
    style_guardrails = (
        "장문 기술 블로그 작성 모드: 자연스럽게 이어지는 설명형 문체를 사용하고, 독자가 배경·핵심 원리·실제 사례·한계까지 "
        "이해하도록 충분히 설명한다. 짧게 쓰라는 기본 규칙보다 주제별 분량과 분석 지침을 우선한다. "
        "그렇더라도 같은 결론을 반복하거나 근거 없는 추측으로 분량을 늘리지 않는다. "
        "프로젝트에서 확인한 사실, 일반적 배경지식, 분석자의 해석을 구분하고, 확인할 수 없는 파일·기능·수치를 만들지 않는다. "
        "출처는 실제로 읽은 공식 자료에만 연결한다. "
        "코드와 설명의 변수명·속성명·자료형·입력·출력을 서로 대조하고, 출처에 없는 경로·함수명·버전·실행 결과를 만들지 않는다. 섹션 사이 설명과 결론을 반복하지 않는다."
        if long_form else COMMON_GUARDRAILS
    )
    style_guardrails += (
        "\n\n공통 이미지 작성 규칙: 본문에 임의의 Markdown 이미지 URL, HTML img, Figure/Media/ImageGrid 등 이미지 요소를 직접 만들지 말 것. "
        "이미지는 원본 출처에서 추출한 뒤 별도 비전 검수기가 실제 픽셀과 문맥의 직접 관련성을 승인한 경우에만 시스템이 삽입한다. "
        "시각적 설명이 필요하면 이미지 URL을 지어내지 말고 flow 코드 블록, 표, 또는 텍스트로 표현할 것."
    )
    # Apply the same Korean register to all Writer roles.
    # conversational_polite is retained as a compatibility argument for existing callers.
    style_guardrails += (
        "\n\n한국어 문체 규칙: 본문 전체를 표준적인 정중한 '-습니다/-입니다' 문체로 통일한다. "
        "'-한다/-이다/-했다' 문장체, 반말, '-해요/-할 수 있어요' 구어체를 섞지 않는다. "
        "한 문장에 전문 용어를 과도하게 몰아넣지 말고, 설명은 짧고 자연스럽게 이어간다. "
        "같은 의미의 문장을 반복하거나 형식적인 서론을 길게 쓰지 않는다."
    )
    style_guardrails += (
        "\n\n편집 문체 규칙: 글 끝에 일반적인 면책, 작성자에게 논문 전문·원문·부록을 추가 확인하라고 요구하는 메타 문구, 연락 유도, 감사 인사, "
        "도움이 되길 바란다는 문구를 추가하지 않는다. 문단은 기술적 결론이나 확인된 결과로 마무리한다. "
        "구체적인 보안·호환성 위험은 발생 조건과 영향을 사실 중심으로 설명한다."
    )
    return Agent(
        role=role,
        goal=goal,
        backstory=f"{backstory}\n\n{style_guardrails}",
        llm=llm_writer,
        verbose=CREW_VERBOSE,
        max_iter=3,
        respect_context_window=True,
    )


def build_reviewer_agent(
    *, role: str, goal: str, checklist: str, long_form: bool = False,
) -> Agent:
    reviewer_rules = (
        "통과/실패는 모든 글에 같은 심각도 기준을 적용한다. 핵심 사실 오류, 원문과 충돌하는 주장, "
        "실행 코드의 명백한 오류, 알고리즘 오답, 존재하지 않는 저장소 경로, 중대한 라이선스/보안 오정보만 실패 사유다. "
        "문체 취향, optional 섹션의 깊이, 사소한 누락, 더 길게 쓸 수 있다는 이유, 표현상의 개선 제안은 실패 사유가 아니라 권고 사항이다. "
        "출처에 없다는 이유만으로 주장을 거짓이라고 단정하지 말고, 핵심 주장인지 판단한다. "
        "변수명 변경이나 다른 API를 쓰는 대안은 의미와 데이터 흐름이 맞으면 허용한다. "
        "실질적인 차단 결함이 없으면 반드시 passed=true와 빈 issues 목록을 반환한다. "
        "지적은 최대 3개이며, 각 지적은 실제 결함·근거·수정 방향을 한 문장으로 제시한다. "
        "작성자에게 원문·논문 전문·부록을 더 확인하라고 요구하는 문구와 상투적 면책·맺음말은 제거 대상으로 판정한다. 외부 독자를 위한 구체적인 설치·운영·보안·호환성 안내는 유지한다."
    )
    return Agent(
        role=role,
        goal=goal,
        backstory=f"발행 직전 마지막 검수자. 확인 항목: {checklist}\n\n{reviewer_rules}",
        llm=llm_verifier,
        verbose=CREW_VERBOSE,
        max_iter=2,
        respect_context_window=True,
    )


def build_cloud_repair_agent(*, role: str, goal: str, backstory: str) -> Agent:
    """마지막 로컬 재작성 후에도 실패한 글을 외부 모델이 한 번만 교정한다."""
    return Agent(
        role=role,
        goal=goal,
        backstory=(
            f"{backstory}\n\n"
            "검수자가 지적한 구체적 결함만 해결하는 기술 편집자다. "
            "원문 근거와 기존 글의 일치 여부를 다시 판단하고, 불필요한 문단은 추가하지 않는다. "
            "현상·원인·해결 방법의 코드와 설명이 서로 모순되지 않도록 전체 흐름을 확인한다. "
            "실행하지 않은 코드를 실행했다고 주장하지 않으며, 출처에 없는 사실을 만들어내지 않는다. "
            "면책 문구, 일반적인 독자 당부, 형식적인 감사·맺음말을 새로 추가하지 않는다. 구체적인 기술 위험은 사실 중심으로 유지한다."
        ),
        llm=llm_repairer,
        verbose=CREW_VERBOSE,
        max_iter=1,
        respect_context_window=True,
    )



def build_translator_agent(*, llm_override=None) -> Agent:
    """한국어 기술 노트를 영어로 번역한다. 필요하면 별도 OmniRoute 모델을 사용한다."""
    return Agent(
        role="Technical documentation translator",
        goal="Translate Korean developer notes into accurate, natural English without changing technical meaning",
        backstory=(
            "Korean-to-English technical translator for developer documentation. Write concise, plain English. "
            "Do not add or remove facts. Preserve code, error messages, file names, identifiers, and library names; "
            "translate prose and comments only. Do not add author-facing requests to inspect more source material, generic closings, disclaimers, or contact invitations. Preserve concrete instructions and technical warnings intended for external readers."
        ),
        llm=llm_override or llm_translator,
        verbose=CREW_VERBOSE,
        max_iter=2,
        respect_context_window=True,
    )
