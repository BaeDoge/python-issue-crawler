# Python Issue Crawler

개발 트러블슈팅과 알고리즘 문제 풀이를 위한 콘텐츠 수집·작성·검증·발행 파이프라인입니다. Python 기반으로 소스 수집, LLM 기반 초안 생성, 품질 검사, MDX 렌더링, Git 발행 과정을 모듈화했습니다.

## 주요 기능

- **주제별 파이프라인:** 트러블슈팅, 알고리즘 문제 풀이, GitHub 오픈소스 분석, 국내외 학술 논문 리뷰를 독립적으로 실행
- **오픈소스 후보 탐색:** 웹, 개발 도구, 인프라, 데이터베이스, 보안, 게임, 생산성 등 다양한 분야의 인기/최근 활동 저장소 탐색
- **논문 리뷰:** OpenAlex 기반 국내외 논문 탐색, 초록 한국어 번역, 원문/DOI/공개 PDF 및 논문에서 확인된 GitHub 코드 링크 정리
- **후보 고갈 방지:** 트러블슈팅은 초기 검색 후보가 부족하면 추가 시드를 탐색하고, 기존 처리 이력과 중복된 후보는 검색 단계에서 제외
- **수동 후보 선택:** 오픈소스 분석 글은 사용자가 저장소를 직접 선택한 뒤 기존 작성·검수·MDX 파이프라인을 실행
- **자료 수집:** 공개 기술 Q&A, GitHub, 알고리즘 문제 등 설정된 소스에서 참고 자료 수집
- **초안 생성:** 수집한 자료를 바탕으로 한국어 기술 노트 생성
- **품질 검사:** 필수 섹션과 코드 블록 등 구조적 조건을 확인하고 필요한 경우 재작성
- **중복 방지:** 이전에 처리한 소재 이력 관리
- **MDX 출력:** 블로그에서 사용할 수 있는 파일과 관련 자산 생성
- **선택적 발행:** 설정된 Git 저장소에 변경사항을 커밋하고 push
- **진단 및 로그:** 소스 수집 실패와 파이프라인 실행 결과를 확인할 수 있도록 로그 제공

## 처리 흐름

```text
소재 탐색
   ↓
참고 자료 수집 및 정리
   ↓
콘텐츠 초안 생성
   ↓
구조 및 품질 검사
   ↓
MDX 렌더링 및 자산 저장
   ↓
로컬 결과 확인
   ↓
설정에 따라 Git 발행
```

## 구성

```text
pipeline/
  engine.py              # 주제별 파이프라인 실행
  scheduler.py           # 주기 실행
  config.py              # 환경 설정
  history.py             # 소재 중복 방지
  crew_builder.py        # 에이전트 구성
  topics/                # 주제별 처리 흐름
  sources/               # 외부 자료 수집
  output/                # MDX 렌더링
  publish/               # Git 발행
  verify/                # 구조 및 품질 검사
```

## 요구 사항

- Python 환경 및 `uv`
- LLM API 호환 엔드포인트와 API 키
- 자료 수집 및 Git 발행에 필요한 네트워크 접근 권한
- 발행을 사용할 경우 대상 저장소의 로컬 clone과 Git 인증 설정

## 설치

```bash
uv sync
```

프로젝트 루트에 `.env` 파일을 만들고 필요한 설정을 입력합니다. 실제 키나 토큰은 저장소에 커밋하지 마세요.

필수 설정 예시:

```dotenv
OMNIROUTE_API_KEY=your_api_key
PUBLISH_TARGETS=[]
```

실제 발행 대상은 `.env.example`과 설정 설명을 참고해 구성합니다.

## 실행

메뉴에서 실행:

```bash
uv run engine.py
```

트러블슈팅 노트 한 편 생성:

```bash
uv run engine.py --topic troubleshooting
```

알고리즘 노트 한 편 생성:

```bash
uv run engine.py --topic algorithm
```

두 주제를 각각 한 편씩 생성:

```bash
uv run engine.py --topic both
```

생성만 하고 발행하지 않기:

```bash
uv run engine.py --topic both --no-publish
```

환경 및 소스 연결 진단:

```bash
uv run engine.py --diagnose

# LLM 연결만 별도로 검사
uv run engine.py --llm-diagnose
```

주기 실행:

```bash
uv run scheduler.py
```

국내외 논문 리뷰 한 편 생성:

```bash
uv run engine.py --topic paper-review
```

논문 리뷰 3편 생성:

```bash
uv run engine.py --topic paper-review --count 3
```

## OmniRoute LLM 연결 진단

- `uv run engine.py --llm-diagnose`는 Scout/Writer/Verifier에 설정된 모델을 짧게 실제 호출해 HTTP 상태와 응답 여부, 지연 시간, 토큰 사용량을 확인합니다.
- 제공사별 라우트를 각각 확인하려면 `GET /v1/models` 또는 OmniRoute 대시보드에서 정확한 모델 ID를 확인한 뒤 `.env`의 `OMNIROUTE_DIAG_MODELS`에 쉼표로 구분해 지정하세요.
- `uv run engine.py --diagnose`는 기존 자료 수집 진단에 LLM 진단을 추가해 두 영역을 한 번에 점검합니다.
- 결과는 `logs/llm_diagnostics_latest.json`에 저장됩니다. API 키, 프롬프트, 생성 응답 본문은 기록하지 않습니다.
- 모델별 실제 API 요청이 1회씩 발생하므로, OpenRouter 등 무료 제공사의 일일 요청 한도와 토큰 사용량에 포함됩니다. 필요한 모델만 지정해서 실행하세요.
- HTTP 429는 사용량/속도 제한, 401/403은 인증/권한, 5xx와 timeout은 제공사 또는 네트워크 일시 오류를 우선 의심하세요. `auto`나 combo 모델은 실제 선택된 백엔드를 OmniRoute Request Logs에서 확인해야 합니다.

## OpenAlex API 인증

- 선택 설정 `OPENALEX_API_KEY`를 지정하면 논문 후보 검색 요청에 Bearer 인증 헤더로 적용합니다.
- OpenAlex 무료 API 키는 익명 호출보다 일일 예산을 높여주며, API 키가 없으면 익명 방식으로 동작합니다.
- 예전 `mailto` 파라미터는 현재 인증/한도 상향 수단이 아니므로 `OPENALEX_MAILTO`는 설정하지 않아도 됩니다.

## 논문 리뷰의 자료 범위

- 논문 메타데이터와 초록은 OpenAlex에서 수집하며, 저자 소속 기관에 대한민국 기관이 포함되면 국내 연구로 분류합니다. 저자의 국적이나 논문 게재 국가를 의미하지 않습니다.
- arXiv HTML 또는 공개된 논문 랜딩 페이지에서 본문과 GitHub 링크를 추가로 확인합니다. 접근할 수 있는 전문이 없으면 초록 기반 리뷰로 범위를 제한하고, 확인하지 못한 실험 수치나 구현 세부사항을 만들어내지 않습니다.
- 공개 PDF 링크는 출처로 제공하지만, PDF 전체를 자동으로 파싱하는 기능은 아직 포함하지 않았습니다.
- 논문 코드 저장소는 원문에서 실제 링크를 확인한 경우에만 표시합니다.

## 설정과 발행

- `PUBLISH_TARGETS`에서 발행 대상 저장소, 콘텐츠 경로, 자산 경로와 브랜치를 지정합니다.
- `AUTO_PUSH` 설정에 따라 검사된 결과를 자동 발행하거나 로컬에서 검토할 수 있습니다.
- 처음 설정할 때는 자동 발행을 끄고 결과물을 확인하는 것을 권장합니다.
- 발행 대상 저장소의 미커밋 변경사항이나 인증 오류가 발생하면 실행 로그를 확인하세요.

자동 검사는 콘텐츠의 정확성이나 적절성을 완전히 보장하지 않습니다. 발행 전에 코드, 설명, 출처 링크와 라이선스를 확인하는 것이 좋습니다.

## 한국어 + 영문 MDX 발행

- 영어 번역은 `PUBLISH_TARGETS` 항목 중 하나 이상에 `en_posts_dir`가 설정된 경우에만 실행됩니다. 비워두면 번역 호출과 영문 파일 생성을 모두 건너뜁니다.
- 한국어 검수가 통과한 글만 영어로 번역합니다. 번역은 최대 3회 검증하며, 코드블록 개수와 코드 밖 한글 잔존 여부를 확인하고, 코드 내용이 바뀌면 원문 코드블록을 복원합니다.
- 영문 MDX는 `output_files/<주제>/en/<slug>.mdx`에 저장되고, 대상 저장소의 `en_posts_dir`로 한국어 MDX와 같은 커밋에 포함됩니다. 이미지 자산은 한국어판과 공유합니다.
- 예시: `"en_posts_dir": "src/app/[locale]/blog/posts/en"`. 영어판이 필요 없는 대상은 `"en_posts_dir": ""`로 설정하세요.
- 필수 영문 번역이 실패하면 한국어 초안과 진단 로그는 남지만, 이중언어 발행을 요구하는 대상이 하나라도 있으면 전체 발행을 보류합니다. 영문 MDX가 준비된 뒤 다시 발행해야 합니다.

- 번역 API가 `provider_circuit_open` 또는 회로 차단 상태를 반환하면 같은 공급자에 3회 연속 요청하지 않습니다. 대체 모델이 설정되어 있으면 즉시 전환하고, 마지막 모델 경로에서는 `retry_after`가 `TRANSLATOR_CIRCUIT_WAIT_MAX_SECONDS`(기본 300초) 이내일 때만 해당 시간만큼 기다린 후 한 번 재시도합니다.
- 재시도해도 번역 모델을 사용할 수 없으면 메타데이터에 `retry_deferred`와 `retry_after_seconds`를 기록합니다. 이 글은 미완료 상태로 남으며 다음 백로그 실행에서 다시 시도합니다.
- 대체 모델은 OmniRoute의 `GET /v1/models`에서 확인한 서로 다른 공급자의 모델 ID를 `.env`의 `OMNIROUTE_MODEL_TRANSLATOR_FALLBACKS`에 쉼표 또는 세미콜론으로 입력합니다. `OMNIROUTE_MODEL_TRANSLATOR`를 비워두면 기존 Writer 모델을 번역 주 모델로 계속 사용합니다.
- 예시: `OMNIROUTE_MODEL_TRANSLATOR_FALLBACKS=provider-a/model-id;provider-b/model-id`. 실제 사용 가능한 ID로 바꿔야 합니다.

## 품질과 실패 처리

파이프라인은 결과물의 구조를 검사하고, 형식이 잘못되었거나 필수 요소가 빠진 경우 재작성을 시도합니다. 재시도 횟수와 모델 설정은 환경 변수로 조정할 수 있습니다. 최종 검사를 통과하지 못한 결과는 자동 발행 대상에서 제외하고 로그를 통해 원인을 확인할 수 있도록 합니다.

## 개발 방향

- 수집기와 주제별 파이프라인의 결합도 낮추기
- 외부 소스의 실패를 구분해 진단 가능성 높이기
- 생성 결과의 구조적 품질과 출처 추적성 개선
- 생성, 검토, 발행 단계를 독립적으로 실행할 수 있도록 유지

## 라이선스

저장소의 `LICENSE` 파일을 참고하세요.


## 생성 콘텐츠 품질 계약

- 모든 카테고리는 구조 검사와 함께 MDX 태그의 짝, 사용자 정의 컴포넌트 호환성, 긴 설명 문단의 중복 여부를 검사합니다.
- 사용자 정의 JSX 컴포넌트는 기본적으로 금지합니다. 여러 `PUBLISH_TARGETS`를 함께 사용하는 경우 모든 대상에서 실제 구현된 컴포넌트만 `.env`의 `MDX_ALLOWED_COMPONENTS`에 쉼표로 지정하세요. 비워두면 일반 Markdown과 표준 HTML만 사용합니다.
- 한국어 초안은 코드와 설명의 변수명·속성명·자료형·입력·출력 일치 여부를 Writer와 Verifier가 함께 확인합니다. 알고리즘은 실행 테스트, 트러블슈팅은 원문-재현-원인-수정 코드 연결 검사를 추가로 수행합니다.
- 영어 번역은 모든 주제에서 기술 식별자, 인라인 코드, URL, 명령어, 버전, 예외명과 MDX 컴포넌트 이름이 보존되는지 검사합니다. 코드 블록 구조가 달라지면 번역을 보류하거나 원문 코드로 복원합니다.
- 이 검사는 생성 과정에서 반복적으로 발견된 결함을 줄이기 위한 자동 방어선입니다. 외부 서비스의 실제 동작이나 모든 실행 환경에서의 정확성, 최종 사이트의 빌드 성공까지 증명하지는 않습니다. 새 카테고리나 MDX 컴포넌트를 추가할 때는 발행 대상의 빌드 검사를 별도로 추가해야 합니다.

## Troubleshooting quality loop

- Troubleshooting stops redundant local rewrite calls when the same review findings persist.
- A topic-specific revision guide aligns the reproduced error, cause, and corrective code with the collected source. A deterministic check rejects Python `for`/`while` examples whose only body statement is `pass`.
- Optional cloud repair is disabled by default. Set `CLOUD_REPAIR_ENABLED=true` to let one external repair model revise a locally written troubleshooting draft that still fails review. The revised draft must pass the same deterministic checks and a final LLM review before publication.
- `OMNIROUTE_MODEL_REPAIRER` chooses the repair Combo/model; when empty it reuses `OMNIROUTE_MODEL_VERIFIER`. This extra repair and final review consume external API quota.


### Version-aware troubleshooting references

- Troubleshooting fetches the official pandas Copy-on-Write guide for pandas slice / chained-assignment topics when the official docs are reachable.
- The same official excerpt is supplied to both the Writer and Verifier and is listed as a source in the resulting MDX.
- Writer and revision instructions must distinguish the historical StackOverflow question context from current library behavior. Do not describe old warnings or APIs as current without matching official documentation.
- If the optional official-doc fetch fails, the pipeline continues with the original question and accepted answer; it must not invent current-version behavior.


## Troubleshooting source quality

- Korean blog references are filtered against the original question and accepted answer. Broad matches such as "Python" or "DataFrame" are insufficient when the source contains a specific warning/exception marker.
- The Writer and Verifier receive the same primary Q&A evidence plus any fetched official documentation. The Verifier can therefore check whether the article changed the reproduction or invented a cause.
- For the pandas `SettingWithCopyWarning` source, the exact original statement, historical pandas 0.16.2 context, upstream-slice explanation, and distinction between copying a subset and mutating the parent DataFrame are provided explicitly.
- The pandas official-doc excerpt includes the introductory version history (CoW first introduced in 1.5.0, optimizations in 2.0/2.1, default mode in 3.0), not only the later "Previous behavior" section.
- Failed official-document retrieval or extraction is logged; an official source is added to the article only when a usable excerpt was actually retrieved.


## Troubleshooting topic eligibility

- Troubleshooting candidates are screened against the original question/issue title and body before the Scout sees them.
- The gate requires an observable problem signal: an exception/error, a failed operation, an incorrect or unexpected result, a concrete performance/resource symptom, or a specific undesirable behavior such as a generator being exhausted after one iteration.
- Generic usage/how-to questions are excluded even when they contain broad technical words such as list, dictionary, generator, iteration, performance, problem, or issue.
- The selected source is checked again before accepted answers, comments, images, or Writer prompts are assembled. An accepted answer cannot create a symptom that the original question did not report.
- This gate does not require every valid troubleshooting topic to contain a named exception. Reproducible behavioral and performance problems remain eligible when the question describes the observed effect.
- The decision reason and matched signal types are stored in .meta.json as topic_eligibility. Raw question text is not copied into that metadata field.
- The gate is intentionally conservative: when the original question does not establish an actual failure/problem, the pipeline skips it instead of inventing a symptom. The next candidate is tried.

## Shared Evidence Bundle

- 각 카테고리의 기존 수집기를 유지하면서 `sources/evidence.py`가 `context_text`, `review_context`, `verifier_context`와 출처 메타데이터를 공통 자료 묶음으로 정규화합니다.
- Writer와 LLM Verifier는 하나의 `EvidenceBundle.render_for_prompt()` 결과를 공유합니다. 결정론적 검증기는 오류 재현/알고리즘 테스트/저장소 경로처럼 범위가 좁은 기존 검증 근거를 계속 별도로 사용합니다.
- 출처에는 내용과 URL을 기준으로 안정적인 ID, 역할, 우선순위, 플랫폼, 제목, URL이 부여됩니다. 현재 역할 분류는 출처 이력 추적용이며, 출처의 신뢰성을 자동으로 보증하지 않습니다.
- 생성된 `.meta.json`에는 출처 목록, 전체 수집 컨텍스트와 실제 LLM 전달 프롬프트의 SHA-256, Writer/Verifier 공통 프롬프트 길이, 잘림 여부, 결정론적 검증기 전용 근거의 길이와 SHA-256을 기록합니다. 원문 전체나 API 키는 메타데이터에 복사하지 않습니다.
- 출처 `priority`는 플랫폼/출처 유형을 구분하는 정렬용 신호일 뿐, 사실의 진위를 자동 판정하거나 모든 분야에서 공식 문서가 1차 자료보다 항상 우위라는 뜻은 아닙니다.
- 이 첫 단계는 기존 수집 결과를 통합하는 호환 계층입니다. 아직 문장별 주장(Claim Ledger)을 자동 추출하거나 각 주장을 개별 출처에 자동 귀속하지 않습니다. 해당 기능은 별도 단계에서 정확성 테스트를 추가해 도입합니다.

## 이미지 출처와 시각 검수

- 현재 이미지 수집은 AI 그림을 생성하는 기능이 아닙니다. 트러블슈팅에서는 원문 Q&A/이슈의 이미지 후보를 추출하고, 파일을 실제로 디코딩해 형식·크기·손상 여부를 확인합니다.
- 후보 이미지의 alt, 캡션, 주변 문맥, 원문 제목과 실제 픽셀을 함께 비전 모델에 전달합니다. 관련성, 직접성, 신뢰도(기본 0.82), 시각 자료 유형, 한국어·영어 대체 텍스트를 모두 통과한 이미지에 한해 렌더러가 삽입합니다.
- 이미지 검색으로 보조 수집한 Tistory/Velog 이미지는 사용하지 않습니다. 해당 블로그는 정확한 주제 제목과 본문이 함께 일치할 때만 텍스트 참고 자료로 사용할 수 있습니다. 첫 번째 검색 결과를 현상, 두 번째 결과를 해결 방법에 자동 배정하는 방식은 제거했습니다.
- 이미지 검수 모델이 설정되지 않았거나 이미지 입력을 지원하지 않거나 응답이 불완전하면 이미지는 제외됩니다. 글 생성은 이미지 없이 계속 진행합니다. 잘못된 이미지를 넣는 것보다 이미지가 없는 편을 우선합니다.
- 모델 작성자가 본문에 직접 넣은 Markdown 이미지, HTML img, Figure/Media/ImageGrid 이미지 요소는 카테고리 공통 결정론 검사에서 거부합니다. 도식은 원문 근거가 있는 flow 블록, 표, 코드 예시로 표현합니다.
- 비전 판정 결과는 생성된 .meta.json의 image_audit에 후보별 승인/거절 사유와 신뢰도를 기록합니다. API 키, 이미지 바이트, 전체 프롬프트는 기록하지 않습니다.
- 비전 검수는 이미지 내용과 글의 관련성을 확인하는 방어선이지, 이미지에 보이는 모든 기술 내용이 사실임을 증명하는 것은 아닙니다. 주장의 정확성은 기존 원문/공식 문서 근거와 카테고리별 Verifier가 별도로 검토해야 합니다.

### 이미지 검수 설정

비전 입력을 지원하는 OmniRoute 모델 또는 Combo의 정확한 모델 ID를 .env에 지정합니다.

~~~dotenv
OMNIROUTE_MODEL_IMAGE_REVIEWER=your-vision-capable-model-id
IMAGE_REVIEW_CONFIDENCE_THRESHOLD=0.82
IMAGE_REVIEW_MAX_CANDIDATES=6
IMAGE_REVIEW_TIMEOUT=45
~~~

- 기존 Writer/Verifier 모델을 자동으로 재사용하지 않습니다. 이미지 입력을 지원하는 모델을 명시해야 합니다.
- 지원 여부가 불확실하면 테스트 글 또는 이미지 검수 진단으로 먼저 확인하세요. 모델이 image_url 입력을 거부하면 해당 후보는 자동 제외됩니다.
- 모델을 지정하지 않으면 신규 글에는 이미지가 삽입되지 않습니다. 이 동작은 의도적인 fail-closed 기본값입니다.

## Baejoon bilingual article publishing

For a Next.js content tree with category subdirectories, configure the Baejoon target like this:

```json
{
  "posts_dir": "content",
  "en_posts_dir": "content/en",
  "category_subdirs": true
}
```

The publisher writes Korean articles to `content/<category>/<slug>.mdx` and English articles to `content/en/<category>/<slug>.mdx`. Keep the Korean and English slug identical so the website can switch directly between language editions. English publication remains guarded: when the paired English MDX is missing, the target is not published.


## Algorithm runtime verification

Algorithm notes must include one MDX-safe JSX comment named ALGORITHM_TESTS, using the wrapper `{/* ALGORITHM_TESTS { ... } */}` before the first section heading. Do not use raw HTML comments in MDX. The MDX compiler discards the JSX comment, so it is not rendered in Korean or English MDX.

- Each solution entry identifies the section (풀이 or 다른 풀이 방법), the zero-based index of its Python code block, and the function or Solution.method entrypoint.
- Each tested solution includes 3–8 cases, including at least one official LeetCode example marked with source_example: true, plus problem-specific edge cases.
- Use comparison: "unordered_list" only when the problem allows any output order. For in-place algorithms, include expected_args to validate the mutated inputs.
- Tree inputs use {"__type__": "TreeNode", "level_order": [1, 2, 3]}, linked-list inputs use {"__type__": "ListNode", "values": [1, 2, 3]}, and graph inputs use {"__type__": "GraphNode", "adjacency_list": [[2], [1]]}.
- For node-identity problems, use {"__type__": "TreeNodeRef", "path": "LR"} to identify a node in the first TreeNode argument by its left/right path. Set expected_node_path to the expected path in the cloned tree (empty string for the root, null when no node is returned).
- A Python alternative is also executed when its section contains a Python block and must have its own test entry.

The runner executes each selected code block in a separate Python child process with isolated interpreter flags, a minimal environment, an import allowlist, restricted builtins, AST policy checks, a timeout, and POSIX resource limits where available. This is defense-in-depth for generated examples, not a complete OS sandbox for hostile code. Do not expand the import allowlist without reviewing the exposed module surface and regression tests.


## Troubleshooting consistency checks

The application derives source evidence and error anchors from the retrieved question, accepted answer, and any official documentation. The Writer does not need to invent a hidden validation manifest or repeat source metadata in a special JSON comment.

- The reproduction and correction must address the same reported problem.
- Executable Python blocks are checked separately from REPL sessions, tracebacks, output, and diagrams.
- Current-version claims must be supported by current official documentation when behavior may have changed.
- The reviewer checks technical cause-and-fix consistency; harmless wording, identifier changes, and optional presentation differences are not standalone failure reasons.

The English translation validator also checks that inline code, version strings, exception names, and command-line flags are preserved. This is a traceability guard, not a semantic proof that every possible environment is fixed; the reviewer still checks whether the repair actually addresses the reported cause.

## Troubleshooting discovery and duplicate prevention

- Troubleshooting discovery starts with targeted Python error seeds, then broadens to Stack Overflow's accepted-answer Python question corpus sorted by votes, recent activity, and creation date.
- Broad searches request up to 100 items per page and keep per-sort page cursors in output_files/troubleshooting_discovery_state.json. Failed or duplicate-only pages are not treated as global topic exhaustion; later runs continue with another page.
- Local history and published Korean/English MDX files are checked before the Scout call. The entire history is never appended to the prompt.
- For each candidate, Scout receives only a bounded set of up to two likely related past topics. Retrieval uses the candidate question excerpt and compact symptom/cause/solution text extracted from existing MDX. These are comparison hints, not automatic duplicate verdicts.
- Exact source links and strong title duplicates are blocked deterministically. Meaning-level comparison is then limited to the small related-topic set, so different errors in the same library can still be selected.
- Stack Overflow remains the primary troubleshooting source, but the candidate pool also adds broad accepted-answer searches and closed GitHub issues with discussion/reaction signals. GitHub issues are supplemental; the detail collector retrieves comments and the same eligibility/review gates remain in force.
- The troubleshooting seed registry has been expanded across Python runtime, packaging, networking, Pandas/NumPy, PyTorch/TensorFlow, web frameworks, databases, image libraries, and async code. The Scout receives a larger candidate pool before choosing one topic.
- Algorithm discovery collects a larger random slice of LeetCode Easy/Medium problems and has a larger fallback slug registry. Candidates already approved or published are still filtered out.



## 콘텐츠 발행 상태와 소재 이력 점검

생성 파이프라인의 현재 상태는 다음 명령으로 조회할 수 있습니다.

```bash
uv run engine.py --status
uv run engine.py --status --status-refresh
uv run engine.py --status --status-json
uv run engine.py --status --status-json logs/content_status_20261202.json
```

명령줄에서 `uv run engine.py --status`를 실행하거나 대화형 선택 창에서 '게시글 상태 점검'을 선택할 수 있습니다. 원격 브랜치 갱신이 필요하면 '게시글 상태 점검 + 원격 새로고침' 또는 `--status-refresh`를 선택하세요.

콘솔에는 통계와 원격 저장소별 한국어/영문 발행 수만 표시하며, 전체 게시글 목록과 미발행 사유는 `output_files/reports/content_status_latest.md` 및 같은 이름의 JSON에 저장합니다. 날짜가 붙은 이력 보고서도 같은 폴더에 보존합니다.

상태 보고서는 `OUTPUT_DIR/<주제>/*.mdx`의 로컬 초안과 `PUBLISH_TARGETS`에 지정한 각 저장소를 대조합니다.

- **원격 저장소별 발행 수:** 각 저장소의 `origin/<branch>`에 실제 존재하는 파일만 집계합니다. 한국어 게시글 수와 영문 파일 수를 별도로 표시하고, 트러블슈팅/알고리즘/논문 리뷰/오픈소스 등 주제별 수량도 제공합니다. 작업 트리 또는 로컬 `HEAD`에만 존재하고 push되지 않은 파일은 원격 발행 수에 포함하지 않습니다.
- **로컬 초안 현황:** 주제별 전체 초안, 원격 반영, 미발행/미확인, 검수 미통과, 영문 미보유 수량을 요약합니다. 게시글별 상세 목록은 주제별로 묶고, 미발행 목록은 상태와 주제별로 다시 분류합니다.
- **원격 중복 검사:** 같은 원문 URL을 가진 중복 게시글을 저장소 내부/언어별로 확인하고, 제목과 본문 문맥을 비교한 유사 주제 후보도 저장소 내부와 저장소 간으로 나누어 표시합니다. 서로 다른 대상 블로그에 같은 글을 복제한 정상 미러링은 유사 중복으로 처리하지 않습니다. 자동 판정이 어려운 유사 주제는 후보로만 표시하므로 실제 게시글 내용을 확인한 뒤 판단해야 합니다.

기본 `--status`는 마지막으로 가져온 원격 추적 참조를 사용합니다. 최신 원격 현황을 확인하려면 `--status-refresh`를 사용하세요.

Git 판정은 대상 저장소의 작업 트리, `HEAD`, `origin/<branch>`의 파일 목록을 대조합니다. 기본 `--status`는 원격 fetch를 하지 않고 마지막으로 가져온 참조를 사용합니다. `--status-refresh`는 각 게시 대상 저장소에서 `git fetch origin <branch>`를 실행한 다음 같은 검사를 수행합니다. **원격에 새 커밋이 없으면 게시 수량과 파일 상태가 이전 실행과 똑같이 나오는 것이 정상입니다.** 실행 결과에는 저장소별로 '새 원격 변경 반영', '변경 없음', '실패'를 표시합니다. 이 작업은 `origin/<branch>` 참조만 갱신하며 checkout, 현재 브랜치, 작업 중인 파일은 변경하지 않습니다. Git push 여부는 확인할 수 있지만 Vercel 빌드/배포 완료까지 확인하지는 않습니다.

### 생성 소재 이력

- `state/history.json`: 한국어 검수를 통과한 원문 소재 이력
- `state/attempt_history.json`: 작성 시도한 모든 소재 이력. 검수 미통과, Writer 실패, 영문 번역 실패도 기록합니다.
- 기존 `output_files/history.json`과 `output_files/attempt_history.json`이 있으면 다음 이력 기록 때 기존 항목을 보존하면서 `state/`로 옮깁니다.
- 검수 실패, Writer 실패, 영문 번역 실패는 자동 후보에서 영구 제외하지 않습니다. 실패 직후 30분 동안은 같은 실행에서 반복 선택되지 않도록 잠시 보류하고, 다음 수집에서 다시 발견되면 재시도할 수 있습니다. 같은 소재가 3회 연속 실패하면 7일 동안 추가로 쉬게 한 뒤 다시 후보로 돌립니다.
- 정상 검수를 통과한 소재는 발행 성공 여부와 별개로 소비된 소재로 관리해 중복 생성하지 않습니다. 영문 번역 실패는 검수 통과 소재로 확정하지 않으므로 재시도 대상에 남습니다.
- 실패 초안은 중복 방지의 확정 기준으로 사용하지 않습니다. 반대로 정상 검수된 로컬 초안과 발행 대상에 존재하는 게시글은 계속 중복 검사에 포함됩니다.
- 소재 이력 JSON은 이 파이프라인 Git 저장소에서 버전 관리할 수 있도록 `state/`에 저장합니다. 생성 실행 중 파일은 자동 커밋/푸시되지 않으므로 다른 PC와 공유하려면 변경된 JSON을 검토한 후 직접 커밋하고 푸시해야 합니다.
- 이력 JSON이 손상되면 빈 이력으로 간주해 중복 생성을 허용하지 않습니다. 파이프라인을 중단하고 원본 파일을 복구하도록 오류를 표시합니다.

상태 점검은 파일을 삭제하거나 발행 작업을 실행하지 않는 읽기 전용 기능입니다.


### 누적 초안 자동 복구와 일일 재발행

영문 번역이 끝난 글을 즉시 올릴지, 기존 글을 다시 검수할지, 누적된 미발행 글을 한꺼번에 정비할지 작업을 나눠 실행할 수 있습니다.

```bash
# 한국어 검수 통과 초안 중 영문 MDX 누락/실패분만 번역합니다. 발행하지 않습니다.
uv run engine.py --translate-pending

# 한국어 검수 통과 + 최신 영문 번역까지 준비된 글만 발행합니다.
# Writer/Reviewer/Translator를 다시 호출하지 않고 MDX를 확인한 뒤 발행합니다.
uv run engine.py --publish-ready

# 누적된 미발행 초안을 원문 근거로 재검수/수정하고, 필요한 경우에만 번역한 뒤 발행합니다.
uv run engine.py --maintenance

# 처리량 제한 (기본 BACKLOG_MAX_PER_RUN=8)
uv run engine.py --maintenance --backlog-limit 12

# 이전 명령 이름과의 호환 별칭 (--maintenance와 같은 동작)
uv run engine.py --publish-backlog
```

각 명령의 역할은 서로 다릅니다.

- **`--translate-pending`:** 이미 한국어 검수를 통과한 글의 영문판만 생성/복구합니다. 이 명령 자체로는 발행하지 않습니다. 번역이 완료된 뒤 곧바로 올리고 싶으면 `--publish-ready`를 실행하면 됩니다. 다음 `scheduler.py`의 정비 과정에서도 발행 조건을 통과하면 올라갑니다.
- **`--publish-ready`:** 한국어 검수 통과 기록이 있고, 현재 한국어 파일과 연결된 영문 번역이 준비된 글만 발행합니다. Writer/Reviewer/Translator를 호출하지 않으며 최종 MDX 검사와 원격 충돌 확인은 수행합니다. `HOLD_THIRD_PARTY=true`이면 원문 자료를 다시 확인해 제3자 자료의 권리 상태를 판단할 수 없는 글은 보류합니다.
- **`--maintenance`:** 누적 미발행 초안을 원문 근거로 다시 검수하고 필요한 부분을 수정합니다. 영문 번역이 없거나 현재 한국어 초안보다 오래된 경우에만 번역을 다시 만든 후 발행합니다. 이미 최신 상태인 영문 번역은 재사용합니다.
- **`--publish-backlog`:** 이전 이름과의 호환을 위한 별칭입니다. `--maintenance`와 완전히 같은 기능이므로 둘 중 하나만 사용하면 됩니다.

대화형 메뉴에서는 위 기능이 **기존 초안 번역/발행 관리** 아래에 모여 있습니다. 최상위 메뉴는 신규 글 작성, 기존 초안 번역/발행 관리, 게시 현황 확인, 로컬 초안 정리/복구, 연결 및 모델 진단, 검수 완료 초안 직접 발행으로 구성됩니다.

매일 자동 실행하는 `scheduler.py`는 신규 글 생성 전에 `--maintenance`와 같은 누적 초안 정비를 먼저 실행합니다. 기본적으로 실행당 최대 8편을 처리하며, `.env`의 `BACKLOG_MAX_PER_RUN`으로 조정할 수 있습니다. 미처리/수정된 글을 먼저 처리하고, 이미 시도한 실패/보류 글은 처리 시각을 기록해 뒤로 순환시키므로 특정 실패 글이 매일 같은 처리량을 독점하지 않습니다. 원격 자동 발행을 수행하려면 `.env`에서 `AUTO_PUSH=true`여야 합니다. `AUTO_PUSH=false`인 경우 발행 모드는 시작 단계에서 중단합니다.

전체 정비의 흐름은 다음과 같습니다.

1. 기존 로컬 초안과 메타데이터를 읽고, 해당 카테고리의 원문·공식 자료를 다시 수집하거나 저장된 검수 근거를 확인합니다.
2. 초안을 바탕으로 Writer가 필요한 부분을 수정하고, 카테고리 Reviewer와 결정론적 검사를 다시 실행합니다. 알고리즘은 기존 `ALGORITHM_TESTS` 입력/기대값을 유지한 상태로 다시 실행합니다.
3. 한국어 검수와 MDX 검증을 통과한 뒤, 영문판이 없거나 원문 초안보다 오래된 경우에만 번역합니다. 최신 영문 파일은 재사용합니다.
4. 원격 브랜치 최신 정보를 가져오고 같은 경로의 기존 게시글과 비교합니다. 원격 파일이 동일하면 중복 커밋 없이 건너뛰며, 다른 내용이 존재하면 덮어쓰지 않고 충돌로 보류합니다.
5. 모든 검증을 통과하고 충돌이 없을 때만 Git commit/push를 수행합니다. 결과는 `output_files/reports/backlog_latest.json` 및 날짜/시간 보고서에 기록됩니다.

**안전상 자동 보류되는 경우:** 원문 자료를 다시 확인할 수 없거나 검수 근거가 부족한 글, 최종 검수/MDX 검사를 통과하지 못한 글, 기존 원격 경로에 다른 내용이 있는 글, `HOLD_THIRD_PARTY=true`에서 제3자 이미지/자료 허가 확인이 필요한 글은 자동 발행하지 않습니다. 이는 사용자의 수동 게시를 요구하는 일반 경로가 아니라, 근거/권리/충돌을 확정할 수 없는 예외를 안전하게 멈추는 정책입니다.

### 로컬 초안 정리와 복구

생성 실패/검수 미통과/중복 초안처럼 로컬에 남은 파일은 대화형 메뉴의 **'로컬 게시글 파일 정리/복구'**에서 관리할 수 있습니다.

```bash
# 파일을 이동하지 않고 정리 후보만 확인
uv run engine.py --cleanup-preview

# 후보 확인 후 유형별로 격리하거나 복구
uv run engine.py --cleanup
```

정리 메뉴는 다음 유형을 따로 보여줍니다.

- **검수 미통과 초안:** 한국어 검수에 실패한 MDX와 메타데이터를 격리합니다. 소재 이력은 남기므로 다음 실행에서 재시도할 수 있습니다.
- **동일 원문 중복 초안:** 원문 URL/주제 기준으로 동일한 소재가 여러 로컬 파일에 있으면 발행 또는 검수 상태가 더 좋은 초안을 보존하고 나머지를 격리 후보로 제시합니다.
- **빈 파일/더미 초안 및 고아 메타데이터:** 내용이 비어 있거나 명시적인 임시 작성 문구만 있는 MDX, 대응하는 한국어 MDX가 없는 메타데이터를 정리 후보로 제시합니다.
- **실패한 영문 번역 파일:** 번역 실패 상태인데 영문 MDX 파일이 남아 있을 때 영문 파일만 격리합니다. 한국어 초안은 유지합니다.

격리는 삭제가 아닙니다. 선택한 파일은 `output_files/_quarantine/<실행 시각>/`로 이동하고 원래 경로, 사유, SHA-256을 `manifest.json`에 기록합니다. 정리 메뉴에서 격리 보관함을 선택해 원래 위치로 복구할 수 있으며, 원래 경로에 새 파일이 있으면 덮어쓰지 않고 충돌로 보고합니다.

의미상 유사하다는 이유만으로 자동 격리하지는 않고 수동 검토 후보로만 표시합니다. 발행 대상 저장소, 이미지/에셋 파일, `state/history.json`, `state/attempt_history.json`은 정리하지 않습니다. 검수 통과 후 발행만 실패한 정상 초안도 재발행할 수 있도록 그대로 보존합니다. 격리된 파일은 일반 로컬 초안/발행 현황 집계에서 제외됩니다.
