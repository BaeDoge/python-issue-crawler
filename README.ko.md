# Python Issue Crawler

[English README](README.md)

Python Issue Crawler는 기술 콘텐츠를 조사하고, 초안을 작성하고, 검증·번역한 뒤 설정된 Git 저장소에 발행하는 Python 파이프라인입니다. 트러블슈팅, 알고리즘 풀이, GitHub 오픈소스 분석, 학술 논문 리뷰를 지원합니다.

## 주요 기능

- 트러블슈팅, 알고리즘, 오픈소스, 논문 리뷰를 위한 독립 파이프라인
- 기술 Q&A, GitHub, LeetCode, OpenAlex, arXiv 및 설정된 웹 소스에서 자료 수집
- 일시적인 연결 오류와 외부 API 요청 제한에 대한 횟수 제한 재시도. 네트워크 장애를 검색 결과 없음과 구분
- OpenAlex에 연결할 수 없을 때 arXiv의 최신 논문 후보로 보완. 확인할 수 없는 인용·소속 지표는 추정하지 않고 미확인으로 유지
- raw.githubusercontent.com에서 소스 파일을 받지 못하면 GitHub Contents API로 재시도
- 트러블슈팅은 Python뿐 아니라 JavaScript/TypeScript, Java, Docker/Kubernetes, DB, 네트워크, 보안, 클라우드, AI 관련 Stack Overflow 태그를 순환 탐색
- 알고리즘 후보는 LeetCode 주제 태그 분포를 고려해 특정 자료구조·풀이 유형에 치우치지 않도록 선택
- 신규 후보만 별도 수집해 기존 게시글·초안과 중복 및 유사 주제를 검토한 뒤 승인한 소재만 생성
- OmniRoute 등 OpenAI 호환 엔드포인트를 사용하는 주제 탐색·작성·검수·번역·선택적 수정 LLM 워크플로
- Writer와 Verifier가 동일한 수집 근거를 검토할 수 있도록 공유 Evidence Bundle 구성
- MDX 구조 검사, 코드 블록 검증, 출처 추적, 주제 중복 방지
- 기술 분야와 언어에 맞춘 트러블슈팅 코드·명령·설정 블록 검증
- 초안별 검수 및 번역 상세 진단과 실행별 JSON 보고서 저장
- 초안 내용과 검수 이슈가 실제로 달라진 경우에만 재시도하고, 동일한 결과와 오류가 반복되면 무한 재시도 중단
- 알고리즘 풀이 실행 검증 및 트러블슈팅의 재현·원인·해결 일관성 검사
- 선택적 이미지 시각 검수. 비전 모델이 이미지를 승인하지 못하면 해당 이미지는 삽입하지 않음
- 동일한 slug를 사용하는 한국어·영어 MDX 생성
- 여러 Git 저장소로 발행하도록 설정 가능
- 누적 초안 정비, 게시 현황 보고서, 로컬 초안 격리 및 복구
- 일일 스케줄 실행 및 콘텐츠 생성

## 처리 흐름

![기술 콘텐츠 생성 및 발행 파이프라인](docs/diagrams/article-publishing-pipeline.svg)

## 요구 사항

- Python 3.11 이상
- uv
- OpenAI 호환 LLM 엔드포인트 및 API 키 (OmniRoute 지원)
- 선택한 자료 수집 소스에 대한 네트워크 접근
- 각 발행 대상의 로컬 Git clone 및 Git 인증 설정

## 설치

저장소를 복제하고 의존성을 설치합니다.

~~~bash
git clone https://github.com/BaeDoge/python-issue-crawler.git
cd python-issue-crawler
uv sync
~~~

로컬 환경설정 파일을 만듭니다.

~~~bash
cp .env.example .env
~~~

Windows 명령 프롬프트에서는 다음과 같이 실행합니다.

~~~bat
copy .env.example .env
~~~

최소한 LLM 엔드포인트와 API 키를 설정합니다.

~~~dotenv
OMNIROUTE_BASE_URL=http://127.0.0.1:20128/v1
OMNIROUTE_API_KEY=발급받은_API_키
~~~

Scout, Writer, Verifier, Translator, Repairer의 모델 ID를 각각 지정할 수 있습니다. 전체 설정은 .env.example을 참고하세요.

기존 초안 관리 작업 단위는 `BACKLOG_MAX_PER_RUN`으로 조정합니다(기본 1편). `CREW_VERBOSE=false`는 긴 프롬프트와 중간 에이전트 출력을 숨깁니다. `DETAILED_LOGS=false`는 실행 화면에 진행 상황과 결과 요약만 표시하며, 검수 지적과 모델 정보 같은 세부 내용은 JSON 로그에 보관합니다. 원인을 자세히 확인할 때만 `DETAILED_LOGS=true`로 변경하세요. GitHub HTTPS 인증서 검증은 `GITHUB_SSL_VERIFY=true`가 기본입니다. 사내 인증서는 `REQUESTS_CA_BUNDLE` 또는 `SSL_CERT_FILE`에 등록하고, 검증을 끄는 설정은 임시 우회에만 사용하세요.

## 발행 대상 설정

.env의 PUBLISH_TARGETS는 JSON 배열입니다. 각 항목에는 로컬 Git clone 경로, 한국어·영어 게시물 경로, 이미지 경로 및 브랜치를 지정합니다.

Next.js 콘텐츠 저장소 설정 예시:

~~~json
[
  {
    "name": "baejoon",
    "repo_path": "C:/path/to/nextjs-tech-blog",
    "posts_dir": "content",
    "en_posts_dir": "content/en",
    "category_subdirs": true,
    "images_dir": "public/blogs",
    "image_url_prefix": "/blogs",
    "branch": "main"
  }
]
~~~

category_subdirs가 true이면 troubleshooting, algorithm, paper, opensource와 같은 카테고리 폴더 아래에 글을 저장합니다. 영문판은 설정한 영문 디렉터리에 동일한 slug로 저장됩니다.

처음 실행할 때는 다음 설정을 권장합니다.

~~~dotenv
AUTO_PUSH=false
HOLD_THIRD_PARTY=true
~~~

AUTO_PUSH가 비활성화되어 있으면 생성된 글은 로컬에 남아 검토할 수 있습니다. 저장 경로와 브랜치, 발행 흐름을 확인한 뒤 자동 push를 활성화하세요. HOLD_THIRD_PARTY는 제3자 자료를 사용하는 글의 권리 검토가 끝나기 전 자동 발행을 보류합니다.

## 실행

대화형 메뉴를 실행합니다.

~~~bash
uv run engine.py
~~~

대화형 메뉴에서는 신규 글의 생성 편수와 발행 대상을 매번 선택할 수 있습니다. 발행 대상은 전체 저장소, 개별 저장소 또는 로컬 저장 중에서 고릅니다. 명령줄에서는 `--count`와 `--publish-target`을 사용할 수 있으며, `--publish-target`을 생략하면 기존처럼 전체 대상에 발행합니다.

명령줄에서 게시물을 생성할 수 있습니다.

~~~bash
# 트러블슈팅 글 한 편
uv run engine.py --topic troubleshooting

# 알고리즘 글 한 편
uv run engine.py --topic algorithm

# 두 주제를 각각 한 편씩 생성
uv run engine.py --topic both

# 등록된 모든 주제를 한 편씩 생성
uv run engine.py --topic all

# 선택한 주제를 세 편 생성
uv run engine.py --topic algorithm --count 3

# PUBLISH_TARGETS에서 지정한 저장소 한 곳에만 게시
uv run engine.py --topic algorithm --count 2 --publish-target baejoon

# 발행하지 않고 로컬에서 생성
uv run engine.py --topic both --no-publish
~~~

오픈소스 분석은 글 생성 전에 후보 저장소만 탐색할 수 있습니다. 일반 주제도 후보 검토 메뉴에서 신규 소재만 수집하고 기존 글과 비교한 뒤 생성할 수 있습니다.

~~~bash
# 전체 주제 목록에서 검토할 분야를 선택
uv run engine.py --review-candidates

# 트러블슈팅 후보만 검토
uv run engine.py --review-candidates troubleshooting

# 알고리즘 후보만 검토
uv run engine.py --review-candidates algorithm
~~~

후보 검토 단계에서는 Scout/Writer/Verifier를 호출하거나 초안을 만들지 않습니다. 승인한 후보 하나만 기존 생성·검수·번역·발행 흐름에 전달합니다. 상세 원문을 다시 가져오지 못하거나 검토 이후 중복으로 판정되면 다른 후보로 자동 전환하지 않습니다.

~~~bash
uv run engine.py --discover-opensource
~~~

연결 진단:

~~~bash
uv run engine.py --diagnose
uv run engine.py --llm-diagnose
~~~

## 검수 및 발행 관리

기존 초안의 상태를 확인하고 정비하는 명령을 제공합니다.

~~~bash
# 로컬 초안과 발행 대상 저장소의 게시 상태 확인
uv run engine.py --status

# 원격 브랜치 최신 상태를 가져온 뒤 확인
uv run engine.py --status --status-refresh

# 영어판이 필요한 검수 완료 한국어 초안 번역
uv run engine.py --translate-pending

# 검수와 최신 영문판이 준비된 초안 발행
uv run engine.py --publish-ready

# 누적 초안 재검수 및 정비
uv run engine.py --maintenance

# 파일을 이동하지 않고 정리 후보만 확인
uv run engine.py --cleanup-preview

# 초안 정리 및 복구 메뉴 실행
uv run engine.py --cleanup

# 관리 실행에서 한 번에 최대 4편 처리 (.env 설정값보다 우선)
uv run engine.py --maintenance --backlog-limit 4

# 이전 실행에서 실패/보류된 초안만 다시 처리
uv run engine.py --retry-failed --backlog-limit 40
~~~

상태 보고서는 로컬 초안과 설정된 원격 브랜치의 파일을 비교합니다. 후속 Vercel 배포의 완료 여부까지 확인하지는 않습니다.

## 스케줄 실행

일일 스케줄러를 실행합니다.

~~~bash
uv run scheduler.py
~~~

기본 실행 시각은 PC의 현지 시간 기준 매일 09:00입니다. .env의 SCHEDULE_TIME으로 변경할 수 있습니다. 자동 발행은 기본적으로 하루 한 편만 생성하며, 트러블슈팅·알고리즘·오픈소스·논문 리뷰 주제를 날짜에 따라 순환합니다. SCHEDULE_TOPICS에 쉼표로 주제를 지정하면 순환 대상을 좁힐 수 있습니다. 별도 batch.py는 한 번 실행할 때 트러블슈팅 1편과 알고리즘 1편을 기본값으로 사용하며, 더 많은 글은 명령줄에서 편수를 명시해야 합니다. 스케줄러는 신규 글을 만들기 전에 누적 초안을 먼저 정비합니다.

## 품질 및 출처 처리

- 트러블슈팅 후보는 Python에 한정하지 않습니다. 기술 분야별 Stack Overflow 태그를 순환 검색하고 GitHub closed issue를 함께 수집합니다.
- 트러블슈팅 후보는 실제 오류, 실패한 작업, 예상과 다른 결과, 구체적인 성능·리소스 문제를 설명해야 합니다.
- 알고리즘 풀이에는 구조화된 테스트 케이스를 포함하고, 제한된 import와 실행 시간 제한 등을 적용한 별도 Python 프로세스에서 실행합니다.
- 트러블슈팅 글은 원문 문제, 재현, 원인, 해결 방법의 일관성을 검사합니다.
- Writer와 Reviewer는 출처 메타데이터와 콘텐츠 해시가 포함된 동일한 Evidence Bundle을 전달받습니다.
- 영어 번역에서는 기술 식별자, 코드, 버전, 예외명, 명령줄 옵션이 유지되는지 검사합니다.
- 번역 검수에서는 기술 식별자뿐 아니라 원문 MDX 컴포넌트 구조와 강조 표현도 보존합니다. 인라인 의사코드 안의 한국어 설명 라벨은 허용하되 ASCII 식별자는 그대로 유지하도록 검사합니다.
- 이미지 검수는 선택 기능이며 비전 모델이 승인하지 못하면 이미지를 삽입하지 않습니다.
- 논문 리뷰는 OpenAlex 메타데이터와 초록을 우선 사용하고, 후보가 부족하거나 OpenAlex에 연결할 수 없을 때 arXiv 최신 논문으로 보완합니다. arXiv 대체 경로에서 확인할 수 없는 인용 수와 소속 정보는 미확인으로 유지합니다. 접근 가능한 arXiv 또는 출판사 페이지의 본문도 추가로 활용할 수 있지만, 논문 PDF 전체를 자동 파싱하지는 않습니다.

자동 검사는 자주 발생하는 형식 및 일관성 오류를 줄이기 위한 기능입니다. 게시하기 전 생성된 글을 검토하는 것이 좋습니다.

실행 요약은 검수 미통과, 발행 미완료·차단, 번역 실패, 제3자 자료 권리 확인 보류를 별도로 집계합니다. 초안별 검수 지적과 번역 경로·모델 정보도 상세 진단에 저장하므로 터미널의 마지막 성공/실패 숫자만으로 원인을 판단하지 않도록 했습니다.

## 출력 및 저장소 상태

- 로컬 MDX 초안과 메타데이터는 output_files/에 저장합니다.
- 실행 로그와 보고서는 logs/에 저장합니다.
- 게시 소재 및 시도 이력은 state/에 저장합니다.
- 승인된 글 이미지는 발행 대상 저장소의 설정된 이미지 경로에 복사합니다.

소재 중복 방지를 위해 state 이력 파일은 버전 관리 대상입니다. 로컬 초안, 로그, 인증정보, 캐시 및 임시 산출물은 Git에 포함하지 않아야 합니다.

## 보안

- .env, API 키, Git 인증정보, 로컬 저장소 경로를 커밋하지 마세요.
- 외부 GitHub 요청에는 HTTPS 인증서 검증을 사용하세요. 회사 네트워크에서 TLS 검사를 수행한다면 인증을 비활성화하기보다 회사에서 제공한 신뢰 CA 인증서를 설정하세요.
- 비공개 자료나 고객정보를 외부 LLM 프롬프트에 입력하지 마세요.
- 제3자 텍스트와 이미지의 출처 및 사용 권리를 확인한 뒤 게시하세요.
- 발행 저장소에 필요한 범위만 가진 별도 Git 인증정보를 사용하는 것이 좋습니다.

## 저장소 구조

~~~text
engine.py, batch.py, scheduler.py     실행 진입점, CLI 및 전체 흐름 조정
topics/                              주제별 후보 탐색·작성·번역
sources/                             자료 수집 어댑터, 공용 HTTP, 근거 묶음
verify/                              콘텐츠·MDX·코드·일관성·안전성 검사
output/                              한국어·영어 MDX 렌더링
publish/                             Git 발행 및 누적 커밋 배포
state/                               버전 관리되는 소재 및 시도 이력
tests/                               파이프라인 동작 회귀 테스트
~~~

## 코드 경계와 회귀 테스트

파이프라인은 자료 수집, 주제별 규칙, 공통 작성·검수 흐름, 품질 검사, MDX 렌더링, Git 발행을 서로 다른 디렉터리로 구분합니다. 새 자료 소스의 파싱은 `sources/`, 글 유형별 규칙은 `topics/`, 재사용 가능한 품질 검사는 `verify/`에 둡니다. 이미 공통 함수가 있는 경우 같은 기능을 별도 구현으로 다시 추가하지 않는 것을 원칙으로 합니다.

자료 수집과 렌더링 경계를 수정한 뒤에는 관련 회귀 테스트를 실행합니다.

~~~bash
uv run python tests/test_note_sources.py
uv run python tests/test_research_source_resilience.py
uv run python tests/test_candidate_review.py
~~~

Pull Request의 GitHub Actions는 알고리즘 실행, 후보 선택, MDX 품질, 번역 무결성, 발행 동작 등을 포함한 회귀 테스트를 실행합니다. 테스트 통과와 별개로 실제 생성 결과물은 게시 전에 검토해야 합니다.

## 라이선스

현재 저장소에는 `LICENSE` 파일이 없습니다. 따라서 저장소 라이선스를 통한 코드나 생성 콘텐츠의 재사용·재배포 허가가 명시되어 있지 않습니다. 재사용이 필요하면 저장소 소유자에게 먼저 문의하세요.
