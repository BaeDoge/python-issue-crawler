"""
통합 엔진 — 주제 생성 -> 검증 -> 포트폴리오 레포에 발행
========================================================================
수동 실행(원할 때마다):
    uv run pipeline/engine.py                       # 메뉴에서 선택
    uv run pipeline/engine.py --topic troubleshooting
    uv run pipeline/engine.py --topic algorithm
    uv run pipeline/engine.py --topic both           # 트러블슈팅 + 알고리즘
    uv run pipeline/engine.py --topic all            # 등록된 모든 주제 한 편씩
    uv run pipeline/engine.py --topic algorithm --count 3  # 알고리즘 3편 생성
    uv run pipeline/engine.py --topic both --count 2      # 각 주제 2편씩, 총 4편

후보가 안 나오거나 생성이 실패할 때(접속 문제 점검):
    uv run pipeline/engine.py --diagnose

보류된 초안 발행(원저작자 허가 확인 후):
    uv run pipeline/engine.py --publish-draft output_files/troubleshooting/xxx.mdx

자동 반복 실행(하루 1회)은 scheduler.py를 쓰세요:

발행 규칙:
- 검증을 최종 통과하지 못한 글은 자동 발행하지 않고 로컬에만 남깁니다.
- 다른 사람의 이미지(스크린샷)나 블로그 글을 참고한 글은 AUTO_PUSH 설정과 무관하게
  자동 발행하지 않고 로컬에만 남깁니다(HOLD_THIRD_PARTY=true일 때) — 원저작자 허가를 받은
  뒤 --publish-draft로 직접 발행해주세요.
- --no-publish를 붙이면 어떤 경우든 발행하지 않습니다.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from datetime import datetime

from config import AUTO_PUSH, HOLD_THIRD_PARTY, LOG_DIR, OUTPUT_DIR, PUBLISH_TARGETS, BACKLOG_MAX_PER_RUN
from topics import TOPICS, topic_choices
from publish.git_publish import publish_note


def _parse_args():
    parser = argparse.ArgumentParser(description="기술 콘텐츠를 생성하고 설정된 저장소에 발행합니다")
    parser.add_argument("--topic", choices=[*TOPICS.keys(), "both", "all"], help="생성할 주제 (생략하면 메뉴가 뜸)")
    parser.add_argument(
        "--review-candidates",
        nargs="?",
        const="all",
        choices=[*TOPICS.keys(), "all"],
        metavar="TOPIC",
        help="후보만 수집해 기존 글과 비교하고, 승인한 후보만 생성 (예: --review-candidates troubleshooting)",
    )
    parser.add_argument("--discover-opensource", action="store_true", help="GitHub 인기/최근 활동 후보만 탐색하고 목록을 출력 (글 생성/발행 안 함)")
    parser.add_argument("--count", type=int, default=1,
                        help="주제별 생성 편수 (기본값: 1, --topic both이면 각 주제에 적용)")
    parser.add_argument("--publish-target", action="append",
                        choices=[target["name"] for target in PUBLISH_TARGETS] or None,
                        metavar="NAME", help="발행할 저장소 이름. 여러 번 지정 가능하며, 생략하면 전체 대상에 발행")
    parser.add_argument("--stop-on-error", action="store_true",
                        help="한 편 생성에 실패하면 남은 반복을 중단")
    parser.add_argument("--no-publish", action="store_true", help="생성만 하고 발행 대상 저장소에는 올리지 않음")
    parser.add_argument("--diagnose", action="store_true",
                        help="자료 수집 소스와 LLM 모델 연결을 함께 진단")
    parser.add_argument("--llm-diagnose", action="store_true",
                        help="OmniRoute를 통해 역할별/추가 지정 모델의 실제 생성 호출을 테스트")
    parser.add_argument("--publish-draft", metavar="MDX_PATH",
                        help="이미 생성된(보류 중인) mdx 초안을 포트폴리오 레포에 발행")
    parser.add_argument("--deploy", action="store_true",
                        help="누적 로컬 커밋을 전체 빌드 검사 후 한 번씩 원격 push")
    parser.add_argument("--status", action="store_true",
                        help="로컬 초안, PUBLISH_TARGETS 게시글, 중복 소재 및 이력 Git 추적 상태를 점검")
    parser.add_argument("--status-refresh", action="store_true",
                        help="원격 저장소의 최신 origin/<branch>를 가져온 뒤 게시 상태 비교 (원격 변경이 없으면 결과는 동일)")
    parser.add_argument("--status-json", nargs="?", const="",
                        metavar="PATH",
                        help="상태 점검 상세 JSON을 추가 저장 (경로 생략 시 output_files/reports/content_status_latest.json)")
    parser.add_argument("--cleanup", action="store_true",
                        help="로컬 실패/중복/검수 미통과 초안 정리 및 복구 메뉴 실행")
    parser.add_argument("--cleanup-preview", action="store_true",
                        help="로컬 정리 후보만 확인하고 파일은 이동하지 않음")
    parser.add_argument("--audit-readability", action="store_true",
                        help="state/와 output_files/의 과거 MDX 글을 새 언어별 가독성 기준으로 보고만 함 (수정/발행 안 함)")
    parser.add_argument("--translate-pending", action="store_true",
                        help="검수 통과 초안 중 영문 MDX 누락/실패분만 다시 번역 (발행하지 않음)")
    parser.add_argument("--publish-ready", action="store_true",
                        help="이미 한국어 검수를 통과하고 최신 영문 번역까지 준비된 초안만 재검수 없이 발행")
    parser.add_argument("--publish-backlog", action="store_true",
                        help="--maintenance의 이전 이름과 호환되는 별칭 (누적 초안 재검수/번역/발행)")
    parser.add_argument("--maintenance", action="store_true",
                        help="누적 미발행 초안을 원문 기반으로 재검수/수정하고 필요한 영문 번역 후 자동 발행")
    parser.add_argument("--retry-failed", action="store_true",
                        help="이전 백로그 실행에서 실패/보류된 초안만 다시 처리")
    parser.add_argument("--backlog-limit", type=int, default=None,
                        help="한 번에 처리할 누적 초안 수 (기본: BACKLOG_MAX_PER_RUN 환경변수 또는 1)")
    return parser.parse_args()


def _resolve_via_inquirer() -> str:
    """Show a small task-oriented menu, then reveal details only within a category."""
    import inquirer

    topic_labels = {f"{label} ({key})": key for key, label in topic_choices()}

    while True:
        category = inquirer.list_input(
            "어떤 작업을 할까요?",
            choices=[
                "신규 게시글 작성",
                "신규 주제 후보 검토",
                "기존 초안 번역/발행 관리",
                "게시 현황 확인",
                "로컬 초안 정리/복구",
                "연결 및 모델 진단",
                "검수 완료 초안 직접 발행",
                "누적 작성분 빌드 검사 후 배포",
                "종료",
            ],
        )

        if category == "종료":
            return "exit"

        if category == "신규 게시글 작성":
            choice = inquirer.list_input(
                "작성할 게시글 유형을 선택하세요.",
                choices=[
                    *topic_labels.keys(),
                    "트러블슈팅 + 알고리즘 (both)",
                    "전체 주제 한 편씩 (all)",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            if choice.startswith("트러블슈팅 + 알고리즘"):
                return "both"
            if choice.startswith("전체 주제"):
                return "all"
            return topic_labels[choice]

        if category == "신규 주제 후보 검토":
            return "candidate-review"

        if category == "기존 초안 번역/발행 관리":
            choice = inquirer.list_input(
                "기존에 생성된 로컬 초안에 어떤 작업을 할까요?",
                choices=[
                    f"영문 번역만 처리 (발행하지 않음, 기본 최대 {BACKLOG_MAX_PER_RUN}편/회)",
                    f"번역 완료 + 한국어 검수 통과 글만 발행 (재검수 없음, 기본 최대 {BACKLOG_MAX_PER_RUN}편/회)",
                    f"누적 미발행 초안 전체 정비 (재검수 + 필요한 번역 + 발행, 기본 최대 {BACKLOG_MAX_PER_RUN}편/회)",
                    "이전 실패/보류 초안만 재시도",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            if choice.startswith("영문 번역만"):
                return "translate-pending"
            if choice.startswith("번역 완료"):
                return "publish-ready"
            if choice.startswith("이전 실패/보류"):
                return "retry-failed"
            return "maintenance"

        if category == "게시 현황 확인":
            choice = inquirer.list_input(
                "원격 저장소 기준으로 게시 상태를 어떻게 확인할까요?",
                choices=[
                    "마지막으로 가져온 원격 정보로 빠르게 확인",
                    "원격 최신 정보 fetch 후 확인 (변경이 없으면 결과 동일)",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            return "status-refresh" if choice.startswith("원격 최신 정보") else "status"

        if category == "로컬 초안 정리/복구":
            return "cleanup"

        if category == "연결 및 모델 진단":
            choice = inquirer.list_input(
                "어떤 진단을 실행할까요?",
                choices=[
                    "자료 수집 소스 + LLM 연결 전체 진단",
                    "LLM 모델 호출만 테스트",
                    "이전 메뉴",
                ],
            )
            if choice == "이전 메뉴":
                continue
            return "llm-diagnose" if choice.startswith("LLM 모델") else "diagnose"

        if category == "검수 완료 초안 직접 발행":
            return "manual-publish"

        if category == "누적 작성분 빌드 검사 후 배포":
            return "deploy"



def _publication_status(publish_result: dict) -> str:
    targets = publish_result.get("targets") or []
    if publish_result.get("ok"):
        if targets and all(item.get("pushed") for item in targets):
            return "pushed"
        if targets and all(item.get("committed") or item.get("ok") for item in targets):
            if any(item.get("committed") and not item.get("pushed") for item in targets):
                return "committed_pending_push"
            return "committed_or_already_present"
        return "published"
    if any(item.get("committed") for item in targets):
        return "partial_publish_failure"
    return "publish_failed"


def _save_publication_state(meta_path, status: str, *,
                            publish_result: dict | None = None,
                            reason: str = "") -> None:
    """Persist why a generated local note was or was not sent to publish targets."""
    if not meta_path:
        return
    path = Path(meta_path)
    if not path.is_file():
        return
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("메타데이터 최상위 값이 JSON 객체가 아닙니다.")
        target_rows = []
        for item in (publish_result or {}).get("targets", []) or []:
            target_rows.append({
                "target": item.get("target", ""),
                "ok": bool(item.get("ok")),
                "committed": bool(item.get("committed")),
                "pushed": bool(item.get("pushed")),
                "stage": item.get("stage", ""),
                "message": item.get("message", ""),
            })
        meta["publication"] = {
            "status": status,
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "auto_push": AUTO_PUSH,
            "reason": reason,
            "targets": target_rows,
        }
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"발행 상태를 메타데이터에 기록하지 못했습니다: {path} ({exc})")


def run_one(
    topic_key: str,
    publish: bool,
    target_names: list[str] | None = None,
    *,
    selected_candidate: dict | None = None,
    candidate_pool: list | None = None,
) -> dict:
    print(f"\n{'=' * 60}\n[{topic_key}] 생성 시작\n{'=' * 60}")
    if selected_candidate is not None:
        from topics._common import run_topic
        result = run_topic(TOPICS[topic_key].SPEC, selected_candidate=selected_candidate)
    elif candidate_pool is not None and getattr(TOPICS[topic_key], "SPEC", None) is not None:
        from topics._common import run_topic
        result = run_topic(TOPICS[topic_key].SPEC, candidate_pool=candidate_pool)
    else:
        result = TOPICS[topic_key].run()
    if not result.get("ok"):
        print(f"[{topic_key}] 생성 실패/스킵: {result.get('reason')}")
        return result

    if result.get("english_translation_failed"):
        _save_publication_state(
            result.get("meta_path"), "blocked_english_translation",
            reason="필수 영문 MDX가 준비되지 않아 이중언어 발행을 보류했습니다.",
        )
        print(f"[{topic_key}] 한국어 검수는 통과했지만 영문 번역이 준비되지 않아 발행을 보류합니다.")
        for attempt in result.get("english_translation_diagnostics", []):
            if not attempt.get("passed"):
                print(f"  번역 {attempt.get('attempt')}: {'; '.join(attempt.get('issues', []))}")
        return result

    if not publish:
        _save_publication_state(
            result.get("meta_path"), "skipped_no_publish",
            reason="발행 대상 선택 또는 실행 옵션에 따라 발행 단계를 건너뛰었습니다.",
        )
        print(f"[{topic_key}] 발행 설정에 따라 발행은 건너뜀. 파일: {result['path']}")
        return result

    if not result.get("passed"):
        review_issues = result.get("review_issues") or result.get("final_issues") or []
        if review_issues:
            print(f"[{topic_key}] 최선의 초안에 대한 최종 검수 지적:")
            for issue_index, issue in enumerate(review_issues, 1):
                print(f"  {issue_index}. {issue}")
        if result.get("review_diagnostic_path"):
            print(f"[{topic_key}] 라운드별 상세 진단: {result['review_diagnostic_path']}")
        _save_publication_state(
            result.get("meta_path"), "blocked_review",
            reason="한국어 검수 또는 최종 MDX 검증을 통과하지 못했습니다.",
        )
        print(f"[{topic_key}] ⚠️ 검증을 최종 통과하지 못한 결과물입니다. "
              "자동 발행을 건너뛰고 로컬 파일만 남깁니다 — 직접 검토 후 수동으로 올려주세요.")
        print(f"파일: {result['path']}")
        return result

    if HOLD_THIRD_PARTY and result.get("has_third_party"):
        print(f"[{topic_key}] 다른 사람의 이미지/블로그 글을 참고한 글이라 자동 발행을 보류합니다. "
              "원저작자 허가를 받으신 뒤 아래 명령으로 발행해주세요:")
        print(f"  uv run pipeline/engine.py --publish-draft \"{result['path']}\"")
        result["held_for_permission"] = True
        _save_publication_state(
            result.get("meta_path"), "held_for_permission",
            reason="제3자 자료의 사용 허가 확인 전까지 자동 발행을 보류합니다.",
        )
        return result

    pub = publish_note(
        result["path"], title=result.get("title", ""), content_type=topic_key,
        image_files=result.get("image_files"), target_names=target_names,
    )
    print(f"[{topic_key}] 발행 결과:\n{pub['message']}")
    result["publish"] = pub
    _save_publication_state(
        result.get("meta_path"), _publication_status(pub), publish_result=pub,
        reason=pub.get("message", ""),
    )
    return result


def publish_draft(mdx_path: str) -> dict:
    """보류 중이던 초안을 발행한다. 같은 폴더의 .meta.json에서 제목/타입/이미지
    목록을 읽어온다."""
    path = Path(mdx_path)
    meta_path = path.with_suffix(".meta.json")
    if not path.exists():
        print(f"파일을 찾을 수 없습니다: {path}")
        return {"ok": False}
    if not meta_path.exists():
        print(f"메타 파일이 없습니다: {meta_path} (같은 폴더에 있어야 합니다)")
        return {"ok": False}

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    pub = publish_note(path, title=meta.get("title", ""), content_type=meta.get("content_type", "note"),
                       image_files=meta.get("image_files", []))
    _save_publication_state(
        meta_path, _publication_status(pub), publish_result=pub,
        reason=pub.get("message", ""),
    )
    print(f"발행 결과:\n{pub['message']}")
    return pub



def run_manual_deploy() -> dict:
    """Build-check every repository with pending commits, then push them once."""
    from publish.git_publish import deploy_pending_commits

    result = deploy_pending_commits()
    print("배포 결과:\n" + result.get("message", ""))
    if not result.get("ok"):
        raise SystemExit(1)
    if result.get("pushed"):
        print("모든 사전 빌드 검사를 통과한 저장소의 원격 push를 완료했습니다.")
    return result


def run_status_report(*, refresh_remote: bool = False, json_destination=None) -> dict:
    from status_report import (
        build_status_report,
        print_status_report,
        write_status_files,
        write_status_json,
    )

    if refresh_remote:
        print(
            "원격 새로고침은 각 게시 대상 저장소에서 origin/<branch>의 최신 정보를 가져오는 작업입니다. "
            "원격에 새 커밋이 없으면 게시 현황 결과는 이전과 동일합니다. 작업 중인 파일이나 브랜치는 변경하지 않습니다."
        )
    report = build_status_report(refresh_remote=refresh_remote)
    files = write_status_files(report)
    print_status_report(report)
    print(f"상세 보고서: {files['markdown']}")
    print(f"JSON 보고서: {files['json']}")
    if json_destination is not None:
        custom_path = write_status_json(report, json_destination or None)
        if custom_path.resolve() != files["latest_json"].resolve():
            print(f"추가 JSON 보고서: {custom_path}")
    if any(item.get("kind") == "history_integrity" for item in report.get("errors", [])):
        raise SystemExit("소재 이력 파일이 손상되었습니다. 원본을 보존하고 JSON을 복구해주세요.")
    return report



def run_backlog_maintenance(
    *,
    mode: str = "all",
    limit: int | None = None,
    retry_attempted: bool = False,
) -> dict:
    from backlog import run_backlog_maintenance as run_manager

    return run_manager(
        mode=mode,
        limit=limit,
        refresh_remotes=True,
        retry_attempted=retry_attempted,
    )


def run_cleanup_manager(*, preview_only: bool = False) -> dict:
    from cleanup_manager import run_cleanup_manager as run_manager

    return run_manager(preview_only=preview_only)


def _prompt_candidate_publication_target() -> tuple[bool, list[str] | None]:
    """Ask where one explicitly approved candidate should be published."""
    import inquirer

    if not PUBLISH_TARGETS:
        print("ℹ️ PUBLISH_TARGETS가 없어 생성한 글은 로컬에만 저장됩니다.")
        return False, None

    all_targets_label = (
        "전체 등록 저장소에 자동 발행(push)"
        if AUTO_PUSH
        else "전체 등록 저장소에 로컬 커밋(수동 배포 대기)"
    )
    labels = {
        "발행하지 않고 로컬에만 저장": [],
        all_targets_label: None,
    }
    for target in PUBLISH_TARGETS:
        labels[f"{target['name']} ({target['branch']})"] = [target["name"]]

    selected = inquirer.list_input(
        "승인한 후보로 생성한 글의 저장 위치를 선택하세요.",
        choices=list(labels),
    )
    target_names = labels[selected]
    return bool(target_names is None or target_names), target_names


def _candidate_area(candidate: dict) -> str:
    area = (
        candidate.get("topic_area")
        or candidate.get("group")
        or candidate.get("category")
        or candidate.get("type")
        or candidate.get("language")
    )
    if area:
        return str(area)
    tags = candidate.get("tags") or candidate.get("topics") or []
    return ", ".join(str(tag) for tag in tags[:4]) if tags else "분야 미확인"


def _print_candidate_details(topic_key: str, candidate: dict) -> None:
    """Show source evidence and retrieved prior topics before asking for approval."""
    title = str(candidate.get("title") or "(제목 없음)")
    area = _candidate_area(candidate)
    source = candidate.get("source") or candidate.get("platform") or "출처 미확인"
    print("\n" + "=" * 72)
    print(f"[{TOPICS[topic_key].LABEL}] {title}")
    print(f"분야: {area}")
    print(f"출처: {source}")
    for key, label in (
        ("signal", "검색 신호"),
        ("ranking_score", "관심도 우선순위"),
        ("publication_date", "발행일"),
        ("year", "발행 연도"),
        ("authors", "저자"),
        ("venue", "학술지/학회"),
        ("cited_by_count", "인용 수"),
        ("language", "주요 언어"),
        ("stars", "GitHub Stars"),
        ("forks", "GitHub Forks"),
        ("license", "라이선스"),
        ("meta", "출처 메타데이터"),
        ("technology_tag", "검색 태그"),
    ):
        value = candidate.get(key)
        if value:
            if isinstance(value, (list, tuple)):
                value = ", ".join(str(part) for part in value)
            print(f"{label}: {value}")
    description = (
        candidate.get("description")
        or candidate.get("summary")
        or candidate.get("abstract")
        or candidate.get("body_excerpt")
    )
    if description:
        print("\n후보 설명/초록/원문 발췌:")
        print(str(description).strip()[:1100])
    if candidate.get("link"):
        print(f"원문: {candidate['link']}")

    related = candidate.get("review_related_topics") or []
    print("\n기존 글과 유사한 주제:")
    if not related:
        print("- 비교 인덱스에서 뚜렷한 관련 주제를 찾지 못했습니다.")
    else:
        for item in related:
            score = float(item.get("score") or 0)
            print(f"- 유사 점수 {score:.2f}: {item.get('title') or '(제목 없음)'}")
            context = str(item.get("topic_context") or "").strip()
            if context:
                print(f"  기존 글 요약: {context[:220]}")
        print("  ※ 유사 점수는 제목·본문 핵심 단어 기반 참고값이며, 중복 판정이나 확률은 아닙니다.")
    print("=" * 72)


def run_candidate_review(topic_key: str | None = None, *, limit: int = 24) -> dict:
    """Interactively inspect candidates, then generate only the candidate the user approves."""
    import inquirer
    from candidate_review import collect_candidate_preview

    if topic_key is None:
        topic_labels = {
            f"{module.LABEL} ({key})": key
            for key, module in TOPICS.items()
        }
        selected_topic = inquirer.list_input(
            "어떤 분야의 신규 후보를 검토할까요?",
            choices=[*topic_labels.keys(), "이전 메뉴"],
        )
        if selected_topic == "이전 메뉴":
            return {"ok": True, "cancelled": True}
        topic_key = topic_labels[selected_topic]

    if topic_key not in TOPICS:
        raise ValueError(f"알 수 없는 주제입니다: {topic_key}")

    while True:
        module = TOPICS[topic_key]
        print(f"\n[{module.LABEL}] 신규 후보만 수집합니다. 글 생성이나 LLM 검수는 실행하지 않습니다.")
        preview = collect_candidate_preview(module.SPEC, limit=limit)
        print(
            f"검색 결과 {preview['discovered_count']}개 / "
            f"기존 글·이력 중복 제외 {len(preview['duplicate_skips'])}개 / "
            f"검토 가능한 신규 후보 {preview['candidate_count']}개"
        )
        for skipped in preview["duplicate_skips"][:8]:
            candidate = skipped.get("candidate") or {}
            matched = skipped.get("matched_title")
            suffix = f" (기존 글: {matched})" if matched else ""
            print(f"  [중복 제외] {candidate.get('title', '')}: {skipped.get('reason', '')}{suffix}")

        candidates = preview["candidates"]
        if not candidates:
            print("검토 가능한 신규 후보가 없습니다. 다음 실행에서는 새로운 검색 구간을 확인해보세요.")
            return {"ok": False, "reason": "no_candidates", "preview": preview}

        while True:
            candidate_labels = {}
            choices = []
            for item in candidates:
                index = item["preview_index"]
                label = (
                    f"[{index}] [{_candidate_area(item)}] "
                    f"{str(item.get('title') or '(제목 없음)')[:100]}"
                )
                candidate_labels[label] = item
                choices.append(label)
            choices.extend(["후보 다시 수집", "이전 메뉴"])
            selected_label = inquirer.list_input(
                "상세 비교할 후보를 선택하세요.",
                choices=choices,
            )
            if selected_label == "이전 메뉴":
                return {"ok": True, "cancelled": True, "preview": preview}
            if selected_label == "후보 다시 수집":
                break

            candidate = candidate_labels[selected_label]
            _print_candidate_details(topic_key, candidate)
            action = inquirer.list_input(
                "이 후보를 어떻게 처리할까요?",
                choices=[
                    "이 후보로 생성 진행",
                    "다른 후보 검토",
                    "후보 다시 수집",
                    "이전 메뉴",
                ],
            )
            if action == "이전 메뉴":
                return {"ok": True, "cancelled": True, "preview": preview}
            if action == "후보 다시 수집":
                break
            if action == "다른 후보 검토":
                continue

            publish, target_names = _prompt_candidate_publication_target()
            print("\n선택한 후보 하나만 기존 Writer/Verifier 파이프라인으로 전달합니다.")
            return run_one(
                topic_key,
                publish=publish,
                target_names=target_names,
                selected_candidate=candidate,
            )
        # The user explicitly requested a fresh discovery pass.
        continue


def _prompt_generation_settings(default_count: int = 1, *, force_no_publish: bool = False):
    """Select the article count and publication target from the interactive menus."""
    import inquirer

    count_values = list(dict.fromkeys([default_count, 1, 2, 3, 5, 10]))
    count_labels = {f"{value}편": value for value in count_values}
    count_labels["직접 입력"] = None
    selected_count = inquirer.list_input(
        "주제별 신규 게시글 생성 편수를 선택하세요.",
        choices=list(count_labels),
    )
    count = count_labels[selected_count]
    if count is None:
        while True:
            raw_count = input("생성할 편수를 입력하세요: ").strip()
            try:
                count = int(raw_count)
            except ValueError:
                print("편수는 정수로 입력해주세요.")
                continue
            if count < 1:
                print("1편 이상의 숫자를 입력해주세요.")
                continue
            break

    if force_no_publish:
        return count, False, None
    if not PUBLISH_TARGETS:
        print("ℹ️ PUBLISH_TARGETS가 없어 생성한 글은 로컬에만 저장됩니다.")
        return count, False, None

    all_targets_label = (
        "전체 등록 저장소에 자동 발행(push)"
        if AUTO_PUSH
        else "전체 등록 저장소에 로컬 커밋(수동 배포 대기)"
    )
    labels = {
        all_targets_label: None,
        "발행하지 않고 로컬에만 저장": [],
    }
    for target in PUBLISH_TARGETS:
        labels[f"{target['name']} ({target['branch']})"] = [target["name"]]

    selected = inquirer.list_input(
        "신규 게시글을 발행할 저장소를 선택하세요.",
        choices=list(labels),
    )
    target_names = labels[selected]
    return count, bool(target_names is None or target_names), target_names


def _generation_summary_counts(summary: list[dict], *, publish: bool) -> dict[str, int]:
    """Return distinct counts for review failures, rights holds, and incomplete publishes."""
    return {
        "requested": len(summary),
        "succeeded": sum(1 for item in summary if item.get("ok")),
        "generated": sum(1 for item in summary if item.get("generated")),
        "review_passed": sum(1 for item in summary if item.get("review_passed")),
        "review_failed": sum(
            1 for item in summary
            if item.get("generated") and not item.get("review_passed")
        ),
        "published": sum(
            1 for item in summary
            if item.get("publish_attempted") and item.get("publish_ok") and item.get("publish_pushed")
        ),
        "committed_pending_push": sum(
            1 for item in summary
            if item.get("publish_attempted")
            and item.get("publish_ok")
            and item.get("publish_committed")
            and not item.get("publish_pushed")
        ),
        "publication_incomplete": (
            sum(1 for item in summary if not item.get("publish_ok")) if publish else 0
        ),
        "translation_failed": sum(1 for item in summary if item.get("english_translation_failed")),
        # "held" is reserved for third-party permission/research holds.
        "held": sum(1 for item in summary if item.get("held")),
        "failed_or_incomplete": sum(1 for item in summary if not item.get("ok")),
    }


def _run_selected_topic(args, topic_key: str, *, interactive: bool = False) -> None:
    """Execute one selected menu action; the caller controls the return to the menu."""
    if topic_key == "exit":
        return
    if topic_key == "candidate-review":
        run_candidate_review()
        return
    if topic_key in {"status", "status-refresh"}:
        run_status_report(refresh_remote=(topic_key == "status-refresh"))
        return
    if topic_key == "cleanup":
        run_cleanup_manager()
        return
    if topic_key == "translate-pending":
        run_backlog_maintenance(mode="translate", limit=args.backlog_limit)
        return
    if topic_key == "publish-ready":
        run_backlog_maintenance(mode="publish", limit=args.backlog_limit)
        return
    if topic_key in {"publish-backlog", "maintenance"}:
        run_backlog_maintenance(mode="all", limit=args.backlog_limit)
        return
    if topic_key == "deploy":
        run_manual_deploy()
        return
    if topic_key == "manual-publish":
        mdx_path = input("발행할 한국어 MDX 초안 경로를 입력하세요: ").strip().strip('"')
        if not mdx_path:
            print("경로가 입력되지 않아 발행을 취소했습니다.")
            return
        publish_draft(mdx_path)
        return
    if topic_key == "diagnose":
        from diagnose import run_diagnose
        from llm_diagnostics import run_llm_diagnose
        run_diagnose()
        if not run_llm_diagnose():
            raise SystemExit(1)
        return
    if topic_key == "llm-diagnose":
        from llm_diagnostics import run_llm_diagnose
        if not run_llm_diagnose():
            raise SystemExit(1)
        return

    count = args.count
    publish = not args.no_publish
    target_names = args.publish_target or None
    if interactive:
        count, publish, target_names = _prompt_generation_settings(
            default_count=args.count,
            force_no_publish=args.no_publish,
        )

    if publish and not PUBLISH_TARGETS:
        print("ℹ️ .env에 PUBLISH_TARGETS가 없어 발행은 건너뜁니다 (파일은 output_files/ 에 저장됨).")
        publish = False

    if topic_key == "both":
        keys = [key for key in ("troubleshooting", "algorithm") if key in TOPICS]
    elif topic_key == "all":
        keys = list(TOPICS.keys())
    else:
        keys = [topic_key]
    invalid_topics = [key for key in keys if key not in TOPICS]
    if invalid_topics:
        raise SystemExit(f"알 수 없는 주제입니다: {', '.join(invalid_topics)}")

    summary = []
    # Candidate discovery can be expensive. Reuse each topic's pool across all
    # requested articles in this run and refill only after the current pool is consumed.
    candidate_pools: dict[str, list] = {}
    total_runs = len(keys) * count
    target_label = (
        "전체 저장소" if target_names is None and publish
        else ", ".join(target_names) if target_names
        else "로컬 저장"
    )
    if publish:
        target_label += " (원격 push)" if AUTO_PUSH else " (로컬 커밋, 수동 배포 대기)"
    print(
        f"\n생성 계획: {', '.join(keys)} / 주제별 {count}편 / 총 {total_runs}회"
        f" / 발행 대상: {target_label}"
    )
    for key in keys:
        for index in range(1, count + 1):
            print(f"\n[{key}] {index}/{count}편 시작")
            try:
                topic_spec = getattr(TOPICS[key], "SPEC", None)
                candidate_pool = None
                if topic_spec is not None:
                    if not candidate_pools.get(key):
                        discovery_started = time.perf_counter()
                        candidate_pools[key] = topic_spec.gather_candidates()
                        discovery_elapsed = time.perf_counter() - discovery_started
                        print(
                            f"[{key}] 후보 풀 수집 완료: {len(candidate_pools[key])}개 "
                            f"({discovery_elapsed:.1f}초)"
                        )
                    else:
                        print(
                            f"[{key}] 기존 후보 풀 재사용: {len(candidate_pools[key])}개 "
                            "(추가 검색 생략)"
                        )
                    candidate_pool = candidate_pools[key]
                result = run_one(
                    key,
                    publish=publish,
                    target_names=target_names,
                    candidate_pool=candidate_pool,
                )
            except KeyboardInterrupt:
                print("\n사용자 요청으로 중단했습니다.")
                raise
            except Exception as exc:
                result = {"ok": False, "reason": f"{type(exc).__name__}: {exc}"}
                print(f"[{key}] 예외로 실패: {result['reason']}")

            generated = bool(result.get("ok"))
            review_passed = bool(result.get("passed")) if generated else False
            publish_result = result.get("publish") or {}
            publish_attempted = "publish" in result
            publish_ok = bool(publish_result.get("ok")) if publish_attempted else False
            held = bool(result.get("held_for_permission"))
            success = (
                generated and review_passed and not held
                and not bool(result.get("english_translation_failed", False))
                and (not publish or publish_ok)
            )
            summary.append({
                "topic": key,
                "index": index,
                "ok": success,
                "generated": generated,
                "review_passed": review_passed,
                "publish_attempted": publish_attempted,
                "publish_ok": publish_ok,
                "publish_committed": bool(publish_result.get("committed")),
                "publish_pushed": bool(publish_result.get("pushed")),
                "title": result.get("title", ""),
                "path": str(result.get("path", "")),
                "reason": result.get("reason", ""),
                "publish_message": publish_result.get("message", ""),
                "publish_targets": publish_result.get("targets", []),
                "held": held,
                "english_translation_failed": bool(result.get("english_translation_failed", False)),
                "english_translation_diagnostics": result.get("english_translation_diagnostics", []),
                "english_translation_diagnostic_path": result.get("english_translation_diagnostic_path", ""),
                "review_issues": result.get("review_issues", []),
                "review_diagnostic_path": result.get("review_diagnostic_path", ""),
                "cloud_repair_issues": result.get("cloud_repair_issues", []),
                "cloud_repair_error": result.get("cloud_repair_error", ""),
            })
            if result.get("reason") == "all_candidates_duplicate":
                print(
                    f"[{key}] 기존 발행 글과 보류 초안을 제외한 신규 후보가 소진되어 "
                    "남은 생성 횟수를 건너뜁니다."
                )
                break
            if not success and args.stop_on_error:
                print("--stop-on-error 옵션에 따라 남은 생성 작업을 중단합니다.")
                break
        if args.stop_on_error and summary and not summary[-1]["ok"]:
            break

    counts = _generation_summary_counts(summary, publish=publish)
    succeeded = counts["succeeded"]
    generated_count = counts["generated"]
    review_passed_count = counts["review_passed"]
    review_failed_count = counts["review_failed"]
    publish_success_count = counts["published"]
    publication_incomplete_count = counts["publication_incomplete"]
    english_translation_failed_count = counts["translation_failed"]
    held_count = counts["held"]
    failed = counts["failed_or_incomplete"]
    print("\n" + "=" * 60)
    print(f"작업 성공(생성/검수 및 요청한 로컬 반영 완료): {succeeded}/{len(summary)}")
    print(f"MDX 생성: {generated_count}/{len(summary)}")
    print(f"검수 통과: {review_passed_count}/{generated_count if generated_count else 0}")
    print(f"검수 미통과: {review_failed_count}회")
    if publish:
        print(f"원격 push 완료: {publish_success_count}회")
        if not AUTO_PUSH:
            print(f"로컬 커밋 완료(원격 배포 대기): {counts['committed_pending_push']}회")
        print(f"발행 미완료/차단: {publication_incomplete_count}회")
    if english_translation_failed_count:
        print(f"영문 번역 실패: {english_translation_failed_count}회")
    print(f"제3자 자료 확인 보류: {held_count}회")
    print(f"실패 또는 미통과: {failed}회")
    for item in summary:
        if item["held"]:
            status = "제3자 자료 확인 보류"
        elif not item["generated"]:
            status = "생성 실패"
        elif not item["review_passed"]:
            status = "검수 미통과(파일 저장, 자동 발행 안 함)"
        elif item["english_translation_failed"]:
            status = "영문 번역 실패(이중언어 발행 보류)"
        elif item["publish_attempted"] and not item["publish_ok"]:
            status = "발행 실패"
        elif item["publish_attempted"] and item.get("publish_pushed"):
            status = "원격 push 완료"
        elif item["publish_attempted"] and item.get("publish_committed"):
            status = "로컬 커밋 완료(원격 배포 대기)"
        elif item["publish_attempted"] and item["publish_ok"]:
            status = "기존 게시글 확인(변경 없음)"
        elif not publish:
            status = "생성/검수 완료(발행 생략)"
        else:
            status = "성공"
        print(f"- [{item['topic']}] {item['index']}/{count}: {status}")
        if item.get("review_issues"):
            for issue_index, issue in enumerate(item["review_issues"], 1):
                print(f"  검수 지적 {issue_index}: {issue}")
            if item.get("review_diagnostic_path"):
                print(f"  상세 진단: {item['review_diagnostic_path']}")
        if item.get("cloud_repair_issues"):
            for issue_index, issue in enumerate(item["cloud_repair_issues"], 1):
                print(f"  외부 교정 지적 {issue_index}: {issue}")
        if item.get("cloud_repair_error"):
            print(f"  외부 교정 호출 오류: {item['cloud_repair_error']}")
        if item["english_translation_failed"]:
            for attempt in item.get("english_translation_diagnostics", []):
                if not attempt.get("passed"):
                    route = attempt.get("route") or "unknown-route"
                    model = attempt.get("model") or "model metadata unavailable"
                    print(
                        f"  번역 [{route}] 시도 {attempt.get('attempt')} / {model}: "
                        f"{'; '.join(attempt.get('issues', []))}"
                    )
            if item.get("english_translation_diagnostic_path"):
                print(f"  번역 상세 진단 JSON: {item['english_translation_diagnostic_path']}")
        elif item["publish_attempted"] and not item["publish_ok"]:
            print(item["publish_message"] or "발행 실패: 상세 메시지가 반환되지 않았습니다.")
        else:
            detail = item["title"] or item["reason"] or item["path"]
            if detail:
                print(f"  상세: {detail}")
    print("=" * 60)

    report_path = LOG_DIR / f"generation_{datetime.now():%Y%m%d_%H%M%S}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "topics": keys,
        "count_per_topic": count,
        "publish_requested": publish,
        "auto_push": AUTO_PUSH,
        "publish_targets": target_names,
        "stop_on_error": bool(args.stop_on_error),
        "summary": {
            "requested": counts["requested"],
            "generated": generated_count,
            "review_passed": review_passed_count,
            "review_failed": review_failed_count,
            "published": publish_success_count,
            "committed_pending_push": counts["committed_pending_push"],
            "publication_incomplete": publication_incomplete_count,
            "translation_failed": english_translation_failed_count,
            "held": held_count,
            "failed_or_incomplete": failed,
            "succeeded": succeeded,
        },
        "items": summary,
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[전체 실행 보고서] {report_path}")
    if failed:
        raise SystemExit(1)


def main():
    args = _parse_args()
    if args.backlog_limit is not None and args.backlog_limit < 1:
        raise SystemExit("--backlog-limit은 1 이상의 정수여야 합니다.")
    if args.audit_readability:
        from verify.readability_audit import audit_readability

        project_root = Path(__file__).resolve().parent
        report = audit_readability(project_root)
        report["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        report_path = OUTPUT_DIR / "reports" / "readability_audit_latest.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            f"[가독성 감사] 파일 {report['files_scanned']}개 검사 / "
            f"위반 파일 {report['files_with_issues']}개 / 지적 {report['issue_count']}건"
        )
        for language, stats in report["by_language"].items():
            print(
                f"  {language}: {stats['files_scanned']}개 검사 / "
                f"{stats['files_with_issues']}개 위반 / {stats['issue_count']}건"
            )
        print(f"[가독성 감사 보고서] {report_path}")
        print("보고 전용 실행입니다. 원문, 검수 상태, 발행 상태는 변경하지 않았습니다.")
        return
    if args.deploy:
        run_manual_deploy()
        return
    if args.review_candidates is not None:
        if not sys.stdin.isatty():
            raise SystemExit("--review-candidates는 후보를 선택해야 하므로 대화형 터미널에서 실행해주세요.")
        selected_topic = None if args.review_candidates == "all" else args.review_candidates
        run_candidate_review(topic_key=selected_topic)
        return
    if args.retry_failed:
        run_backlog_maintenance(
            mode="all",
            limit=args.backlog_limit,
            retry_attempted=True,
        )
        return
    if args.translate_pending:
        run_backlog_maintenance(mode="translate", limit=args.backlog_limit)
        return
    if args.publish_ready:
        run_backlog_maintenance(mode="publish", limit=args.backlog_limit)
        return
    if args.publish_backlog or args.maintenance:
        run_backlog_maintenance(mode="all", limit=args.backlog_limit)
        return
    if args.cleanup or args.cleanup_preview:
        run_cleanup_manager(preview_only=args.cleanup_preview)
        return
    if args.status or args.status_refresh or args.status_json is not None:
        run_status_report(
            refresh_remote=args.status_refresh,
            json_destination=args.status_json if args.status_json is not None else None,
        )
        return
    if args.diagnose:
        from diagnose import run_diagnose
        from llm_diagnostics import run_llm_diagnose
        run_diagnose()
        if not run_llm_diagnose():
            raise SystemExit(1)
        return
    if args.llm_diagnose:
        from llm_diagnostics import run_llm_diagnose
        if not run_llm_diagnose():
            raise SystemExit(1)
        return
    if args.discover_opensource:
        from sources.github_trending import discover_github_candidates, print_candidates
        payload = discover_github_candidates()
        print_candidates(payload)
        return
    if args.publish_draft:
        publish_draft(args.publish_draft)
        return

    if args.count < 1:
        raise SystemExit("--count는 1 이상의 정수여야 합니다.")
    if args.topic:
        _run_selected_topic(args, args.topic, interactive=False)
        return
    if not sys.stdin.isatty():
        print("⚠️ 비대화형 환경에서는 --topic을 지정해주세요 (troubleshooting | algorithm | opensource | paper-review | both | all)")
        raise SystemExit(1)

    while True:
        try:
            topic_key = _resolve_via_inquirer()
            if topic_key == "exit":
                return
            if topic_key == "retry-failed":
                run_backlog_maintenance(
                    mode="all",
                    limit=args.backlog_limit,
                    retry_attempted=True,
                )
                continue
            _run_selected_topic(args, topic_key, interactive=True)
        except KeyboardInterrupt:
            print("\n사용자 요청으로 메뉴를 종료합니다.")
            return
        except SystemExit as exc:
            if exc.code not in (None, 0):
                print(f"\n작업이 종료되었습니다: {exc}")
            continue
        except Exception as exc:
            print(f"\n작업 중 오류가 발생했습니다: {type(exc).__name__}: {exc}")
            print("메인 메뉴로 돌아갑니다.")
            continue


if __name__ == "__main__":
    main()
